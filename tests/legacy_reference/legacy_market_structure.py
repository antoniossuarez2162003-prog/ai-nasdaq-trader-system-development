"""Verbatim logic of the ORIGINAL project's market_structure.py detectors (reference for parity tests).
Copied unchanged in behaviour from AI_NASDAQ_TRADER_RECOVERED_20261219/market_structure.py."""


def detect_swings(df, strength=2):
    results = []
    for i in range(strength, len(df) - strength):
        current_high = df["high"].iloc[i]
        current_low = df["low"].iloc[i]
        left_highs = df["high"].iloc[i - strength:i]
        right_highs = df["high"].iloc[i + 1:i + strength + 1]
        left_lows = df["low"].iloc[i - strength:i]
        right_lows = df["low"].iloc[i + 1:i + strength + 1]
        if current_high > left_highs.max() and current_high > right_highs.max():
            results.append({"type": "SWING HIGH", "price": float(current_high), "candle": i})
        if current_low < left_lows.min() and current_low < right_lows.min():
            results.append({"type": "SWING LOW", "price": float(current_low), "candle": i})
    return results


def detect_liquidity_sweeps(df, swings, strength=2):
    sweeps = []
    for swing in swings:
        level = float(swing["price"])
        swing_type = swing["type"]
        start = swing["candle"] + strength + 1
        for i in range(start, len(df)):
            high = float(df["high"].iloc[i])
            low = float(df["low"].iloc[i])
            close = float(df["close"].iloc[i])
            if swing_type == "SWING HIGH":
                if high > level and close < level:
                    sweeps.append({"type": "BSL SWEEP", "direction": "BEARISH", "level": level, "candle": i})
                    break
            elif swing_type == "SWING LOW":
                if low < level and close > level:
                    sweeps.append({"type": "SSL SWEEP", "direction": "BULLISH", "level": level, "candle": i})
                    break
    return sweeps


def detect_structure_breaks(df, swings):
    events = []
    trend = None
    for i in range(len(df)):
        close = float(df["close"].iloc[i])
        confirmed = [s for s in swings if s["candle"] + 2 < i]
        highs = [s for s in confirmed if s["type"] == "SWING HIGH"]
        lows = [s for s in confirmed if s["type"] == "SWING LOW"]
        if highs:
            high = highs[-1]
            level = high["price"]
            if i > 0 and (df["close"].iloc[i - 1] <= level and close > level):
                event_type = "CHOCH" if trend == "BEARISH" else "BOS"
                events.append({"type": event_type, "direction": "BULLISH", "level": level, "candle": i})
                trend = "BULLISH"
        if lows:
            low = lows[-1]
            level = low["price"]
            if i > 0 and (df["close"].iloc[i - 1] >= level and close < level):
                event_type = "CHOCH" if trend == "BULLISH" else "BOS"
                events.append({"type": event_type, "direction": "BEARISH", "level": level, "candle": i})
                trend = "BEARISH"
    return events
