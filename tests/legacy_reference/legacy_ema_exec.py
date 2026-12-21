"""Verbatim execution logic of the ORIGINAL ema_v5*_backtester.py (simulate_exit / run_one_rr core),
with base.TICK_SIZE=0.25, SLIPPAGE_TICKS=1, POINT_VALUE=2, COMMISSION_PER_SIDE=0 (reference for parity tests)."""
TICK_SIZE, SLIPPAGE_TICKS, POINT_VALUE, COMMISSION_PER_SIDE, CONTRACTS = 0.25, 1, 2.0, 0.0, 1


def simulate_exit(df, entry_index, direction, stop, target):
    slippage = TICK_SIZE * SLIPPAGE_TICKS
    for i in range(entry_index, len(df)):
        bar = df.iloc[i]
        open_price, high, low = float(bar["open"]), float(bar["high"]), float(bar["low"])
        if direction == "BUY":
            stop_hit, target_hit = low <= stop, high >= target
        else:
            stop_hit, target_hit = high >= stop, low <= target
        if stop_hit:
            exit_price = (min(stop, open_price) - slippage) if direction == "BUY" else (max(stop, open_price) + slippage)
            return i, exit_price, "STOP"
        if target_hit:
            return i, target, "TARGET"
    last_index = len(df) - 1
    last_close = float(df.iloc[last_index]["close"])
    exit_price = last_close - slippage if direction == "BUY" else last_close + slippage
    return last_index, exit_price, "END_OF_DATA"


def run_one_rr(df, signals, rr):
    trades = []
    next_available_index = 0
    slippage = TICK_SIZE * SLIPPAGE_TICKS
    for signal in signals:
        entry_index = signal["entry_candle"]
        if entry_index < next_available_index:
            continue
        direction = signal["direction"]
        sign = 1 if direction == "BUY" else -1
        entry = signal["entry"] + sign * slippage
        stop = signal["stop"]
        risk_points = abs(entry - stop)
        if risk_points <= 0:
            continue
        target = entry + sign * risk_points * rr
        exit_index, exit_price, exit_reason = simulate_exit(df, entry_index, direction, stop, target)
        points = (exit_price - entry) * sign
        net = points * POINT_VALUE * CONTRACTS - 2 * COMMISSION_PER_SIDE * CONTRACTS
        trades.append({"entry_time": df.index[entry_index], "exit_time": df.index[exit_index], "entry": entry,
                       "exit": exit_price, "exit_reason": exit_reason, "net_pnl": net, "direction": direction})
        next_available_index = exit_index + 1
    return trades
