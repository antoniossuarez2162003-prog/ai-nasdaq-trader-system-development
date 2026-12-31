"""Forward paper trading on captured public data (simulation only; no exchange connection of any kind).

A book is replayed with the department simulator over every completed bar since its start. That makes the paper
state a pure function of verified data, so a crash cannot leave a half-updated account. Each day's snapshot is
written once. Before writing, the new fills are checked against the previous snapshot: the earlier fills must be an
unchanged prefix of the new ones. Rewriting paper history raises an error.

Execution: department risk policy (1x leverage, 2 % daily loss, 10 % drawdown kill switch), BASE costs, limit
orders filling at most 10 % of a bar's volume, the emergency stop polled every bar.

Books:
* ``benchmark_long``: holds a fixed long of ``fraction`` x equity from the first bar. It is a BENCHMARK that
  exercises fees, funding, margin and the risk limits on live data. It is not a strategy.
* ``hypothesis``: an S2 rule. It is accepted only if the rule is listed in a published report's
  ``eligible_for_paper``.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from ..research import s2
from ..sim import Simulator
from . import risk as risk_mod
from .workers import COSTS, EQUITY, Blocked, PermanentError, write_once

DAY_MS = 86_400_000


def _ms(iso: str) -> int:
    return int(datetime.fromisoformat(iso).replace(tzinfo=timezone.utc).timestamp() * 1000)


def _eligible(ctx) -> set[str]:
    out = set()
    for f in sorted(ctx.reports_dir.glob("*_report.json")):
        out |= set(json.loads(f.read_text()).get("eligible_for_paper", []))
    return out


def run_book(ctx, book: dict) -> dict:
    d = ctx.dataset(book["symbol"])
    start = _ms(book["start_utc"])
    candles = [c for c in d.candles if c.time_ms >= start - 40 * DAY_MS]
    if not candles or candles[-1].time_ms < start:
        raise Blocked(f"{book['id']}: no captured bars after the book start")
    trade_from = start
    if book["kind"] == "benchmark_long":
        state = {"q": None}

        def strat(history, position, equity):
            if history[-1].time_ms + 3_600_000 < trade_from:
                return None
            if state["q"] is None:
                state["q"] = d.spec.round_qty(book["fraction"] * equity / (history[-1].close * d.spec.contract_size))
            return state["q"]
    elif book["kind"] == "hypothesis":
        if book["hypothesis_id"] not in _eligible(ctx):
            raise PermanentError(f"{book['hypothesis_id']} is not eligible for paper trading in any published report")
        strat = s2.make_strategy(book["rule"], d.spec, d.funding, trade_from, [])
    else:
        raise PermanentError(f"unknown book kind {book['kind']!r}")
    sim = Simulator(d.spec, candles, d.interval, d.fees, d.funding, risk_mod.POLICY.sim_limits(), EQUITY,
                    COSTS["BASE"]["slippage_ticks"], COSTS["BASE"]["half_spread_ticks"], max_participation=0.1,
                    stop_check=ctx.estop.is_engaged)
    res = sim.run(strat)
    curve = [(t, e) for t, e in res.equity_curve if t > start]
    m = res.metrics
    start_eq = next((e for t, e in res.equity_curve if t >= start), EQUITY)
    return {"id": book["id"], "kind": book["kind"], "symbol": book["symbol"], "start_utc": book["start_utc"],
            "label": "BENCHMARK (not a strategy)" if book["kind"] == "benchmark_long" else "PAPER HYPOTHESIS",
            "data": "real Kraken public market data (captured); fills are simulated",
            "last_bar_close_utc": datetime.fromtimestamp(res.equity_curve[-1][0] / 1000, timezone.utc).isoformat(),
            "equity": m["final_equity"], "return_since_start": m["final_equity"] / start_eq - 1,
            "max_drawdown": m["max_drawdown"], "position_qty": m["open_qty"], "fees": m["fees"],
            "funding": m["funding"], "fills": [[f.time_ms, f.qty, f.price, f.fee, f.reason] for f in res.fills],
            "killed": m["killed"], "kill_reason": m["kill_reason"], "liquidations": m["liquidations"],
            "max_leverage_used": m["max_leverage_used"], "rejected": m["rejected"],
            "missing_funding_hours": m["missing_funding_hours"], "equity_points": len(curve),
            "equity_daily": [[t, e] for t, e in curve if t % DAY_MS == 0]}


def paper_update(ctx, payload: dict) -> dict:
    books = [run_book(ctx, b) for b in payload["books"]]
    for b in books:
        bdir = ctx.state_dir / "paper" / b["id"]
        prev = sorted(bdir.glob("*.json"))
        day = b["last_bar_close_utc"][:10]
        if prev:
            old = json.loads(prev[-1].read_text())
            if b["fills"][:len(old["fills"])] != old["fills"]:
                raise PermanentError(f"{b['id']}: new replay changes earlier paper fills (history must not repaint)")
        target = bdir / f"{day}.json"
        if target.exists():
            if json.loads(target.read_text())["fills"] != b["fills"]:
                raise PermanentError(f"{b['id']}: snapshot {day} exists with different fills")
            b["snapshot"] = "already recorded"
        else:
            write_once(target, b)
            b["snapshot"] = str(target.relative_to(ctx.state_dir))
    return {"books": books, "max_leverage_used": max((b["max_leverage_used"] for b in books), default=0.0),
            "liquidations": sum(b["liquidations"] for b in books),
            "emergency_stop": ctx.estop.status()["engaged"]}
