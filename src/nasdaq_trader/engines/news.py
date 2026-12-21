"""Economic-news engine (no paid data; no fabricated calendar).

Modes:
* CALENDAR: events loaded from a user-supplied CSV (``time_utc,event,impact,country``).
  Blackout = [t - before, t + after] around HIGH-impact events.
* GENERIC_WINDOWS: if no calendar is supplied, an explicitly-labelled heuristic
  that blocks new entries around the common US release times (08:30, 10:00,
  14:00 ET on weekdays). It is NOT an event calendar and is reported as such.
* NONE: no protection; the risk engine records ``news_status=UNKNOWN``.

External text (event titles) is treated as untrusted data: it is sanitised and
never interpreted as instructions (see security tests).
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from ..data.sessions import ET

GENERIC_TIMES_ET = ((8, 30), (10, 0), (14, 0))
_CTRL = re.compile(r"[\x00-\x1f\x7f]")


def sanitize_text(s: str, limit: int = 120) -> str:
    return _CTRL.sub(" ", str(s))[:limit].strip()


@dataclass(frozen=True)
class NewsEvent:
    time_utc: pd.Timestamp
    title: str
    impact: str
    country: str


class NewsEngine:
    def __init__(self, events: list[NewsEvent] | None = None, mode: str | None = None,
                 before_min: int = 5, after_min: int = 10):
        self.events = sorted(events or [], key=lambda e: e.time_utc)
        self.mode = mode or ("CALENDAR" if self.events else "NONE")
        if self.mode not in ("CALENDAR", "GENERIC_WINDOWS", "NONE"):
            raise ValueError("bad news mode")
        self.before = pd.Timedelta(minutes=before_min)
        self.after = pd.Timedelta(minutes=after_min)

    @classmethod
    def from_csv(cls, path: str | Path, **kw) -> NewsEngine:
        events = []
        with open(path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                t = pd.Timestamp(row["time_utc"])
                t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
                impact = sanitize_text(row.get("impact", "")).upper()
                if impact not in ("HIGH", "MEDIUM", "LOW"):
                    raise ValueError(f"bad impact {impact!r}")
                events.append(NewsEvent(t, sanitize_text(row.get("event", "")), impact,
                                        sanitize_text(row.get("country", ""), 8)))
        return cls(events, mode="CALENDAR", **kw)

    def status(self) -> str:
        return {"CALENDAR": "CALENDAR", "GENERIC_WINDOWS": "HEURISTIC_WINDOWS", "NONE": "UNKNOWN"}[self.mode]

    def blackout(self, t: pd.Timestamp) -> tuple[bool, str]:
        if self.mode == "CALENDAR":
            for e in self.events:
                if e.impact == "HIGH" and e.time_utc - self.before <= t <= e.time_utc + self.after:
                    return True, f"HIGH impact event: {e.title}"
            return False, ""
        if self.mode == "GENERIC_WINDOWS":
            et = t.tz_convert(ET)
            if et.weekday() < 5:
                for hh, mm in GENERIC_TIMES_ET:
                    ev = et.replace(hour=hh, minute=mm, second=0, microsecond=0)
                    if ev - self.before <= et <= ev + self.after:
                        return True, f"generic US release window {hh:02d}:{mm:02d} ET (heuristic)"
            return False, ""
        return False, ""

    def blackout_mask(self, index: pd.DatetimeIndex):
        import numpy as np
        return np.array([self.blackout(t)[0] for t in index])

    def upcoming(self, t: pd.Timestamp, hours: int = 24) -> list[dict]:
        return [{"time_utc": str(e.time_utc), "event": e.title, "impact": e.impact, "country": e.country}
                for e in self.events if t <= e.time_utc <= t + pd.Timedelta(hours=hours)]
