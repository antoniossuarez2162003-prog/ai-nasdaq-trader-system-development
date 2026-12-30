"""Deterministic local simulator for one Kraken linear perpetual.

Execution model (all choices are deliberately conservative and documented):
- The strategy is called at each bar CLOSE with history up to that bar only. It returns a target position
  (contracts, signed) or None. The target is executed at the NEXT bar's OPEN, with ``slippage_ticks`` of adverse
  slippage and the taker fee. There is no lookahead.
- Funding is settled on the position held at each hour boundary, before orders at that time execute:
  cash += -qty * contract_size * price * relativeFundingRate (positive rate: longs pay). The price is a mark-price
  proxy: the open of the bar at or containing the boundary, or the last close across a data gap. An hour boundary
  with an open position and no funding record is counted as missing and reported, never guessed.
- Liquidation is checked against the bar's adverse extreme (low for longs, high for shorts). If equity there is at
  or below maintenance margin, the position is closed at that extreme with the taker fee. Real liquidation happens
  at the liquidation price, so this overstates the loss.
- Risk: exposure increases are rejected above the leverage cap (the stricter of the limit, the contract's margin
  tier and 10x), the position limit, or when the contract is suspended or post-only. The daily-loss and
  max-drawdown limits are checked at bar close and trip a kill switch: the position is flattened at the next open
  and only reductions are allowed afterwards.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from . import assert_simulation_only
from .contracts import EEA_RETAIL_LEVERAGE_CAP, ContractSpec
from .market_data import INTERVAL_MS, Candle, FundingRate

HOUR_MS = 3_600_000
DAY_MS = 86_400_000


@dataclass(frozen=True)
class FeeSchedule:
    taker: float = 0.0005
    maker: float = 0.0002
    source: str = "ASSUMPTION: not verified against Kraken's current EEA fee schedule"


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
    fee: float
    realized_pnl: float
    reason: str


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


Strategy = Callable[[History, float, float], "float | None"]


class Simulator:
    def __init__(self, spec: ContractSpec, candles: Sequence[Candle], interval: str,
                 funding: Sequence[FundingRate] = (), fees: FeeSchedule = FeeSchedule(),
                 limits: RiskLimits = RiskLimits(), initial_equity: float = 1_000.0, slippage_ticks: int = 1):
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
        self.spec, self.candles, self.interval = spec, list(candles), interval
        self.step = INTERVAL_MS[interval]
        self.funding = {f.time_ms: f for f in funding}
        self.fees, self.limits = fees, limits
        self.initial_equity, self.slip = float(initial_equity), int(slippage_ticks)

    # --- accounting -------------------------------------------------------------------------------------------
    def _equity(self, price: float) -> float:
        return self.cash + self.qty * self.spec.contract_size * (price - self.entry)

    def _lev_cap(self, notional: float) -> float:
        return min(self.limits.max_leverage, self.spec.max_leverage(notional, EEA_RETAIL_LEVERAGE_CAP))

    def _trade(self, t: int, target: float, ref_price: float, reason: str, slip: bool = True) -> None:
        delta = target - self.qty
        if delta == 0:
            return
        price = ref_price + math.copysign(self.slip * self.spec.tick_size, delta) if slip else ref_price
        fee = self.spec.notional(delta, price) * self.fees.taker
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
        self.res.fills.append(Fill(t, delta, price, fee, realized, reason))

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

    def _execute_target(self, t: int, target: float, price: float) -> None:
        target = self.spec.round_qty(target)
        if target == self.qty:
            return
        increases = abs(target) > abs(self.qty) or (self.qty and target and
                                                     math.copysign(1, target) != math.copysign(1, self.qty))
        if increases:
            if self.killed:
                return self._event(t, "REJECTED", f"kill switch active ({self.kill_reason}); only reductions allowed")
            if not self.spec.tradeable or self.spec.suspended or self.spec.post_only:
                return self._event(t, "REJECTED", "contract not tradeable, suspended or post-only")
            pos_cap = min(self.spec.max_position, self.limits.max_position or math.inf)
            if abs(target) > pos_cap:
                return self._event(t, "REJECTED", f"target {target} exceeds position limit {pos_cap}")
            eq = self._equity(price)
            notional = self.spec.notional(target, price)
            cap = self._lev_cap(notional)
            if eq <= 0 or notional / eq > cap + 1e-12:
                return self._event(t, "REJECTED", f"leverage {notional / eq if eq > 0 else math.inf:.2f}x > cap {cap:.2f}x")
        self._trade(t, target, price, "KILL_FLATTEN" if self.killed else "TARGET")

    def _kill(self, t: int, reason: str) -> None:
        if not self.killed:
            self.killed, self.kill_reason = True, reason
            self._event(t, "KILL_SWITCH", reason)

    # --- main loop --------------------------------------------------------------------------------------------
    def run(self, strategy: Strategy) -> SimResult:
        self.res = SimResult()
        self.cash, self.qty, self.entry = self.initial_equity, 0.0, 0.0
        self.fees_paid = self.funding_paid = self.realized = 0.0
        self.missing_funding, self.killed, self.kill_reason = 0, False, ""
        self.liquidations = 0
        pending: float | None = None
        peak = day = day_start = None
        prev_t = self.candles[0].time_ms - self.step
        prev_close = self.candles[0].open
        for i, c in enumerate(self.candles):
            t = c.time_ms
            boundary_price = {t: c.open}
            self._funding_due(prev_t, t, lambda h: boundary_price.get(h, prev_close))
            if day != t // DAY_MS:
                day, day_start = t // DAY_MS, self._equity(c.open)
            if self.killed and self.qty:
                pending = 0.0
            if pending is not None:
                self._execute_target(t, pending, c.open)
                pending = None
            if self.qty:
                worst = c.low if self.qty > 0 else c.high
                if self._equity(worst) <= self.spec.maintenance_margin(self.spec.notional(self.qty, worst)):
                    self.liquidations += 1
                    self._trade(t, 0.0, worst, "LIQUIDATION", slip=False)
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
                tgt = strategy(History(self.candles, i + 1), self.qty, eq)
                pending = None if tgt is None else float(tgt)
            prev_t, prev_close = t + self.step - 1, c.close
        if pending is not None and self.spec.round_qty(pending) != self.qty:
            self._event(self.res.equity_curve[-1][0], "UNFILLED_AT_END", f"target {pending} after the last bar")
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
            "fills": len(self.res.fills), "fees": self.fees_paid, "funding": self.funding_paid,
            "realized_pnl": self.realized, "open_qty": self.qty, "liquidations": self.liquidations,
            "rejected": sum(e.kind == "REJECTED" for e in self.res.events),
            "killed": self.killed, "kill_reason": self.kill_reason,
            "missing_funding_hours": self.missing_funding, "fee_source": self.fees.source,
        }
        return self.res


def flat(history: History, position: float, equity: float) -> float:
    """Engine check only: always flat."""
    return 0.0


def hold(qty: float) -> Strategy:
    """Engine check only (not a trading strategy): hold a fixed position from the first bar."""
    return lambda history, position, equity: qty
