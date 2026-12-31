"""Deterministic local simulator for one Kraken linear perpetual.

Execution model (all choices are deliberately conservative and documented):

Orders. The strategy is called at each bar CLOSE with history up to that bar only, and returns one of:
``None`` (keep any working order), a number or ``MarketOrder`` (target position, executed at the next bar's
OPEN with ``slippage_ticks`` adverse slippage, taker fee), ``LimitOrder`` (replaces any working order) or
``Cancel()``. There is no lookahead.

Limit orders. Price is rounded to the tick on the passive side (buys down, sells up). At placement it is compared
with the bar close:
- a post-only order that would cross (buy >= close, sell <= close) is REJECTED, as the exchange would;
- a non-post-only order that would cross executes at the next open as a TAKER if the open is still marketable,
  at the open (plus slippage) capped at the limit price;
- otherwise it RESTS. A resting order fills only if the bar trades THROUGH its price by at least one tick
  (buy: low <= price - tick; sell: high >= price + tick). Touching is not enough, because candles show nothing
  about queue position. Fills are all-or-nothing at the limit price with the MAKER fee. An unfilled order expires
  after ``expire_bars`` bars.
- Partial fills (optional): with ``max_participation`` set, a resting order fills at most that fraction of the
  bar's reported volume per bar (rounded down to the contract step); the rest keeps working until it fills or
  expires. With it unset, fills are all-or-nothing as above.

Spread. ``half_spread_ticks`` is added to every taker price on top of ``slippage_ticks`` (buys pay up, sells
receive less). Candles carry no quotes, so this is an assumption, reported in the metrics.

Emergency stop. ``stop_check`` (a callable) is polled at every bar; once it returns True the kill switch trips
with reason EMERGENCY_STOP: working orders are cancelled and the position is flattened at the next open.

Fees. Taken from a Kraken fee schedule; the tier follows the trailing 30-day traded notional (simulated fills plus
``prior_30d_volume``). Maker fees may be negative (rebates).

Funding is settled on the position held at each hour boundary, before orders at that time execute:
cash += -qty * contract_size * price * relativeFundingRate (positive rate: longs pay). The price is a mark-price
proxy: the open of the bar at or containing the boundary, or the last close across a data gap. An hour boundary
with an open position and no funding record is counted as missing and reported, never guessed.

Liquidation is checked against the bar's adverse extreme after any fills in that bar. If equity there is at or
below maintenance margin, the position is closed at that extreme with the taker fee. Real liquidation happens at
the liquidation price, so this overstates the loss.

Risk. Exposure increases are rejected above the leverage cap (the stricter of the limit, the contract's margin
tier and 10x), the position limit, when the contract is suspended or not tradeable, or (for taker orders) when it
is post-only. Daily-loss and max-drawdown limits are checked at bar close and trip a kill switch: working orders
are cancelled, the position is flattened at the next open, and only reductions are allowed afterwards.
"""
from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from . import assert_simulation_only
from .contracts import EEA_RETAIL_LEVERAGE_CAP, ContractSpec
from .fees import FeeSchedule
from .market_data import INTERVAL_MS, Candle, FundingRate

HOUR_MS = 3_600_000
DAY_MS = 86_400_000
VOLUME_WINDOW_MS = 30 * DAY_MS


@dataclass(frozen=True)
class MarketOrder:
    target: float


@dataclass(frozen=True)
class LimitOrder:
    target: float
    price: float
    post_only: bool = True
    expire_bars: int = 1


@dataclass(frozen=True)
class Cancel:
    pass


@dataclass(frozen=True)
class RiskLimits:
    max_leverage: float = 5.0
    daily_loss_limit: float = 0.03
    max_drawdown_limit: float = 0.15
    max_position: float | None = None


@dataclass(frozen=True)
class Fill:
    time_ms: int
    qty: float       # signed change in position
    price: float
    fee: float       # negative = rebate received
    realized_pnl: float
    reason: str
    liquidity: str   # "maker" or "taker"


@dataclass(frozen=True)
class Event:
    time_ms: int
    kind: str
    detail: str


@dataclass
class SimResult:
    fills: list[Fill] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)
    equity_curve: list[tuple[int, float]] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)


class History(Sequence):
    """Read-only view of candles[0:end]; the strategy cannot see later bars."""

    def __init__(self, candles: Sequence[Candle], end: int):
        self._c, self._end = candles, end

    def __len__(self) -> int:
        return self._end

    def __getitem__(self, i):
        if isinstance(i, slice):
            return [self._c[j] for j in range(*i.indices(self._end))]
        if i < 0:
            i += self._end
        if not 0 <= i < self._end:
            raise IndexError(i)
        return self._c[i]


Instruction = "float | MarketOrder | LimitOrder | Cancel | None"
Strategy = Callable[[History, float, float], Instruction]


@dataclass
class _Working:
    target: float
    price: float
    side: int            # +1 buy, -1 sell
    post_only: bool
    last_bar: int        # index of the last bar in which it may fill
    take_at_open: bool   # non-post-only order that was marketable at placement


class Simulator:
    def __init__(self, spec: ContractSpec, candles: Sequence[Candle], interval: str, fees: FeeSchedule,
                 funding: Sequence[FundingRate] = (), limits: RiskLimits = RiskLimits(),
                 initial_equity: float = 1_000.0, slippage_ticks: int = 1, half_spread_ticks: int = 0,
                 max_participation: float | None = None, stop_check: Callable[[], bool] | None = None):
        assert_simulation_only()
        if interval not in INTERVAL_MS:
            raise ValueError(f"unsupported interval {interval!r}")
        if not candles:
            raise ValueError("no candles")
        for a, b in zip(candles, candles[1:]):
            if b.time_ms <= a.time_ms:
                raise ValueError("candles must be strictly increasing")
        if initial_equity <= 0:
            raise ValueError("initial equity must be positive")
        if not isinstance(fees, FeeSchedule):
            raise TypeError("fees must be a FeeSchedule (load one from a /feeschedules capture)")
        self.spec, self.candles, self.interval = spec, list(candles), interval
        self.step = INTERVAL_MS[interval]
        self.funding = {f.time_ms: f for f in funding}
        self.fees, self.limits = fees, limits
        if half_spread_ticks < 0 or slippage_ticks < 0:
            raise ValueError("slippage and spread must be non-negative")
        if max_participation is not None and not 0 < max_participation <= 1:
            raise ValueError("max_participation must be in (0, 1]")
        self.initial_equity = float(initial_equity)
        self.slip = int(slippage_ticks) + int(half_spread_ticks)   # total adverse ticks on taker fills
        self.half_spread = int(half_spread_ticks)
        self.participation, self.stop_check = max_participation, stop_check

    # --- accounting -------------------------------------------------------------------------------------------
    def _equity(self, price: float) -> float:
        return self.cash + self.qty * self.spec.contract_size * (price - self.entry)

    def _volume_30d(self, t: int) -> float:
        while self.vol_window and self.vol_window[0][0] <= t - VOLUME_WINDOW_MS:
            self.vol_sum -= self.vol_window.popleft()[1]
        return self.fees.prior_30d_volume + self.vol_sum

    def _trade(self, t: int, target: float, price: float, reason: str, liquidity: str) -> None:
        delta = target - self.qty
        if delta == 0:
            return
        notional = self.spec.notional(delta, price)
        fee = notional * self.fees.rate(self._volume_30d(t), maker=(liquidity == "maker"))
        realized = 0.0
        if self.qty and math.copysign(1, delta) != math.copysign(1, self.qty):
            closed = min(abs(delta), abs(self.qty))
            realized = closed * self.spec.contract_size * (price - self.entry) * math.copysign(1, self.qty)
        new_qty = round(target, 12)
        if new_qty == 0:
            self.entry = 0.0
        elif self.qty == 0 or math.copysign(1, new_qty) != math.copysign(1, self.qty):
            self.entry = price                                   # opened, or flipped through zero
        elif abs(new_qty) > abs(self.qty):
            self.entry = (self.entry * abs(self.qty) + price * abs(delta)) / abs(new_qty)
        self.cash += realized - fee
        self.qty = new_qty
        self.fees_paid += fee
        self.realized += realized
        self.vol_window.append((t, notional))
        self.vol_sum += notional
        self.n_maker += liquidity == "maker"
        self.res.fills.append(Fill(t, delta, price, fee, realized, reason, liquidity))
        eq = self._equity(price)
        if new_qty:
            lev = self.spec.notional(new_qty, price) / eq if eq > 0 else math.inf
            self.max_lev_used = max(self.max_lev_used, lev)

    def _event(self, t: int, kind: str, detail: str) -> None:
        self.res.events.append(Event(t, kind, detail))

    def _funding_due(self, t_from: int, t_to: int, price_at: Callable[[int], float]) -> None:
        """Settle every hour boundary h with t_from < h <= t_to."""
        h = (t_from // HOUR_MS + 1) * HOUR_MS
        while h <= t_to:
            if self.qty:
                f = self.funding.get(h)
                if f is None:
                    self.missing_funding += 1
                    if self.missing_funding == 1:
                        self._event(h, "FUNDING_DATA_MISSING", "position open at an hour with no funding record")
                else:
                    amt = -self.qty * self.spec.contract_size * price_at(h) * f.relative
                    self.cash += amt
                    self.funding_paid += amt
            h += HOUR_MS

    def _risk_ok(self, t: int, target: float, price: float, liquidity: str) -> bool:
        """Checks for a change to ``target`` at ``price``; reductions always pass."""
        increases = abs(target) > abs(self.qty) or (self.qty and target and
                                                     math.copysign(1, target) != math.copysign(1, self.qty))
        if not increases:
            return True
        reject = None
        if self.killed:
            reject = f"kill switch active ({self.kill_reason}); only reductions allowed"
        elif not self.spec.tradeable or self.spec.suspended:
            reject = "contract not tradeable or suspended"
        elif self.spec.post_only and liquidity == "taker":
            reject = "contract is post-only; taker orders are not accepted"
        else:
            pos_cap = min(self.spec.max_position, self.limits.max_position or math.inf)
            eq, notional = self._equity(price), self.spec.notional(target, price)
            cap = min(self.limits.max_leverage, self.spec.max_leverage(notional, EEA_RETAIL_LEVERAGE_CAP))
            if abs(target) > pos_cap:
                reject = f"target {target} exceeds position limit {pos_cap}"
            elif eq <= 0 or notional / eq > cap + 1e-12:
                reject = f"leverage {notional / eq if eq > 0 else math.inf:.2f}x > cap {cap:.2f}x"
        if reject:
            self._event(t, "REJECTED", reject)
            return False
        return True

    def _kill(self, t: int, reason: str) -> None:
        if not self.killed:
            self.killed, self.kill_reason = True, reason
            self._event(t, "KILL_SWITCH", reason)
            if self.working:
                self.working = None
                self._event(t, "CANCELLED", "working order cancelled by kill switch")

    # --- orders -----------------------------------------------------------------------------------------------
    def _place(self, i: int, instr, close: float, t: int):
        """Turn a strategy instruction into a pending market target (returned) or a working limit order."""
        if instr is None:
            return None
        if isinstance(instr, Cancel):
            if self.working:
                self.working = None
                self._event(t, "CANCELLED", "cancelled by strategy")
            return None
        if self.working:
            self.working = None
            self._event(t, "CANCELLED", "replaced by a new instruction")
        if isinstance(instr, MarketOrder):
            return float(instr.target)
        if isinstance(instr, LimitOrder):
            target = self.spec.round_qty(instr.target)
            if target == self.qty:
                return None
            if instr.expire_bars < 1:
                raise ValueError("expire_bars must be >= 1")
            side = 1 if target > self.qty else -1
            tick = self.spec.tick_size
            px = (math.floor if side > 0 else math.ceil)(round(instr.price / tick, 9)) * tick
            if px <= 0:
                self._event(t, "REJECTED", f"limit price {instr.price} is not positive")
                return None
            crosses = px >= close if side > 0 else px <= close
            if crosses and instr.post_only:
                self._event(t, "REJECTED", f"post-only limit {px} would cross the market ({close})")
                return None
            self.working = _Working(target, px, side, instr.post_only, i + instr.expire_bars, crosses)
            self.n_limits += 1
            return None
        return float(instr)                                    # bare number = market target

    def _work_limit(self, j: int, c: Candle) -> None:
        w = self.working
        if w is None:
            return
        if j > w.last_bar:
            self.working = None
            return self._event(c.time_ms, "LIMIT_EXPIRED", f"{'buy' if w.side > 0 else 'sell'} {w.target} @ {w.price}")
        tick = self.spec.tick_size
        if w.take_at_open and (c.open <= w.price if w.side > 0 else c.open >= w.price):
            price = min(c.open + self.slip * tick, w.price) if w.side > 0 else max(c.open - self.slip * tick, w.price)
            self.working = None
            if self._risk_ok(c.time_ms, w.target, price, "taker"):
                self._trade(c.time_ms, w.target, price, "LIMIT_TAKER", "taker")
            return
        through = c.low <= w.price - tick if w.side > 0 else c.high >= w.price + tick
        if not through:
            return
        target, reason = w.target, "LIMIT_MAKER"
        if self.participation is not None:
            cap = self.spec.round_qty(self.participation * max(c.volume, 0.0))
            remaining = w.target - self.qty
            if cap <= 0:
                return self._event(c.time_ms, "NO_FILL_VOLUME", "price traded through but bar volume allows no fill")
            if abs(remaining) > cap:
                target, reason = self.qty + math.copysign(cap, remaining), "LIMIT_MAKER_PARTIAL"
        if target == w.target:
            self.working = None
        if self._risk_ok(c.time_ms, target, w.price, "maker"):
            self._trade(c.time_ms, target, w.price, reason, "maker")
            self.n_partial += reason == "LIMIT_MAKER_PARTIAL"
        else:
            self.working = None

    # --- main loop --------------------------------------------------------------------------------------------
    def run(self, strategy: Strategy) -> SimResult:
        self.res = SimResult()
        self.cash, self.qty, self.entry = self.initial_equity, 0.0, 0.0
        self.fees_paid = self.funding_paid = self.realized = 0.0
        self.missing_funding, self.killed, self.kill_reason = 0, False, ""
        self.liquidations = self.n_maker = self.n_limits = self.n_partial = 0
        self.max_lev_used = 0.0
        self.vol_window, self.vol_sum = deque(), 0.0
        self.working: _Working | None = None
        pending: float | None = None
        peak = day = day_start = None
        prev_t = self.candles[0].time_ms - self.step
        prev_close = self.candles[0].open
        for i, c in enumerate(self.candles):
            t = c.time_ms
            self._funding_due(prev_t, t, lambda h: c.open if h == t else prev_close)
            if day != t // DAY_MS:
                day, day_start = t // DAY_MS, self._equity(c.open)
            if self.stop_check is not None and not self.killed and self.stop_check():
                self._kill(t, "EMERGENCY_STOP")
            if self.killed and self.qty:
                pending = 0.0
            if pending is not None:
                target = self.spec.round_qty(pending)
                pending = None
                if target != self.qty:
                    price = c.open + math.copysign(self.slip * self.spec.tick_size, target - self.qty)
                    if self._risk_ok(t, target, price, "taker"):
                        self._trade(t, target, price, "KILL_FLATTEN" if self.killed else "MARKET", "taker")
            self._work_limit(i, c)
            if self.qty:
                worst = c.low if self.qty > 0 else c.high
                if self._equity(worst) <= self.spec.maintenance_margin(self.spec.notional(self.qty, worst)):
                    self.liquidations += 1
                    self._trade(t, 0.0, worst, "LIQUIDATION", "taker")
                    self._kill(t, "LIQUIDATED")
            # funding boundaries strictly inside this bar use this bar's open as the price proxy
            self._funding_due(t, t + self.step - 1, lambda h: c.open)
            close_t = t + self.step
            eq = self._equity(c.close)
            self.res.equity_curve.append((close_t, eq))
            peak = eq if peak is None else max(peak, eq)
            if eq <= day_start * (1 - self.limits.daily_loss_limit):
                self._kill(close_t, f"DAILY_LOSS_LIMIT {self.limits.daily_loss_limit:.1%}")
            if eq <= peak * (1 - self.limits.max_drawdown_limit):
                self._kill(close_t, f"MAX_DRAWDOWN_LIMIT {self.limits.max_drawdown_limit:.1%}")
            if not self.killed:
                pending = self._place(i, strategy(History(self.candles, i + 1), self.qty, eq), c.close, close_t)
            prev_t, prev_close = t + self.step - 1, c.close
        end_t = self.res.equity_curve[-1][0]
        if pending is not None and self.spec.round_qty(pending) != self.qty:
            self._event(end_t, "UNFILLED_AT_END", f"market target {pending} after the last bar")
        if self.working:
            self._event(end_t, "UNFILLED_AT_END", f"working limit {self.working.target} @ {self.working.price}")
        curve = [e for _, e in self.res.equity_curve]
        mdd, pk = 0.0, curve[0]
        for e in curve:
            pk = max(pk, e)
            mdd = max(mdd, (pk - e) / pk if pk > 0 else 0.0)
        final = curve[-1]
        self.res.metrics = {
            "symbol": self.spec.symbol, "interval": self.interval, "bars": len(self.candles),
            "initial_equity": self.initial_equity, "final_equity": final,
            "return": final / self.initial_equity - 1, "max_drawdown": mdd,
            "fills": len(self.res.fills), "maker_fills": self.n_maker, "limit_orders": self.n_limits,
            "fees": self.fees_paid, "funding": self.funding_paid, "realized_pnl": self.realized,
            "traded_notional": sum(self.spec.notional(f.qty, f.price) for f in self.res.fills),
            "open_qty": self.qty, "liquidations": self.liquidations,
            "rejected": sum(e.kind == "REJECTED" for e in self.res.events),
            "killed": self.killed, "kill_reason": self.kill_reason,
            "missing_funding_hours": self.missing_funding,
            "fee_schedule": self.fees.name, "fee_source": self.fees.source,
            "max_leverage_used": self.max_lev_used, "partial_fills": self.n_partial, "half_spread_ticks": self.half_spread,
            "slippage_ticks": self.slip - self.half_spread, "max_participation": self.participation,
        }
        return self.res


def flat(history: History, position: float, equity: float) -> float:
    """Engine check only: always flat."""
    return 0.0


def hold(qty: float) -> Strategy:
    """Engine check only (not a trading strategy): hold a fixed position from the first bar."""
    return lambda history, position, equity: qty
