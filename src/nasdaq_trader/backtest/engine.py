"""Event-driven bar-by-bar backtester.

Per bar i (close time t):
  1. broker.on_bar(i): working orders submitted earlier are matched against bar i
     (fills, stops, targets, expiries); closed trades update the risk engine.
  2. equity is marked to market at the close of bar i.
  3. signals stamped at t are converted to intents -> RiskEngine.authorize ->
     (approved) SimBroker.submit_bracket, eligible from bar i+latency.
Strategies' signals are precomputed but each is verified causal by
prefix-invariance tests, so this is equivalent to computing them live at t.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..engines.news import NewsEngine
from ..execution.orders import ClosedTrade, Fill
from ..execution.sim_broker import CostModel, FillModel, SimBroker
from ..journal import Journal
from ..risk.engine import RiskConfig, RiskEngine
from ..strategies.base import Signal


@dataclass
class BacktestResult:
    trades: pd.DataFrame
    equity: pd.Series            # mark-to-market equity at every bar close
    decisions: pd.DataFrame      # every signal with its risk decision
    journal: Journal
    rejections: list
    config: dict

    def summary_counts(self) -> dict:
        t = self.trades
        return {"signals": len(self.decisions), "trades": len(t),
                "approved": int(self.decisions["approved"].sum()) if len(self.decisions) else 0,
                "end_of_data_exits": int((t["exit_reason"] == "END_OF_DATA").sum()) if len(t) else 0}


def run_backtest(df: pd.DataFrame, signals: list[Signal], risk_config: RiskConfig,
                 costs: CostModel | None = None, fills: FillModel | None = None,
                 rr_override: float | None = None, news: NewsEngine | None = None,
                 end_policy: str = "liquidate", journal: Journal | None = None,
                 dataset_sha256: str = "", journal_decisions: bool = True) -> BacktestResult:
    risk = RiskEngine(risk_config)
    broker = SimBroker(risk, costs=costs or CostModel(), fills=fills or FillModel())
    journal = journal or Journal()
    news = news or NewsEngine()
    idx = df.index
    o, h, l, c, v = (df[k].to_numpy(float) for k in ("open", "high", "low", "close", "volume"))
    pos_of = {t: i for i, t in enumerate(idx)}
    by_bar: dict[int, list[Signal]] = {}
    for s in signals:
        i = pos_of.get(s.time)
        if i is None:
            raise ValueError(f"signal time {s.time} is not a bar in the data")
        by_bar.setdefault(i, []).append(s)
    realized = 0.0
    equity = np.empty(len(idx))
    trades: list[ClosedTrade] = []
    decisions = []
    if journal_decisions and len(idx):
        journal.append("RUN_START", {"dataset_sha256": dataset_sha256, "risk": risk_config.to_dict(),
                                     "costs": vars(broker.costs), "fills": vars(broker.fm), "n_signals": len(signals),
                                     "news_status": news.status()}, ts=idx[0])
    for i in range(len(idx)):
        t = idx[i]
        for ev in broker.on_bar(i, t, o[i], h[i], l[i], c[i], v[i]):
            if isinstance(ev, ClosedTrade):
                trades.append(ev)
                realized += ev.net_pnl
                risk.on_trade_closed(ev.net_pnl, t)
                if journal_decisions:
                    journal.append("TRADE_CLOSED", {"bracket": ev.bracket_id, "auth": ev.authorization_id,
                                                    "exit_reason": ev.exit_reason, "net_pnl": ev.net_pnl,
                                                    "exit_price": ev.exit_price}, ts=t)
            elif isinstance(ev, Fill):
                if ev.role == "ENTRY":
                    risk.on_fill_slippage(ev.slippage_points / broker.spec.tick_size, t)
                if journal_decisions:
                    journal.append("FILL", {"bracket": ev.bracket_id, "role": ev.role, "price": ev.price,
                                            "qty": ev.qty, "side": ev.side, "commission": ev.commission}, ts=t)
            elif isinstance(ev, tuple) and ev[0] == "OPENED":
                risk.on_position_opened(ev[1].entry_qty_filled, t)
        equity[i] = risk_config.account_balance + realized + broker.unrealized(c[i])
        for s in by_bar.get(i, ()):
            rec = {"time": t, "strategy": s.strategy, "version": s.version, "direction": s.direction,
                   "stop": s.stop, "approved": False, "contracts": 0, "reasons": "", "authorization_id": ""}
            if broker.has_active():
                rec["reasons"] = "POSITION_OR_PENDING_ORDER"
            elif i == len(idx) - 1:
                rec["reasons"] = "NO_NEXT_BAR"
            else:
                intent = s.to_intent(rr_override=rr_override)
                blk = news.blackout(t)
                dec = risk.authorize(intent, t, reference_price=c[i], news_blackout=blk, news_status=news.status())
                rec["reasons"] = ";".join(dec.reasons)
                if dec.approved:
                    bid, why = broker.submit_bracket(dec.order, t, i)
                    rec["approved"] = bid is not None
                    rec["contracts"] = dec.contracts if bid else 0
                    rec["authorization_id"] = dec.order.authorization_id
                    if bid is None:
                        rec["reasons"] += f";BROKER:{why}"
            decisions.append(rec)
            if journal_decisions:
                journal.append("DECISION", {**rec, "features": dict(s.features), "reason": s.reason}, ts=t)
    if end_policy == "liquidate" and len(idx):   # an empty window (weekend/holiday fold) has nothing to close
        for ct in broker.force_close_all(idx[-1], c[-1], "END_OF_DATA"):
            trades.append(ct)
            realized += ct.net_pnl
        equity[-1] = risk_config.account_balance + realized
    tdf = pd.DataFrame([vars(x) for x in trades])
    if len(tdf):
        tdf = tdf.sort_values("entry_time").reset_index(drop=True)
    cfg = {"risk": risk_config.to_dict(), "costs": vars(broker.costs), "fills": vars(broker.fm),
           "rr_override": rr_override, "end_policy": end_policy, "news_status": news.status()}
    return BacktestResult(tdf, pd.Series(equity, index=idx, name="equity"), pd.DataFrame(decisions), journal,
                          broker.rejections, cfg)
