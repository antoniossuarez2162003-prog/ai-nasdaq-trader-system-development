"""Fee schedules from Kraken's public ``/derivatives/api/v3/feeschedules`` endpoint.

The API gives fees in PERCENT (``0.05`` means 0.05%); they are stored here as fractions. The tier is chosen by
trailing 30-day traded USD volume. Maker fees can be negative (rebates) at high tiers.

Observed on 2026-12-30: "Linear Multi-Collateral Rebate Fees" (Kraken Pro / API) starts at 0.02% maker and 0.05%
taker; "Consumer Linear Fees" (Kraken app) is 0.25% for both. Which one applies depends on how the account trades.
"""
from __future__ import annotations

from dataclasses import dataclass

PRO_SCHEDULE = "Linear Multi-Collateral Rebate Fees"
APP_SCHEDULE = "Consumer Linear Fees"


class FeeError(ValueError):
    pass


@dataclass(frozen=True)
class FeeTier:
    volume: float   # trailing 30-day USD volume from which the tier applies
    maker: float    # fraction of notional (may be negative = rebate)
    taker: float


@dataclass(frozen=True)
class FeeSchedule:
    name: str
    tiers: tuple[FeeTier, ...]
    source: str
    prior_30d_volume: float = 0.0   # account volume before the simulation starts

    @classmethod
    def flat(cls, taker: float, maker: float | None = None, source: str = "flat rate (tests or what-if)"):
        return cls("flat", (FeeTier(0.0, taker if maker is None else maker, taker),), source)

    def tier_for(self, volume_30d: float) -> FeeTier:
        tier = self.tiers[0]
        for t in self.tiers:
            if volume_30d >= t.volume:
                tier = t
        return tier

    def rate(self, volume_30d: float, maker: bool) -> float:
        t = self.tier_for(volume_30d)
        return t.maker if maker else t.taker


def fee_schedule_from_payload(payload: dict, name: str = PRO_SCHEDULE, prior_30d_volume: float = 0.0,
                              source: str = "") -> FeeSchedule:
    if payload.get("result") != "success" or not isinstance(payload.get("feeSchedules"), list):
        raise FeeError("not a successful /feeschedules payload")
    found = [s for s in payload["feeSchedules"] if s.get("name") == name]
    if len(found) != 1:
        names = sorted(s.get("name", "") for s in payload["feeSchedules"])
        raise FeeError(f"fee schedule {name!r}: found {len(found)}; available: {names}")
    tiers = []
    for t in found[0]["tiers"]:
        tier = FeeTier(float(t["usdVolume"]), float(t["makerFee"]) / 100.0, float(t["takerFee"]) / 100.0)
        if not (-0.01 < tier.maker < 0.05 and 0 <= tier.taker < 0.05):
            raise FeeError(f"implausible fee tier {t}")
        tiers.append(tier)
    tiers.sort(key=lambda x: x.volume)
    if not tiers or tiers[0].volume != 0:
        raise FeeError(f"{name}: tiers must start at volume 0")
    return FeeSchedule(name, tuple(tiers), source or f"Kraken /feeschedules: {name}", float(prior_30d_volume))
