"""ICT/SMC multi-timeframe baseline - the owner's ORIGINAL specification.

  * 4H and 1H bias must agree (direction of the latest BOS/CHOCH on each).
  * 5M structure (latest event) AND the latest 5M liquidity sweep must confirm the bias;
    the sweep must be <= 60 minutes old and not already used by a previous signal.
  * 1M: a NEW structure event on the current 1M bar, in the bias direction, triggers entry.
  * Stop: latest confirmed 5M swing low (long) / high (short) beyond the entry.
  * Target: 3R. Entry: next 1M bar open.
  * Optional NY AM priority: only 09:30-12:00 ET decisions (variant ICT_MTF_NYAM).

Ported from the original backtester.py + decision_engine.py + market_structure.py with the
same event semantics. Differences from the original BACKTEST (not the rules):
  * position management is done by the v2 engine (the original allowed overlapping trades
    and crashed when no trade occurred - AUDIT findings ICT-01/ICT-02);
  * ``tf_mode='session'`` uses session-anchored 4H candles (original fixed-UTC 4H mixes
    sessions in summer - DATA-02); ``tf_mode='legacy'`` reproduces the original candles;
  * ``mode='causal'`` selects the stop swing using the signal bar's close instead of the
    next bar's open (look-ahead in the original - STRAT-02); ``faithful`` reproduces it.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..data.sessions import SESSION_WINDOWS, in_window
from ..data.timeframes import resample
from ..engines.structure import structure_events, swings
from .base import Signal, Strategy

TICK = 0.25


def latest_event_dir_by_bar(ev: pd.DataFrame, n_bars: int) -> np.ndarray:
    """dir of the 'latest' event with idx <= k (ties -> first in event order, like max() in the original)."""
    out = np.zeros(n_bars, dtype=np.int64)
    if len(ev) == 0:
        return out
    idx = ev["idx"].to_numpy()
    dirs = ev["direction"].to_numpy()
    k = np.arange(n_bars)
    j = np.searchsorted(idx, k, side="right") - 1
    has = j >= 0
    first_pos = np.searchsorted(idx, idx[np.clip(j, 0, None)], side="left")
    out[has] = dirs[first_pos[has]]
    return out


def legacy_sweeps(frame: pd.DataFrame, sw: pd.DataFrame, strength: int) -> pd.DataFrame:
    """First sweep of each confirmed swing (original detect_liquidity_sweeps), stably sorted by bar."""
    h, l, c = (frame[k].to_numpy(float) for k in ("high", "low", "close"))
    n = len(frame)
    rows = []
    for order, r in enumerate(sw.itertuples(index=False)):
        start = int(r.pivot_idx) + strength + 1
        if start >= n:
            continue
        if r.kind == 1:
            hit = (h[start:] > r.price) & (c[start:] < r.price)
        else:
            hit = (l[start:] < r.price) & (c[start:] > r.price)
        if hit.any():
            rows.append((start + int(np.argmax(hit)), -int(r.kind), float(r.price), order))
    out = pd.DataFrame(rows, columns=["candle", "direction", "level", "order"])
    return out.sort_values("candle", kind="stable").reset_index(drop=True)


class IctMtf(Strategy):
    uses_volume = False

    def __init__(self, tf_mode: str = "session", mode: str = "causal", reward_risk: float = 3.0,
                 strength: int = 2, max_sweep_age_min: int = 60, session: str | None = None,
                 entry_slippage_ticks: int = 1, stop_buffer_ticks: int = 0):
        self.tf_mode, self.mode, self.reward_risk, self.strength = tf_mode, mode, reward_risk, strength
        self.max_sweep_age_min, self.session = max_sweep_age_min, session
        self.entry_slippage_ticks, self.stop_buffer_ticks = entry_slippage_ticks, stop_buffer_ticks
        suffix = "" if session is None else f"_{session.replace('_', '')}"
        self.name = f"ICT_MTF{suffix}" + ("_FAITHFUL" if mode == "faithful" else "") + ("_LEGACYTF" if tf_mode == "legacy" else "")
        self.version = "original-spec-1"

    def generate(self, df: pd.DataFrame) -> list[Signal]:
        k = self.strength
        frames = {"1M": df}
        for name, tf in (("5M", "5min"), ("1H", "1h"), ("4H", "4h")):
            frames[name] = resample(df, tf, mode=self.tf_mode, complete_only=True)
            if len(frames[name]) < 2 * k + 3:
                return []
        sw, last_dir = {}, {}
        for name, fr in frames.items():
            sw[name] = swings(fr, k)
            ev = structure_events(fr, sw[name])
            last_dir[name] = latest_event_dir_by_bar(ev, len(fr))
            if name == "1M":
                ev1 = ev
        m5, m1 = frames["5M"], frames["1M"]
        sweeps = legacy_sweeps(m5, sw["5M"], k)
        sc = sweeps["candle"].to_numpy()
        s5 = sw["5M"]
        t1 = m1.index
        cur = {name: frames[name].index.searchsorted(t1, side="right") - 1 for name in ("5M", "1H", "4H")}
        o, c = m1["open"].to_numpy(float), m1["close"].to_numpy(float)
        allowed = np.ones(len(m1), bool)
        if self.session:
            a, b = SESSION_WINDOWS[self.session]
            allowed = in_window(t1, a, b)
        consumed: set[int] = set()
        out: list[Signal] = []
        slip = self.entry_slippage_ticks * TICK
        new_event_bars = np.unique(ev1["idx"].to_numpy())
        last_i = len(m1) - 1 if self.mode == "faithful" else len(m1)
        for i in new_event_bars:
            if i >= last_i:
                continue
            c5 = cur["5M"][i]
            if c5 < 0:
                continue
            j = np.searchsorted(sc, c5, side="right") - 1
            if j < 0:
                continue
            latest_candle = sc[j]
            pos = int(np.searchsorted(sc, latest_candle, side="left"))  # first among ties
            if latest_candle in consumed:
                continue
            if (t1[i] - m5.index[latest_candle]) > pd.Timedelta(minutes=self.max_sweep_age_min):
                continue
            b4 = last_dir["4H"][cur["4H"][i]] if cur["4H"][i] >= 0 else 0
            b1 = last_dir["1H"][cur["1H"][i]] if cur["1H"][i] >= 0 else 0
            if b4 == 0 or b1 == 0 or b4 != b1:
                continue
            bias = b4
            if last_dir["5M"][c5] != bias or sweeps["direction"].iat[pos] != bias or last_dir["1M"][i] != bias:
                continue
            if not allowed[i]:
                continue
            ref = (o[i + 1] + bias * slip) if self.mode == "faithful" else float(c[i])
            elig = s5[(s5["pivot_idx"] + k < c5) & (s5["kind"] == -bias)]
            elig = elig[(elig["price"] < ref) if bias == 1 else (elig["price"] > ref)]
            if elig.empty:
                continue
            stop = float(elig.iloc[elig["pivot_idx"].to_numpy().argmax()]["price"]) - bias * self.stop_buffer_ticks * TICK
            if abs(ref - stop) < TICK:
                continue
            consumed.add(int(latest_candle))
            out.append(Signal(self.name, self.version, t1[i], int(bias), stop, reward_risk=self.reward_risk,
                              reference_price=float(c[i]),
                              features=(("sweep_level", float(sweeps["level"].iat[pos])),
                                        ("sweep_age_min", (t1[i] - m5.index[latest_candle]).total_seconds() / 60),
                                        ("ref_entry", float(ref))),
                              reason="4H+1H bias agree; 5M structure+sweep confirm; new 1M event"))
        return out
