"""Quarterly equity-index futures contract calendar and rollover handling.

Contract months H(Mar) M(Jun) U(Sep) Z(Dec). Expiry = third Friday of the
contract month. Roll date convention used here: expiry - 8 calendar days (the
Thursday of the week before expiry, when liquidity customarily migrates). This
is a convention, not an exchange rule; it is used to FLAG bars traded while a
contract was not the most liquid (front) contract, and for back-adjusting
stitched series. It never alters prices of single-contract files.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import pandas as pd

MONTH_CODES = {3: "H", 6: "M", 9: "U", 12: "Z"}
CODE_MONTHS = {v: k for k, v in MONTH_CODES.items()}


def third_friday(year: int, month: int) -> dt.date:
    d = dt.date(year, month, 1)
    first_friday = d + dt.timedelta(days=(4 - d.weekday()) % 7)
    return first_friday + dt.timedelta(days=14)


@dataclass(frozen=True)
class Contract:
    root: str
    year: int
    month: int

    @property
    def code(self) -> str:
        return f"{self.root}{MONTH_CODES[self.month]}{self.year % 100:02d}"

    @property
    def expiry(self) -> dt.date:
        return third_friday(self.year, self.month)

    @property
    def roll_date(self) -> dt.date:
        return self.expiry - dt.timedelta(days=8)

    def previous(self) -> Contract:
        m, y = self.month - 3, self.year
        if m <= 0:
            m, y = m + 12, y - 1
        return Contract(self.root, y, m)

    def next(self) -> Contract:
        m, y = self.month + 3, self.year
        if m > 12:
            m, y = m - 12, y + 1
        return Contract(self.root, y, m)


def parse_contract(code: str) -> Contract:
    """Parse e.g. 'MNQZ26' -> Contract('MNQ', 2026, 12)."""
    root, mcode, yy = code[:-3], code[-3], code[-2:]
    if mcode not in CODE_MONTHS:
        raise ValueError(f"bad month code in {code}")
    return Contract(root, 2000 + int(yy), CODE_MONTHS[mcode])


def front_contract(date: dt.date, root: str = "MNQ") -> Contract:
    """Most liquid contract on ``date`` under the expiry-8-days roll convention."""
    y = date.year
    for m in (3, 6, 9, 12):
        c = Contract(root, y, m)
        if date < c.roll_date:
            return c
    return Contract(root, y + 1, 3)


def front_month_report(index: pd.DatetimeIndex, contract: Contract) -> dict:
    """Share of bars traded while ``contract`` was NOT the front contract."""
    dates = (index - pd.Timedelta(minutes=1)).tz_convert("America/New_York").date
    start = contract.previous().roll_date
    end = contract.roll_date
    pre = sum(1 for d in dates if d < start)
    post = sum(1 for d in dates if d >= end)
    return {
        "contract": contract.code, "expiry": str(contract.expiry),
        "front_from": str(start), "front_until_exclusive": str(end),
        "bars_total": len(index), "bars_before_front": pre, "bars_after_roll": post,
        "front_fraction": (len(index) - pre - post) / len(index) if len(index) else 0.0,
    }


def back_adjust(segments: list[tuple[Contract, pd.DataFrame]]) -> pd.DataFrame:
    """Stitch consecutive contracts at their roll dates with additive (Panama) back-adjustment.

    ``segments`` ordered oldest->newest. At each roll, the older series is shifted
    by (new close - old close) at the last common timestamp before the roll.
    Returns a continuous frame with column ``contract``. Raises if no overlap.
    """
    if not segments:
        raise ValueError("no segments")
    pieces = []
    for i, (c, df) in enumerate(segments):
        lo = c.previous().roll_date if i > 0 else None
        hi = c.roll_date if i < len(segments) - 1 else None
        d = (df.index - pd.Timedelta(minutes=1)).tz_convert("America/New_York").date
        mask = pd.Series(True, index=df.index)
        if lo is not None:
            mask &= pd.Series([x >= lo for x in d], index=df.index)
        if hi is not None:
            mask &= pd.Series([x < hi for x in d], index=df.index)
        pieces.append((c, df, df[mask.to_numpy()].copy()))
    adj = 0.0
    out = []
    for i in range(len(pieces) - 1, -1, -1):
        c, full, piece = pieces[i]
        piece[["open", "high", "low", "close"]] += adj
        piece["contract"] = c.code
        out.append(piece)
        if i > 0:
            older_full = pieces[i - 1][1]
            boundary = piece.index[0] if len(piece) else None
            common = older_full.index.intersection(full.index)
            common = common[common < boundary] if boundary is not None else common
            if len(common) == 0:
                raise ValueError(f"no overlapping bars to back-adjust {pieces[i-1][0].code}->{c.code}")
            t = common[-1]
            adj += float(full.loc[t, "close"] - older_full.loc[t, "close"])
    return pd.concat(out[::-1]).sort_index()
