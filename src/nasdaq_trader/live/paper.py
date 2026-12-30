"""Paper-trading engine (SIMULATION ONLY).

Processes bars one at a time as a live feed would deliver them. Design:
- Event sourcing: every ACCEPTED bar is appended to ``bars.log`` before it is processed.
  Recovery after a crash = verify the journal chain, then deterministically replay the bar
  log through a fresh engine. The rebuilt state is compared with the last checkpoint.
- Feed hygiene: duplicate bars ignored, out-of-order / malformed / off-grid bars rejected,
  non-scheduled gaps flagged; ``heartbeat(now)`` marks the feed STALE when no bar arrives
  within ``stale_seconds`` while the market is open. A stale feed blocks new entries.
- Kill switch: the presence of the file ``KILL_SWITCH`` in the run directory (or calling
  ``kill()``) engages the risk engine's emergency stop and flattens all positions.
- Reconciliation each bar: the engine's expected position vs the broker's net position.
  A mismatch (e.g. unexpected fill) engages the emergency stop and flattens.
Every order still passes through RiskEngine.authorize and SimBroker.verify.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from ..contracts import MNQ
from ..data.synthetic import market_open_mask
from ..engines.news import NewsEngine
from ..execution.orders import ClosedTrade, Fill
from ..execution.sim_broker import CostModel, FillModel, SimBroker
from ..journal import Journal
from ..risk.engine import RiskConfig, RiskEngine
from ..risk.profiles import is_prop_template
from ..risk.prop_compliance import PropFirmComplianceGate
from ..security import assert_simulation_only


@dataclass
class PaperConfig:
    run_dir: str
    # None = the strategy sees the whole history fed so far, exactly as in a backtest (required for parity:
    # long-memory indicators such as a 1H EMA200 change when the frame is truncated). A number keeps a
    # rolling window of that many days - faster, but an approximation of the backtested strategy.
    buffer_days: float | None = None
    stale_seconds: int = 180
    max_gap_minutes: int = 5
    decision_every_minutes: int = 1      # 1-minute strategies signal on any bar; >1 silently drops signals
    flatten_on_stale: bool = False
    trade_from: str | pd.Timestamp | None = None   # bars before this only warm up indicators (no decisions)


class PaperTrader:
    def __init__(self, strategy, risk_config: RiskConfig, cfg: PaperConfig, costs: CostModel | None = None,
                 fills: FillModel | None = None, news: NewsEngine | None = None,
                 compliance_gate: PropFirmComplianceGate | None = None, _replaying: bool = False):
        assert_simulation_only()
        if is_prop_template(risk_config.name):
            raise PermissionError(
                f"risk profile {risk_config.name!r} is a prop-firm template: prop-firm paper trading is blocked "
                "until a verified, owner-approved AccountProfile with all firm rules enforced exists")
        self.strategy, self.cfg = strategy, cfg
        self.dir = Path(cfg.run_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.risk = RiskEngine(risk_config)
        self.broker = SimBroker(self.risk, costs=costs or CostModel(), fills=fills or FillModel())
        self.news = news or NewsEngine()
        self.compliance_gate = compliance_gate
        self.journal = Journal(None if _replaying else self.dir / "journal.jsonl")
        self.bars: list[tuple] = []
        self._arr = np.empty((0, 5))          # OHLCV, grown geometrically: frame() is a cheap slice
        self._times: list[pd.Timestamp] = []
        self.i = -1
        self.realized = 0.0
        self.trades: list[ClosedTrade] = []
        self.feed_state = "WAITING"
        self.last_bar_time: pd.Timestamp | None = None
        self.expected_position = 0
        self.events: list[dict] = []
        self._replaying = _replaying
        self._seen_signals: set = set()

    # ---------------------------------------------------------------- feed
    def _log(self, kind, payload, ts=None):
        self.events.append({"kind": kind, **payload})
        if not self._replaying:
            self.journal.append(kind, payload, ts=ts)

    def _validate(self, t, o, h, l, c, v) -> str:
        vals = (o, h, l, c, v)
        if any(not isinstance(x, (int, float)) or not math.isfinite(x) for x in vals):
            return "NON_FINITE"
        if min(o, h, l, c) <= 0 or v < 0:
            return "NON_POSITIVE"
        if not (l <= min(o, c) and h >= max(o, c)):
            return "OHLC_INCONSISTENT"
        if not all(MNQ.on_grid(x) for x in (o, h, l, c)):
            return "OFF_TICK_GRID"
        if t.second or t.microsecond:
            return "UNALIGNED_TIMESTAMP"
        return ""

    def on_bar(self, t, o, h, l, c, v) -> str:
        t = pd.Timestamp(t)
        t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
        if self.last_bar_time is not None:
            if t == self.last_bar_time:
                self._log("BAR_DUPLICATE_IGNORED", {"time": t}, ts=t)
                return "DUPLICATE"
            if t < self.last_bar_time:
                self._log("BAR_OUT_OF_ORDER_REJECTED", {"time": t, "last": self.last_bar_time}, ts=t)
                return "OUT_OF_ORDER"
        why = self._validate(t, o, h, l, c, v)
        if why:
            self._log("BAR_REJECTED", {"time": t, "why": why}, ts=t)
            return why
        if self.last_bar_time is not None:
            gap = (t - self.last_bar_time).total_seconds() / 60
            if gap > self.cfg.max_gap_minutes and self._open_minutes_between(self.last_bar_time, t) > self.cfg.max_gap_minutes:
                self._log("FEED_GAP", {"from": self.last_bar_time, "to": t, "minutes": gap}, ts=t)
        if not self._replaying:
            with open(self.dir / "bars.log", "a", encoding="utf-8") as fh:
                fh.write(f"{t.isoformat()},{o},{h},{l},{c},{v}\n")
        self._process(t, float(o), float(h), float(l), float(c), float(v))
        return "OK"

    @staticmethod
    def _open_minutes_between(a, b) -> int:
        rng = pd.date_range(a + pd.Timedelta("1min"), b - pd.Timedelta("1min"), freq="1min")
        return int(market_open_mask(rng).sum()) if len(rng) else 0

    def heartbeat(self, now) -> str:
        now = pd.Timestamp(now)
        now = now.tz_localize("UTC") if now.tzinfo is None else now.tz_convert("UTC")
        if (self.dir / "KILL_SWITCH").exists() and not self.risk.state.emergency_stop:
            self.kill("KILL_SWITCH_FILE", now)
        if self.last_bar_time is None:
            return self.feed_state
        age = (now - self.last_bar_time).total_seconds()
        open_now = bool(market_open_mask(pd.DatetimeIndex([now.floor("min")]))[0])
        new = "STALE" if (open_now and age > self.cfg.stale_seconds) else "LIVE"
        if new != self.feed_state:
            self._log("FEED_STATE", {"from": self.feed_state, "to": new, "age_s": age}, ts=now)
            self.feed_state = new
            if new == "STALE" and self.cfg.flatten_on_stale:
                self.broker.flatten_all(self.i, "FEED_STALE")
        return self.feed_state

    def kill(self, reason: str, now=None):
        self.risk.engage_emergency_stop(reason, now)
        self.broker.flatten_all(self.i, reason)
        self._log("KILL", {"reason": reason}, ts=now)

    # ---------------------------------------------------------------- engine
    def _process(self, t, o, h, l, c, v):
        self.i += 1
        self.bars.append((t, o, h, l, c, v))
        n = len(self._times)
        if n == len(self._arr):
            self._arr = np.resize(self._arr, (max(1024, 2 * n), 5))
        self._arr[n] = (o, h, l, c, v)
        self._times.append(t)
        self.last_bar_time = t
        if self.feed_state != "LIVE":
            self.feed_state = "LIVE"
        for ev in self.broker.on_bar(self.i, t, o, h, l, c, v):
            if isinstance(ev, ClosedTrade):
                self.trades.append(ev)
                self.realized += ev.net_pnl
                self.risk.on_trade_closed(ev.net_pnl, t)
                if self.compliance_gate is not None:
                    self.compliance_gate.record_closed_trade(t, ev.net_pnl)
                self._log("TRADE_CLOSED", {"auth": ev.authorization_id, "net_pnl": ev.net_pnl, "reason": ev.exit_reason}, ts=t)
            elif isinstance(ev, Fill):
                self.expected_position += ev.side * ev.qty
                if ev.role == "ENTRY":
                    self.risk.on_fill_slippage(ev.slippage_points / MNQ.tick_size, t)
                self._log("FILL", {"role": ev.role, "price": ev.price, "qty": ev.qty, "side": ev.side}, ts=t)
            elif isinstance(ev, tuple) and ev[0] == "OPENED":
                self.risk.on_position_opened(ev[1].entry_qty_filled, t)
        rec = self.broker.reconcile(self.expected_position)
        if not rec["ok"] and not self.risk.state.emergency_stop:
            self._log("RECONCILIATION_MISMATCH", rec, ts=t)
            self.kill("RECONCILIATION_MISMATCH", t)
        if (self.dir / "KILL_SWITCH").exists() and not self.risk.state.emergency_stop:
            self.kill("KILL_SWITCH_FILE", t)
        warm = self.cfg.trade_from is not None and t < pd.Timestamp(self.cfg.trade_from)
        if not warm and t.minute % self.cfg.decision_every_minutes == 0:
            self._decide(t, c)

    def frame(self) -> pd.DataFrame:
        n = len(self._times)
        if getattr(self, "_idx_n", -1) != n:
            self._idx, self._idx_n = pd.DatetimeIndex(self._times, name="time"), n
        df = pd.DataFrame(self._arr[:n], index=self._idx, columns=["open", "high", "low", "close", "volume"])
        if self.cfg.buffer_days is None:
            return df
        return df[df.index > df.index[-1] - pd.Timedelta(days=self.cfg.buffer_days)]

    def _decide(self, t, c):
        df = self.frame()
        if len(df) < 300:
            return
        try:
            sigs = [s for s in self.strategy.generate(df) if s.time == t]
        except Exception as e:  # a strategy failure must never crash risk/execution
            self._log("STRATEGY_ERROR", {"error": repr(e)[:300]}, ts=t)
            return
        for s in sigs:
            key = (s.strategy, s.time, s.direction)
            if key in self._seen_signals:
                continue
            self._seen_signals.add(key)
            rec = {"time": t, "strategy": s.strategy, "version": s.version, "direction": s.direction, "stop": s.stop,
                   "reason": s.reason, "approved": False}
            if self.feed_state == "STALE":
                rec["reasons"] = ["FEED_STALE"]
            elif self.broker.has_active():
                rec["reasons"] = ["POSITION_OR_PENDING_ORDER"]
            else:
                if self.compliance_gate is not None:
                    compliance = self.compliance_gate.check_entry("MNQ", t)
                    rec["session"] = compliance.session
                    if not compliance.allowed:
                        rec["reasons"] = list(compliance.reasons)
                        self._log("DECISION", rec, ts=t)
                        continue
                dec = self.risk.authorize(s.to_intent(), t, reference_price=c, news_blackout=self.news.blackout(t),
                                          news_status=self.news.status())
                rec["reasons"] = list(dec.reasons)
                if dec.approved:
                    bid, why = self.broker.submit_bracket(dec.order, t, self.i)
                    rec.update(approved=bid is not None, contracts=dec.contracts, authorization_id=dec.order.authorization_id)
                    if bid is None:
                        rec["reasons"].append(f"BROKER:{why}")
            self._log("DECISION", rec, ts=t)

    # ---------------------------------------------------------------- state
    def snapshot(self) -> dict:
        st = self.risk.state
        return {"bars": self.i + 1, "last_bar_time": str(self.last_bar_time), "realized": round(self.realized, 2),
                "trades": len(self.trades), "net_position": self.broker.net_position(),
                "emergency_stop": st.emergency_stop, "day_pnl": round(st.day_pnl, 2),
                "consecutive_losses": st.consecutive_losses,
                "prop_consistency": (self.compliance_gate.consistency_status()
                                     if self.compliance_gate is not None else None)}

    def checkpoint(self) -> dict:
        snap = self.snapshot()
        tmp = self.dir / "checkpoint.json.tmp"
        tmp.write_text(json.dumps(snap, sort_keys=True), encoding="utf-8")
        tmp.replace(self.dir / "checkpoint.json")  # atomic on the same volume
        self._log("CHECKPOINT", snap, ts=self.last_bar_time)
        return snap

    def health(self, now=None) -> dict:
        ok, msg = self.journal.verify_chain()
        state = self.heartbeat(now) if now is not None else self.feed_state
        return {**self.snapshot(), "feed": state, "journal_ok": ok, "journal_msg": msg,
                "status": "HALTED" if self.risk.state.emergency_stop else ("DEGRADED" if state == "STALE" or not ok else "OK")}

    @classmethod
    def recover(cls, strategy, risk_config: RiskConfig, cfg: PaperConfig, **kw) -> tuple[PaperTrader, dict]:
        """Rebuild after a crash by replaying the bar log. Refuses to resume on a corrupted journal."""
        d = Path(cfg.run_dir)
        jpath = d / "journal.jsonl"
        records = []
        if jpath.exists():
            for n, line in enumerate(jpath.read_text(encoding="utf-8").splitlines()):
                if not line.strip():
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError as e:
                    raise RuntimeError(f"JOURNAL_CORRUPT line {n}: refusing to resume") from e
        ok, msg = Journal.verify_records(records)
        if not ok:
            raise RuntimeError(f"JOURNAL_CHAIN_BROKEN: {msg}; refusing to resume")
        killed = any(r["kind"] == "KILL" for r in records)
        cp = d / "checkpoint.json"
        saved, problem = None, None
        if cp.exists():
            try:
                saved = json.loads(cp.read_text(encoding="utf-8"))
                if not isinstance(saved, dict) or not isinstance(saved.get("bars"), int):
                    raise ValueError("checkpoint has no integer 'bars'")
            except (ValueError, json.JSONDecodeError):
                saved, problem = None, "CHECKPOINT_UNREADABLE"
        eng = cls(strategy, risk_config, cfg, _replaying=True, **kw)
        replayed_at_checkpoint = None
        if saved is not None and saved["bars"] == 0:
            replayed_at_checkpoint = cls._normalised(eng.snapshot())
        bl = d / "bars.log"
        if bl.exists():
            for line in bl.read_text(encoding="utf-8").splitlines():
                parts = line.split(",")
                if len(parts) != 6:
                    continue  # torn final write from a crash: the bar was never processed
                eng.on_bar(pd.Timestamp(parts[0]), *map(float, parts[1:]))
                if saved is not None and replayed_at_checkpoint is None and eng.i + 1 == saved["bars"]:
                    # state exactly as it was when the checkpoint was written (checkpoints are taken between bars)
                    replayed_at_checkpoint = cls._normalised(eng.snapshot())
        eng._replaying = False
        eng.journal = Journal(jpath)
        report = {"replayed_bars": eng.i + 1, "checkpoint": saved, "checkpoint_verified": False,
                  "consistent": problem is None, "reason": problem}
        if saved is not None:
            if replayed_at_checkpoint is None:
                # the checkpoint covers more bars than the bar log can rebuild: logged bars were lost
                report.update(consistent=False, reason="CHECKPOINT_AHEAD_OF_BAR_LOG")
            else:
                expected, got = dict(saved), dict(replayed_at_checkpoint)
                if killed:  # a kill between bars is restored from the journal below, not by bar replay
                    expected.pop("emergency_stop", None), got.pop("emergency_stop", None)
                if expected == got:
                    report["checkpoint_verified"] = True
                else:
                    diff = sorted(k for k in set(expected) | set(got) if expected.get(k) != got.get(k))
                    report.update(consistent=False, reason="CHECKPOINT_STATE_MISMATCH", mismatched_fields=diff)
        if killed and not eng.risk.state.emergency_stop:
            eng.risk.engage_emergency_stop("RESTORED_FROM_JOURNAL")
        if not report["consistent"]:
            # fail closed: the rebuilt state cannot be trusted, so no new entries until an operator resets
            eng.kill(f"RECOVERY_INCONSISTENT:{report['reason']}", eng.last_bar_time)
        eng.journal.append("RECOVERED", report, ts=eng.last_bar_time)
        return eng, report

    @staticmethod
    def _normalised(snap: dict) -> dict:
        """The snapshot as it reads back from checkpoint.json (JSON round trip)."""
        return json.loads(json.dumps(snap, sort_keys=True))
