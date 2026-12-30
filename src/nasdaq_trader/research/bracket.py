"""Light-weight stop/target bracket simulator for diagnostics (Phase N failure analysis).

It mirrors the event-driven SimBroker conventions (execution/sim_broker.py) for a single MARKET-entry
bracket so that thousands of counterfactual trades (random entries, delayed entries, wider stops)
can be simulated quickly:

* entry fills at the OPEN of the entry bar plus ``entry_slip_ticks`` adverse;
* stop and target are checked from the entry bar onward; the stop is assumed first when both are
  inside one bar; a stop fills at the worse of the stop and the bar open, minus ``stop_slip_ticks``;
* a target needs a trade-through of ``through_ticks``; it fills at the target, or at the open when the
  bar gaps through it (not on the entry bar);
* with no exit by ``end_pos`` the trade is closed at that bar's close (END_OF_DATA).

It is a diagnostic tool: research verdicts still come from the event study or the full engine.
``replicate`` checks it against trades recorded by the engine.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

TICK = 0.25


@dataclass(frozen=True)
class BracketCosts:
    commission_per_side_usd: float = 1.0
    entry_slip_ticks: int = 1
    stop_slip_ticks: int = 1
    through_ticks: int = 1
    point_value: float = 2.0


def round_target(entry: float, stop: float, rr: float, d: int) -> float:
    raw = entry + d * rr * abs(entry - stop)
    q = raw / TICK
    return (np.floor(q + 1e-9) if d > 0 else np.ceil(q - 1e-9)) * TICK   # conservative, like the engine


def simulate(o, h, l, c, e: int, d: int, stop: float, target: float | None, end_pos: int,
             costs: BracketCosts | None = None, entry_price: float | None = None, chunk: int = 2048):
    """Return (exit_pos, exit_price, reason, net_usd, entry_price) for one bracket."""
    costs = costs or BracketCosts()
    ep = o[e] + d * costs.entry_slip_ticks * TICK if entry_price is None else entry_price
    thr = costs.through_ticks * TICK
    j = e
    while j <= end_pos:
        k = min(end_pos + 1, j + chunk)
        hh, ll, oo = h[j:k], l[j:k], o[j:k]
        stop_hit = (ll <= stop) if d > 0 else (hh >= stop)
        if target is None:
            tgt = np.zeros(k - j, bool)
            gap = tgt
        else:
            gap = ((oo >= target) if d > 0 else (oo <= target))
            if j == e:
                gap = gap.copy()
                gap[0] = False
            tgt = gap | ((hh >= target + thr) if d > 0 else (ll <= target - thr))
        any_hit = stop_hit | tgt
        if any_hit.any():
            m = int(np.argmax(any_hit))
            pos = j + m
            if stop_hit[m]:
                base = min(stop, o[pos]) if d > 0 else max(stop, o[pos])
                px, reason = base - d * costs.stop_slip_ticks * TICK, "STOP"
            else:
                px, reason = (o[pos] if gap[m] else target), "TARGET"
            return pos, px, reason, (d * (px - ep)) * costs.point_value - 2 * costs.commission_per_side_usd, ep
        j = k
    px = c[end_pos]
    return end_pos, px, "END_OF_DATA", (d * (px - ep)) * costs.point_value - 2 * costs.commission_per_side_usd, ep
