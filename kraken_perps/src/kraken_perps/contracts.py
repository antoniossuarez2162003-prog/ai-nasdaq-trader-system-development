"""Contract specifications and margin, read from a Kraken ``/instruments`` snapshot.

The margin schedule is taken from the instrument's per-platform ``marginSchedules`` entry for the chosen platform
and client class. The generic ``retailMarginLevels``/``marginLevels`` fields are never used as a fallback: on
2026-12-30 they allowed 100x on PF_XBTUSD while the ``europa`` retail schedule allowed 10x.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

EEA_RETAIL_LEVERAGE_CAP = 10.0
DEFAULT_PLATFORM = "europa"  # inferred EEA platform; see the feasibility report, section 7
DEFAULT_CLIENT_CLASS = "retail"


class SpecError(ValueError):
    pass


@dataclass(frozen=True)
class MarginTier:
    threshold: float      # position notional (quote currency) from which this tier applies
    initial: float
    maintenance: float


@dataclass(frozen=True)
class ContractSpec:
    symbol: str
    base: str
    quote: str
    tick_size: float
    contract_size: float
    qty_precision: int
    max_position: float
    max_relative_funding: float | None
    platform: str
    client_class: str
    tiers: tuple[MarginTier, ...]
    tradeable: bool
    suspended: bool
    post_only: bool

    @property
    def min_qty(self) -> float:
        return 10.0 ** (-self.qty_precision)

    def tier_for(self, notional: float) -> MarginTier:
        n = abs(notional)
        tier = self.tiers[0]
        for t in self.tiers:
            if n >= t.threshold:
                tier = t
        return tier

    def initial_margin(self, notional: float) -> float:
        return abs(notional) * self.tier_for(notional).initial

    def maintenance_margin(self, notional: float) -> float:
        return abs(notional) * self.tier_for(notional).maintenance

    def max_leverage(self, notional: float = 0.0, cap: float = EEA_RETAIL_LEVERAGE_CAP) -> float:
        return min(cap, 1.0 / self.tier_for(notional).initial)

    def round_qty(self, qty: float) -> float:
        """Round toward zero to the tradable quantity step (never rounds a position up)."""
        step = self.min_qty
        n = math.floor(abs(qty) / step + 1e-9)
        return math.copysign(round(n * step, max(self.qty_precision, 0)), qty) if n else 0.0

    def round_price(self, price: float) -> float:
        return round(round(price / self.tick_size) * self.tick_size, 10)

    def notional(self, qty: float, price: float) -> float:
        return abs(qty) * self.contract_size * price


def spec_from_instruments(payload: dict, symbol: str, platform: str = DEFAULT_PLATFORM,
                          client_class: str = DEFAULT_CLIENT_CLASS) -> ContractSpec:
    if payload.get("result") != "success" or not isinstance(payload.get("instruments"), list):
        raise SpecError("not a successful /instruments payload")
    found = [i for i in payload["instruments"] if str(i.get("symbol", "")).upper() == symbol.upper()]
    if len(found) != 1:
        raise SpecError(f"{symbol}: expected exactly one instrument, found {len(found)}")
    inst = found[0]
    if inst.get("type") != "flexible_futures":
        raise SpecError(f"{symbol}: unsupported instrument type {inst.get('type')!r}")
    sched = ((inst.get("marginSchedules") or {}).get(platform) or {}).get(client_class)
    if not sched:
        raise SpecError(f"{symbol}: no {client_class!r} margin schedule for platform {platform!r} "
                        "(generic margin levels are deliberately not used)")
    tiers = []
    for lv in sched:
        t = MarginTier(float(lv["numNonContractUnits"]), float(lv["initialMargin"]), float(lv["maintenanceMargin"]))
        if not (0 < t.maintenance <= t.initial <= 1):
            raise SpecError(f"{symbol}: invalid margin tier {lv}")
        tiers.append(t)
    tiers.sort(key=lambda t: t.threshold)
    if tiers[0].threshold != 0:
        raise SpecError(f"{symbol}: margin schedule does not start at notional 0")
    return ContractSpec(
        symbol=inst["symbol"], base=str(inst.get("base", "")), quote=str(inst.get("quote", "")),
        tick_size=float(inst["tickSize"]), contract_size=float(inst["contractSize"]),
        qty_precision=int(inst["contractValueTradePrecision"]), max_position=float(inst["maxPositionSize"]),
        max_relative_funding=(float(inst["maxRelativeFundingRate"]) if "maxRelativeFundingRate" in inst else None),
        platform=platform, client_class=client_class, tiers=tuple(tiers),
        tradeable=bool(inst.get("tradeable")), suspended=bool(inst.get("suspended")),
        post_only=bool(inst.get("postOnly")))
