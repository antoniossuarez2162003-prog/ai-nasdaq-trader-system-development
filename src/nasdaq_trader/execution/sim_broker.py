"""Simulation broker: OHLC bar-driven fills with explicit, conservative assumptions.

Fill rules (all configurable, defaults conservative; see TEST_PLAN.md / BACKTEST_REPORT.md):
* Latency: an order submitted at the close of bar i is first eligible at bar i+latency_bars.
* MARKET: fills at the eligible bar's OPEN + adverse slippage + half spread.
* STOP (entry or stop-loss): triggers when the bar trades through the stop; fills at the
  worse of the stop price and the bar open (gaps), plus adverse slippage.
* LIMIT: requires price to trade THROUGH the limit by ``limit_through_ticks`` (touch-only
  is treated as unfilled: queue-position uncertainty). If the bar opens beyond the limit
  in the favourable direction it fills at the open (``gap_improvement``).
* Same-bar stop and target: stop assumed first (``stop_first``) because OHLC cannot
  establish intrabar order.
* Partial fills: entry fill per bar capped at ``participation`` x bar volume (>= 1 lot if
  volume > 0); the remainder keeps working until expiry.
* Rejections: seeded random rejection probability and a price-band check.
* Idempotency: an authorization id can open at most one bracket (duplicate messages ignored).
Every order must be an AuthorizedOrder verified by the RiskEngine; anything else is rejected.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..contracts import MNQ, ContractSpec
from .broker import Broker
from .orders import AuthorizedOrder, ClosedTrade, Fill, Order, OrderStatus, OrderType


@dataclass(frozen=True)
class CostModel:
    commission_per_side: float = 1.00
    entry_slippage_ticks: int = 1
    stop_slippage_ticks: int = 1
    target_slippage_ticks: int = 0
    spread_ticks: float = 0.0          # extra cost for marketable orders = spread/2

    @staticmethod
    def legacy() -> CostModel:
        """Reproduces the original V5/ICT backtesters: 1-tick entry/stop slippage, no commission."""
        return CostModel(commission_per_side=0.0, entry_slippage_ticks=1, stop_slippage_ticks=1)


@dataclass(frozen=True)
class FillModel:
    latency_bars: int = 1
    limit_through_ticks: int = 1
    gap_improvement: bool = True
    stop_first: bool = True
    children_same_bar: bool = True
    participation: float = 1.0
    reject_prob: float = 0.0
    price_band_pct: float = 5.0
    round_targets: bool = True
    seed: int = 12345

    @staticmethod
    def legacy() -> FillModel:
        """Original backtester conventions: touch fills targets, no gap improvement, unrounded targets."""
        return FillModel(latency_bars=1, limit_through_ticks=0, gap_improvement=False, round_targets=False)


@dataclass
class Bracket:
    bracket_id: str
    auth: AuthorizedOrder
    entry_order_id: str
    position: int = 0                  # contracts currently held (>=0)
    entry_qty_filled: int = 0
    entry_cost: float = 0.0            # sum(price*qty) of entry fills
    entry_time: pd.Timestamp | None = None
    entry_bar: int = -1
    entry_at_open: bool = False
    stop_order_id: str | None = None
    target_order_id: str | None = None
    stop_price: float = 0.0
    target_price: float = 0.0
    exit_fills: list = field(default_factory=list)
    commission: float = 0.0
    mae: float = 0.0
    mfe: float = 0.0
    closed: bool = False
    exit_reason: str = ""

    @property
    def direction(self) -> int:
        return self.auth.intent.direction

    @property
    def avg_entry(self) -> float:
        return self.entry_cost / self.entry_qty_filled if self.entry_qty_filled else float("nan")


class SimBroker(Broker):
    def __init__(self, verifier, spec: ContractSpec = MNQ, costs: CostModel | None = None,
                 fills: FillModel | None = None):
        self.verifier = verifier
        self.spec = spec
        self.costs = costs or CostModel()
        self.fm = fills or FillModel()
        self.rng = np.random.default_rng(self.fm.seed)
        self.orders: dict[str, Order] = {}
        self.brackets: dict[str, Bracket] = {}
        self.by_auth: dict[str, str] = {}
        self.fills: list[Fill] = []
        self.closed: list[ClosedTrade] = []
        self.rejections: list[dict] = []
        self.external_position = 0      # fills not originating from our orders (reconciliation tests)
        self.last_bar_index = -1

    # ------------------------------------------------------------- submission
    def submit_bracket(self, order: AuthorizedOrder, now, bar_index: int) -> tuple[str | None, str]:
        if isinstance(order, AuthorizedOrder) and order.authorization_id in self.by_auth:
            return self.by_auth[order.authorization_id], "DUPLICATE_IGNORED"
        ok, why = self.verifier.verify(order, now) if self.verifier else (False, "NO_VERIFIER")
        if not ok:
            self.rejections.append({"time": now, "reason": why})
            return None, why
        it = order.intent
        if self.fm.reject_prob > 0 and self.rng.random() < self.fm.reject_prob:
            self.rejections.append({"time": now, "reason": "SIM_RANDOM_REJECT", "auth": order.authorization_id})
            return None, "SIM_RANDOM_REJECT"
        ref = it.entry_price if it.entry_price is not None else it.reference_price
        if ref is not None and abs(it.stop_price - ref) / ref * 100 > self.fm.price_band_pct:
            self.rejections.append({"time": now, "reason": "PRICE_BAND", "auth": order.authorization_id})
            return None, "PRICE_BAND"
        bid = uuid.uuid4().hex[:12]
        active = bar_index + self.fm.latency_bars
        eo = Order(order_id=uuid.uuid4().hex[:12], client_order_id=order.authorization_id, bracket_id=bid,
                   role="ENTRY", side=it.direction, type=it.entry_type, qty=order.contracts, price=it.entry_price,
                   submitted_time=now, active_from_bar=active, expires_bar=active + max(1, it.expiry_bars) - 1)
        self.orders[eo.order_id] = eo
        self.brackets[bid] = Bracket(bid, order, eo.order_id, stop_price=it.stop_price)
        self.by_auth[order.authorization_id] = bid
        return bid, "ACCEPTED"

    def cancel(self, order_id: str, reason: str = "") -> bool:
        o = self.orders.get(order_id)
        if o and o.status in (OrderStatus.WORKING, OrderStatus.PARTIAL):
            o.status = OrderStatus.CANCELLED
            o.reject_reason = reason
            return True
        return False

    def flatten_all(self, bar_index: int, reason: str) -> None:
        """Cancel every working order; positions are closed at the next eligible bar's open."""
        for o in self.orders.values():
            if o.status in (OrderStatus.WORKING, OrderStatus.PARTIAL):
                self.cancel(o.order_id, reason)
        for b in self.brackets.values():
            if b.position > 0 and not b.closed:
                fo = Order(order_id=uuid.uuid4().hex[:12], client_order_id=f"flatten-{b.bracket_id}",
                           bracket_id=b.bracket_id, role="FLATTEN", side=-b.direction, type=OrderType.MARKET,
                           qty=b.position, active_from_bar=bar_index + self.fm.latency_bars,
                           expires_bar=10**12)
                self.orders[fo.order_id] = fo
                b.exit_reason = reason

    # ---------------------------------------------------------------- queries
    def net_position(self) -> int:
        return sum(b.position * b.direction for b in self.brackets.values() if not b.closed) + self.external_position

    def has_active(self) -> bool:
        for b in self.brackets.values():
            if b.closed:
                continue
            if b.position > 0:
                return True
            eo = self.orders[b.entry_order_id]
            if eo.status in (OrderStatus.WORKING, OrderStatus.PARTIAL):
                return True
        return False

    def open_brackets(self) -> list[Bracket]:
        return [b for b in self.brackets.values() if not b.closed and b.position > 0]

    def unrealized(self, price: float) -> float:
        return sum((price - b.avg_entry) * b.direction * b.position * self.spec.point_value
                   for b in self.open_brackets())

    def reconcile(self, expected_net_position: int) -> dict:
        actual = self.net_position()
        return {"expected": expected_net_position, "actual": actual, "ok": actual == expected_net_position,
                "external_position": self.external_position}

    def inject_external_fill(self, side: int, qty: int) -> None:
        """Simulate an unexpected fill not produced by our orders (failure-mode testing)."""
        self.external_position += side * qty

    # ---------------------------------------------------------------- engine
    def _slip(self, ticks: float) -> float:
        return ticks * self.spec.tick_size

    def _fill(self, o: Order, b: Bracket, t, qty: int, price: float, intended: float, note: str = "") -> Fill:
        comm = self.costs.commission_per_side * qty
        o.avg_fill_price = (o.avg_fill_price * o.filled_qty + price * qty) / (o.filled_qty + qty)
        o.filled_qty += qty
        o.status = OrderStatus.FILLED if o.filled_qty >= o.qty else OrderStatus.PARTIAL
        f = Fill(o.order_id, b.bracket_id, o.role, t, o.side, qty, float(price), comm,
                 float(o.side * (price - intended)) if intended is not None else 0.0, note)  # adverse>0, improvement<0
        self.fills.append(f)
        b.commission += comm
        return f

    def _target_price(self, b: Bracket) -> float:
        it = b.auth.intent
        if it.target_price is not None:
            return it.target_price
        e = b.avg_entry
        raw = e + b.direction * it.reward_risk * abs(e - b.stop_price)
        if not self.fm.round_targets:
            return raw
        return self.spec.round_down(raw) if b.direction > 0 else self.spec.round_up(raw)  # conservative

    def _arm_children(self, b: Bracket, bar_index: int, same_bar: bool) -> None:
        active = bar_index if same_bar else bar_index + 1
        b.target_price = self._target_price(b)
        for role, typ, px in (("STOP", OrderType.STOP, b.stop_price), ("TARGET", OrderType.LIMIT, b.target_price)):
            oid = b.stop_order_id if role == "STOP" else b.target_order_id
            if oid:  # resize existing child after a partial entry fill
                self.orders[oid].qty = b.position
                continue
            o = Order(order_id=uuid.uuid4().hex[:12], client_order_id=f"{role}-{b.bracket_id}", bracket_id=b.bracket_id,
                      role=role, side=-b.direction, type=typ, qty=b.position, price=px, active_from_bar=active,
                      expires_bar=10**12, oco_group=b.bracket_id)
            self.orders[o.order_id] = o
            if role == "STOP":
                b.stop_order_id = o.order_id
            else:
                b.target_order_id = o.order_id

    def _close_if_flat(self, b: Bracket, t, reason: str) -> ClosedTrade | None:
        if b.position > 0 or b.closed:
            return None
        b.closed = True
        for oid in (b.stop_order_id, b.target_order_id):
            if oid:
                self.cancel(oid, "OCO")
        pv = self.spec.point_value
        gross = sum((f.price - b.avg_entry) * b.direction * f.qty * pv for f in b.exit_fills)
        risk_usd = abs(b.avg_entry - b.stop_price) * pv * b.entry_qty_filled
        net = gross - b.commission
        it = b.auth.intent
        ct = ClosedTrade(b.bracket_id, it.strategy, it.strategy_version, b.auth.authorization_id, b.direction,
                         b.entry_qty_filled, it.signal_time, b.entry_time, b.avg_entry, b.stop_price, b.target_price,
                         t, float(np.average([f.price for f in b.exit_fills], weights=[f.qty for f in b.exit_fills])),
                         b.exit_reason or reason, gross, b.commission, net, risk_usd,
                         net / risk_usd if risk_usd else 0.0, b.mae, b.mfe, dict(it.meta))
        self.closed.append(ct)
        return ct

    def on_bar(self, i: int, t: pd.Timestamp, o: float, h: float, l: float, c: float, v: float) -> list:
        events: list = []
        self.last_bar_index = i
        tick = self.spec.tick_size
        for b in list(self.brackets.values()):
            if b.closed:
                continue
            eo = self.orders[b.entry_order_id]
            d = b.direction
            # ---- entry
            if eo.status in (OrderStatus.WORKING, OrderStatus.PARTIAL) and eo.active_from_bar <= i:
                if i > eo.expires_bar:
                    eo.status = OrderStatus.EXPIRED
                else:
                    cap = eo.remaining if self.fm.participation >= 1.0 else max(1 if v > 0 else 0, int(v * self.fm.participation))
                    qty = min(eo.remaining, cap) if v > 0 else 0
                    px, at_open = None, False
                    half_spread = self.costs.spread_ticks / 2 * tick
                    if qty > 0 and eo.type == OrderType.MARKET:
                        px, at_open = o + d * (self._slip(self.costs.entry_slippage_ticks) + half_spread), True
                        intended = o
                    elif qty > 0 and eo.type == OrderType.STOP:
                        trig = (h >= eo.price) if d > 0 else (l <= eo.price)
                        if trig:
                            base = max(eo.price, o) if d > 0 else min(eo.price, o)
                            px = base + d * (self._slip(self.costs.entry_slippage_ticks) + half_spread)
                            at_open = base == o
                            intended = eo.price
                    elif qty > 0 and eo.type == OrderType.LIMIT:
                        through = self.fm.limit_through_ticks * tick
                        if self.fm.gap_improvement and ((d > 0 and o <= eo.price) or (d < 0 and o >= eo.price)):
                            px, at_open, intended = o, True, eo.price
                        elif (d > 0 and l <= eo.price - through) or (d < 0 and h >= eo.price + through):
                            px, intended = eo.price, eo.price
                    if px is not None:
                        f = self._fill(eo, b, t, qty, px, intended, "entry")
                        events.append(f)
                        first = b.entry_qty_filled == 0
                        b.entry_qty_filled += qty
                        b.entry_cost += px * qty
                        b.position += qty
                        if first:
                            b.entry_time, b.entry_bar, b.entry_at_open = t, i, at_open
                            events.append(("OPENED", b))
                        self._arm_children(b, i, same_bar=self.fm.children_same_bar)
                    if i >= eo.expires_bar and eo.status in (OrderStatus.WORKING, OrderStatus.PARTIAL):
                        eo.status = OrderStatus.EXPIRED
                if eo.status == OrderStatus.EXPIRED and b.position == 0:
                    b.closed = True
                    events.append(("EXPIRED", b))
                    continue
            if b.position <= 0:
                continue
            # ---- MAE/MFE (points, from avg entry)
            if b.entry_bar <= i:
                adverse = (b.avg_entry - l) if d > 0 else (h - b.avg_entry)
                favour = (h - b.avg_entry) if d > 0 else (b.avg_entry - l)
                b.mae, b.mfe = max(b.mae, adverse), max(b.mfe, favour)
            # ---- flatten orders
            for fo in [x for x in self.orders.values() if x.bracket_id == b.bracket_id and x.role == "FLATTEN"
                       and x.status == OrderStatus.WORKING and x.active_from_bar <= i]:
                px = o - d * self._slip(self.costs.stop_slippage_ticks)
                f = self._fill(fo, b, t, b.position, px, o, "flatten")
                b.exit_fills.append(f)
                b.position = 0
                events.append(f)
                ct = self._close_if_flat(b, t, b.exit_reason or "FLATTEN")
                if ct:
                    events.append(ct)
            if b.position <= 0:
                continue
            # ---- bracket children (OCO)
            so, to = self.orders.get(b.stop_order_id), self.orders.get(b.target_order_id)
            if not so or so.active_from_bar > i:
                continue
            same_bar_entry = b.entry_bar == i
            stop_hit = (l <= so.price) if d > 0 else (h >= so.price)
            through = self.fm.limit_through_ticks * tick
            target_allowed = to is not None and (not same_bar_entry or b.entry_at_open)
            tgt_gap = target_allowed and self.fm.gap_improvement and not same_bar_entry and (
                (d > 0 and o >= to.price) or (d < 0 and o <= to.price))
            target_hit = target_allowed and (tgt_gap or ((h >= to.price + through) if d > 0 else (l <= to.price - through)))
            if stop_hit and (self.fm.stop_first or not target_hit):
                base = min(so.price, o) if d > 0 else max(so.price, o)
                if same_bar_entry and not b.entry_at_open:
                    base = so.price  # entry happened intrabar; the open preceded it
                px = base - d * self._slip(self.costs.stop_slippage_ticks)
                f = self._fill(so, b, t, b.position, px, so.price, "stop")
                b.exit_fills.append(f)
                b.position = 0
                events.append(f)
                ct = self._close_if_flat(b, t, "STOP")
            elif target_hit:
                px = o if tgt_gap else to.price
                px -= d * self._slip(self.costs.target_slippage_ticks)
                f = self._fill(to, b, t, b.position, px, to.price, "target")
                b.exit_fills.append(f)
                b.position = 0
                events.append(f)
                ct = self._close_if_flat(b, t, "TARGET")
            else:
                ct = None
            if ct:
                events.append(ct)
        return events

    def force_close_all(self, t, price: float, reason: str) -> list[ClosedTrade]:
        """End-of-data liquidation at ``price`` minus adverse slippage (explicitly labelled)."""
        out = []
        for b in self.open_brackets():
            d = b.direction
            px = price - d * self._slip(self.costs.stop_slippage_ticks)
            fo = Order(order_id=uuid.uuid4().hex[:12], client_order_id=f"eod-{b.bracket_id}", bracket_id=b.bracket_id,
                       role="FLATTEN", side=-d, type=OrderType.MARKET, qty=b.position)
            self.orders[fo.order_id] = fo
            f = self._fill(fo, b, t, b.position, px, price, reason)
            b.exit_fills.append(f)
            b.position = 0
            b.exit_reason = reason
            ct = self._close_if_flat(b, t, reason)
            if ct:
                out.append(ct)
        for o in self.orders.values():
            if o.status in (OrderStatus.WORKING, OrderStatus.PARTIAL):
                o.status = OrderStatus.CANCELLED
        return out
