"""Pre-registered dataset catalogue and research splits.

Roles are fixed BEFORE any v2 strategy is evaluated (see docs/PREREGISTRATION.md):
  DEVELOPMENT  - may be used for rule design, parameter selection and model training
  VALIDATION   - used to compare candidates chosen on DEVELOPMENT (small: 1 week)
  HOLDOUT      - locked; evaluated exactly once, after all choices are frozen
  EXPLORATORY  - provenance unverified; results reported separately, never decisive
Paths are relative to the original project root (AI_NASDAQ_TRADER_RECOVERED_20261219).
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class DatasetSpec:
    key: str
    path: str
    instrument: str
    kind: str
    contract: str | None
    notes: tuple[str, ...]


@dataclass(frozen=True)
class Split:
    name: str
    dataset: str
    role: str
    start_utc: str
    end_utc: str  # exclusive

    def mask(self, index: pd.DatetimeIndex):
        return (index >= pd.Timestamp(self.start_utc)) & (index < pd.Timestamp(self.end_utc))


DATASETS = {
    "MNQZ26_EXT": DatasetSpec(
        "MNQZ26_EXT", "OOS_DATA/MNQ_DEC26_2026_09_TO_11.txt", "MNQ", "EXACT_MNQ", "MNQZ26",
        ("NinjaTrader export; source provenance not recorded by original authors",
         "overlaps frozen main file on 62,101 timestamps with 19 value differences (per prior audit)")),
    "MNQZ26_MAIN_FROZEN": DatasetSpec(
        "MNQZ26_MAIN_FROZEN", "mnq_dec26_1m_extended.txt", "MNQ", "EXACT_MNQ", "MNQZ26",
        ("frozen main dataset used for all V5 development (in-sample, heavily examined)",)),
    "MNQU25": DatasetSpec(
        "MNQU25", "OOS_DATA/MNQ_SEP25_2025_06_TO_09.txt", "MNQ", "UNVERIFIED_MNQ", "MNQU25",
        ("MNQ-labelled 2025 file; contract/roll provenance unverified (prior audit)",)),
    "NQ_PROXY_DEC26": DatasetSpec(
        "NQ_PROXY_DEC26", "OOS_DATA/NQ_PROXY/NQ_PROXY_1M_20261122_TO_20261217.txt", "NQ", "NQ_PROXY", None,
        ("NQ1 continuous series from a public endpoint; shifted to bar-close; NQ volume, not MNQ",
         "price-only proxy: MNQ $2/point applied in simulation; never merge into MNQ data")),
}

SPLITS = [
    Split("DEV_2026", "MNQZ26_EXT", "DEVELOPMENT", "2026-09-10 22:00:00+00:00", "2026-11-14 00:00:00+00:00"),
    Split("VAL_2026", "MNQZ26_EXT", "VALIDATION", "2026-11-14 00:00:00+00:00", "2026-11-21 00:00:00+00:00"),
    Split("HOLDOUT_NQ_PROXY", "NQ_PROXY_DEC26", "HOLDOUT", "2026-11-22 00:00:00+00:00", "2026-12-18 00:00:00+00:00"),
    Split("EXPLORATORY_2025", "MNQU25", "EXPLORATORY", "2025-06-12 22:00:00+00:00", "2025-09-11 00:00:00+00:00"),
]


def split(name: str) -> Split:
    for s in SPLITS:
        if s.name == name:
            return s
    raise KeyError(name)


# ---------------------------------------------------------------------------------------------
# Phase N (docs/phase_n/PHASE_N_PLAN.md): the final holdout is PERMANENTLY quarantined.
# Any bar from ANY source whose close time falls inside a quarantine window may not be used for
# research, optimisation or selection. The only exemption is DATA_INTEGRITY work (e.g. the
# DATA-05 roll investigation), which compares prices between sources and computes no strategy
# result; every exempt use is recorded by the caller.
# ---------------------------------------------------------------------------------------------
QUARANTINE_WINDOWS = (
    ("FINAL_HOLDOUT_2026", "2026-11-22 00:00:00+00:00", "2026-12-18 00:00:00+00:00"),
)
PURPOSES = ("RESEARCH", "DATA_INTEGRITY")


class QuarantineError(RuntimeError):
    pass


def quarantine_mask(index: pd.DatetimeIndex):
    import numpy as np
    m = np.zeros(len(index), dtype=bool)
    for _, a, b in QUARANTINE_WINDOWS:
        m |= (index >= pd.Timestamp(a)) & (index < pd.Timestamp(b))
    return m


def guard(frame: pd.DataFrame, purpose: str = "RESEARCH") -> pd.DataFrame:
    """Return ``frame`` unchanged if it holds no quarantined bar; raise otherwise (RESEARCH)."""
    if purpose not in PURPOSES:
        raise ValueError(f"unknown purpose {purpose!r}")
    n = int(quarantine_mask(frame.index).sum())
    if n and purpose != "DATA_INTEGRITY":
        raise QuarantineError(f"{n} bars fall inside the permanently locked holdout window; "
                              "Phase N research may not use them")
    return frame


# Phase N research samples (pre-registered in docs/phase_n/HYPOTHESIS_REGISTRY.md). Every hypothesis is
# evaluated once on BOTH samples with the same fixed rules; a hypothesis is "promising" only if it passes in
# both (replication). Neither sample overlaps the quarantine. Data after the quarantine (from 2026-12-18) is
# reserved for a prospective forward test and is not part of Phase N.
PHASE_N_SPLITS = [
    Split("N_SAMPLE_2025", "MNQU25", "REPLICATION", "2025-06-12 22:00:00+00:00", "2025-09-11 00:00:00+00:00"),
    Split("N_SAMPLE_2026", "MNQZ26_EXT", "REPLICATION", "2026-09-10 22:00:00+00:00", "2026-11-21 00:00:00+00:00"),
]


def phase_n_split(name: str) -> Split:
    for s in PHASE_N_SPLITS:
        if s.name == name:
            return s
    raise KeyError(name)
