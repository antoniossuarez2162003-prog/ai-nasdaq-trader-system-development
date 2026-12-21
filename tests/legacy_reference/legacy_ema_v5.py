"""Verbatim signal logic of the ORIGINAL strategies/ema_experimental_v5{,b,c}.py (reference for parity tests).
``hour_filter``: None (V5), 'B' (exclude Nicosia hour 15), 'C' (Nicosia hours 2-5,19-20)."""
from bisect import bisect_right

import numpy as np
import pandas as pd

FAST_EMA, SLOW_EMA, HTF_EMA, ATR_PERIOD = 20, 50, 200, 14
SWEEP_LOOKBACK_MINUTES, SWEEP_BUFFER_TICKS, MAX_SWEEP_STOP_POINTS, TICK_SIZE = 60, 2, 30.0, 0.25


def resample_timeframe(df, timeframe):
    expected = {"5min": 5, "1h": 60, "4h": 240}
    options = {"label": "right", "closed": "right"}
    if timeframe == "4h":
        options["offset"] = "3h"
    grouped = df.resample(timeframe, **options)
    candles = grouped.agg({"open": "first", "high": "max", "low": "min", "close": "last",
                           **({"volume": "sum"} if "volume" in df.columns else {})})
    counts = grouped["close"].count()
    valid = counts == expected[timeframe]
    if timeframe == "4h":
        valid |= (candles.index.hour == 23) & (counts == 180)
    return candles.loc[valid]


def calculate_ema(series, period):
    return series.ewm(span=period, adjust=False, min_periods=period).mean()


def calculate_atr(df, period=ATR_PERIOD):
    previous_close = df["close"].shift(1)
    true_range = pd.concat([df["high"] - df["low"], (df["high"] - previous_close).abs(),
                            (df["low"] - previous_close).abs()], axis=1).max(axis=1)
    return true_range.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()


def detect_v5_sweeps(df):
    candles = resample_timeframe(df, "5min")
    sweeps = []
    for i in range(1, len(candles)):
        previous = candles.iloc[i - 1]
        current = candles.iloc[i]
        if current["low"] < previous["low"] and current["close"] > previous["low"]:
            sweeps.append({"direction": "BUY", "time": candles.index[i], "extreme": float(current["low"])})
        elif current["high"] > previous["high"] and current["close"] < previous["high"]:
            sweeps.append({"direction": "SELL", "time": candles.index[i], "extreme": float(current["high"])})
    return sweeps


def generate_signals(df, hour_filter=None):
    df = df.copy().sort_index()
    five = resample_timeframe(df, "5min")
    hourly = resample_timeframe(df, "1h")
    five["ema20"] = calculate_ema(five["close"], FAST_EMA)
    five["ema50"] = calculate_ema(five["close"], SLOW_EMA)
    hourly["ema200"] = calculate_ema(hourly["close"], HTF_EMA)
    minute_data = df.copy()
    minute_data["atr"] = calculate_atr(minute_data)
    five_features = five[["ema20", "ema50"]].reset_index()
    five_features.columns = ["timestamp", "ema20", "ema50"]
    hourly_features = hourly[["close", "ema200"]].reset_index()
    hourly_features.columns = ["timestamp", "hourly_close", "ema200"]
    minute_data = minute_data.rename_axis("timestamp").reset_index()
    minute_data = pd.merge_asof(minute_data.sort_values("timestamp"), five_features.sort_values("timestamp"),
                                on="timestamp", direction="backward")
    minute_data = pd.merge_asof(minute_data.sort_values("timestamp"), hourly_features.sort_values("timestamp"),
                                on="timestamp", direction="backward")
    sweeps = detect_v5_sweeps(df)
    sweep_records = {d: [x for x in sweeps if x["direction"] == d] for d in ("BUY", "SELL")}
    sweep_times = {d: [x["time"] for x in sweep_records[d]] for d in ("BUY", "SELL")}
    signals = []
    for i in range(1, len(minute_data) - 1):
        row = minute_data.iloc[i]
        previous = minute_data.iloc[i - 1]
        timestamp = row["timestamp"]
        local_hour = timestamp.tz_convert("Europe/Nicosia").hour
        if hour_filter == "B" and local_hour == 15:
            continue
        if hour_filter == "C" and local_hour not in {2, 3, 4, 5, 19, 20}:
            continue
        values = [row["ema20"], row["ema50"], row["hourly_close"], row["ema200"], row["atr"]]
        if any(pd.isna(value) for value in values):
            continue
        direction = None
        if (row["hourly_close"] > row["ema200"] and row["ema20"] > row["ema50"]
                and previous["close"] <= previous["ema20"] and row["close"] > row["ema20"] and row["close"] > row["open"]):
            direction = "BUY"
        elif (row["hourly_close"] < row["ema200"] and row["ema20"] < row["ema50"]
                and previous["close"] >= previous["ema20"] and row["close"] < row["ema20"] and row["close"] < row["open"]):
            direction = "SELL"
        if direction is None:
            continue
        entry_index = i + 1
        entry = float(minute_data.iloc[entry_index]["open"])
        matching_times = sweep_times[direction]
        position = bisect_right(matching_times, timestamp) - 1
        if position < 0:
            continue
        sweep = sweep_records[direction][position]
        sweep_age = (timestamp - sweep["time"]).total_seconds() / 60.0
        if sweep_age < 0 or sweep_age > SWEEP_LOOKBACK_MINUTES:
            continue
        buffer = SWEEP_BUFFER_TICKS * TICK_SIZE
        if direction == "BUY":
            stop = np.floor((sweep["extreme"] - buffer) / TICK_SIZE) * TICK_SIZE
            if stop >= entry:
                continue
        else:
            stop = np.ceil((sweep["extreme"] + buffer) / TICK_SIZE) * TICK_SIZE
            if stop <= entry:
                continue
        risk_points = abs(entry - stop)
        if risk_points <= 0 or risk_points > MAX_SWEEP_STOP_POINTS:
            continue
        signals.append({"direction": direction, "signal_time": timestamp, "entry": entry, "stop": float(stop)})
    return signals
