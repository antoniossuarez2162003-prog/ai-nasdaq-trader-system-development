"""Reference replica of the ORIGINAL backtester.py signal loop (trades == signals, since the original
allowed overlap), using verbatim legacy detectors and decision engine. Used only in parity tests."""
import pandas as pd

from legacy_reference.legacy_ema_v5 import resample_timeframe
from legacy_reference.legacy_market_structure import detect_liquidity_sweeps, detect_structure_breaks, detect_swings

SWING_STRENGTH, MAX_SWEEP_AGE_MINUTES, TICK_SIZE, SLIPPAGE_TICKS = 2, 60, 0.25, 1


def latest_event_direction(events):
    valid = [e for e in events if e.get("direction") in ("BULLISH", "BEARISH")]
    return max(valid, key=lambda e: e["candle"])["direction"] if valid else None


def evaluate_trade(h4, h1, m5e, m5s, m1e):
    b4, b1 = latest_event_direction(h4), latest_event_direction(h1)
    if b4 is None or b1 is None or b4 != b1:
        return None
    if latest_event_direction(m5e) != b4 or latest_event_direction(m5s) != b4 or latest_event_direction(m1e) != b4:
        return None
    return "BUY" if b4 == "BULLISH" else "SELL"


def choose_stop_swing(swings, current_index, direction, entry):
    eligible = []
    for s in swings:
        if int(s["candle"]) + SWING_STRENGTH >= current_index:
            continue
        p = float(s["price"])
        if direction == "BUY" and s["type"] == "SWING LOW" and p < entry:
            eligible.append(s)
        elif direction == "SELL" and s["type"] == "SWING HIGH" and p > entry:
            eligible.append(s)
    return max(eligible, key=lambda x: x["candle"]) if eligible else None


def signals(m1):
    tfs = {"1M": m1, "5M": resample_timeframe(m1, "5min"), "1H": resample_timeframe(m1, "1h"),
           "4H": resample_timeframe(m1, "4h")}
    swings = {k: detect_swings(v, SWING_STRENGTH) for k, v in tfs.items()}
    events = {k: sorted(detect_structure_breaks(tfs[k], swings[k]), key=lambda x: x["candle"]) for k in tfs}
    m5 = tfs["5M"]
    m5_sweeps = sorted(detect_liquidity_sweeps(m5, swings["5M"], SWING_STRENGTH), key=lambda x: x["candle"])
    out, consumed = [], set()
    for i in range(len(m1) - 1):
        now = m1.index[i]
        cur = {k: int(tfs[k].index.searchsorted(now, side="right") - 1) for k in tfs}
        avail = {k: [e for e in events[k] if e["candle"] <= cur[k]] for k in tfs}
        if not [e for e in avail["1M"] if e["candle"] == i]:
            continue
        sw_av = [s for s in m5_sweeps if s["candle"] <= cur["5M"]]
        if not sw_av:
            continue
        latest = max(sw_av, key=lambda x: x["candle"])
        if latest["candle"] in consumed or now - m5.index[latest["candle"]] > pd.Timedelta(minutes=MAX_SWEEP_AGE_MINUTES):
            continue
        d = evaluate_trade(avail["4H"], avail["1H"], avail["5M"], sw_av, avail["1M"])
        if d is None:
            continue
        entry = float(m1.iloc[i + 1]["open"]) + (TICK_SIZE * SLIPPAGE_TICKS if d == "BUY" else -TICK_SIZE * SLIPPAGE_TICKS)
        sw = choose_stop_swing(swings["5M"], cur["5M"], d, entry)
        if sw is None:
            continue
        stop = float(sw["price"])
        if abs(entry - stop) < TICK_SIZE:
            continue
        out.append((now, 1 if d == "BUY" else -1, stop))
        consumed.add(latest["candle"])
    return out
