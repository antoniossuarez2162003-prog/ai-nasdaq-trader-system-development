"""Decision-time setup intelligence for MNQ (advisory only).

``explain(history)`` describes the market at the close of the LAST bar of ``history`` using nothing after it, and
explains whether a setup context is valid, weak, or a no-trade. ``explain_at(df, t)`` slices ``df`` to bars with
close <= t first, so it can be used on a full frame without look-ahead (tests check both agree).

It reuses the existing engines: structure (swings, displacement, FVG lifecycle, order blocks), the regime classifier
and sessions. Thresholds are the engines' fixed constants plus the documented ones below. Nothing is fitted.

It never authorises a trade: ``authorizes_trade`` is always False. The deterministic risk engine (``risk/engine.py``)
decides whether an order may be placed. This module only explains context.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

from ..data.sessions import et_minute_of_day, session_labels, trading_date
from ..data.timeframes import resample
from ..engines import regime as regime_mod
from ..engines import structure as st
from ..features.indicators import atr, ema

RTH_OPEN, RTH_CLOSE = 570, 960          # ET minutes (bar open): 09:30, 16:00
OPEN_BLACKOUT, CLOSE_BLACKOUT = 5, 5    # first/last minutes of RTH: no new setups
LUNCH = (12 * 60, 13 * 60 + 30)        # caution window (lower liquidity); not a block
SWEEP_LOOKBACK = 30                     # minutes
HISTORY_DAYS = 25                       # trading days of 1-minute history used (regime needs ~20)
MAX_GAP_MIN = 3                         # a missing stretch longer than this inside RTH in the last 30 min blocks


@dataclass
class SetupReport:
    time_utc: str
    session: str
    et_minute: int
    weekday: str
    regime: str
    vol_regime: str
    trend: dict
    confluence: dict
    liquidity: dict
    displacement: dict
    fvg: dict
    order_block: dict
    no_trade: list[str] = field(default_factory=list)
    cautions: list[str] = field(default_factory=list)
    direction: int | None = None
    supports: list[str] = field(default_factory=list)
    against: list[str] = field(default_factory=list)
    verdict: str = "UNKNOWN"
    explanation: str = ""
    authorizes_trade: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def _sign(x) -> int:
    return 0 if x is None or not np.isfinite(x) or x == 0 else (1 if x > 0 else -1)


def _ema_trend(frame: pd.DataFrame, n: int = 20) -> int:
    if len(frame) < n + 3:
        return 0
    e = ema(frame["close"], n)
    return _sign(frame["close"].iloc[-1] - e.iloc[-1]) if _sign(e.iloc[-1] - e.iloc[-3]) == \
        _sign(frame["close"].iloc[-1] - e.iloc[-1]) else 0


def _levels(h: pd.DataFrame) -> dict:
    """Prior RTH high/low and the current overnight high/low, from bars in ``h`` only."""
    mod, td = et_minute_of_day(h.index), trading_date(h.index)
    today = td[-1]
    rth = (mod >= RTH_OPEN) & (mod < RTH_CLOSE)
    prev_days = sorted({d for d in td[rth] if d < today})
    out = {}
    if prev_days:
        m = (td == prev_days[-1]) & rth
        out["PDH"], out["PDL"] = float(h["high"][m].max()), float(h["low"][m].min())
    on = (td == today) & ~rth & ((mod >= 18 * 60) | (mod < RTH_OPEN))
    if on.any():
        out["ONH"], out["ONL"] = float(h["high"][on].max()), float(h["low"][on].min())
    return out


def explain(history: pd.DataFrame, direction: int | None = None) -> SetupReport:
    if history.empty:
        raise ValueError("empty history")
    if not history.index.is_monotonic_increasing:
        raise ValueError("history must be time-ordered")
    t = history.index[-1]
    td = trading_date(history.index)
    days = pd.unique(td)
    h = history[td >= days[max(0, len(days) - HISTORY_DAYS)]]
    mod = int(et_minute_of_day(h.index)[-1])
    sess = str(session_labels(h.index)[-1])
    price = float(h["close"].iloc[-1])

    m5 = resample(h, "5min", complete_only=True)
    m15 = resample(h, "15min", complete_only=True)
    h1 = resample(h, "1h", complete_only=True)
    reg = regime_mod.classify(m5) if len(m5) else pd.DataFrame()
    regime = str(reg["regime"].iloc[-1]) if len(reg) else "UNKNOWN"
    vol_regime = str(reg["vol_regime"].iloc[-1]) if len(reg) else "UNKNOWN"

    s5 = st.analyze(m5, bar_minutes=5) if len(m5) >= 10 else None
    trend5 = int(s5.per_bar["trend"].iloc[-1]) if s5 is not None else 0
    trend15, trend1h = _ema_trend(m15), _ema_trend(h1)
    trend = {"structure_5m": trend5, "ema20_15m": trend15, "ema20_1h": trend1h}
    signs = [v for v in trend.values() if v]
    agree = len(signs) == 3 and len(set(signs)) == 1
    confluence = {"aligned": agree, "direction": signs[0] if agree else 0,
                  "votes": {"up": signs.count(1), "down": signs.count(-1), "neutral": 3 - len(signs)}}

    lv = _levels(h)
    recent = h[h.index > t - pd.Timedelta(minutes=SWEEP_LOOKBACK)]
    swept = []
    for name, lvl in lv.items():
        high_side = name.endswith("H")
        took = (recent["high"] >= lvl + 0.25).any() if high_side else (recent["low"] <= lvl - 0.25).any()
        back = price < lvl if high_side else price > lvl
        if took and back:
            swept.append({"level": name, "price": lvl, "implied_direction": -1 if high_side else 1})
    liquidity = {"levels": lv, "swept_and_reclaimed": swept}

    disp = {"last_3_5m_bars": [], "direction": 0}
    fvg_info = {"active": 0, "inside": None, "nearest": None}
    ob_info = {"active": 0, "inside": None}
    if s5 is not None and len(m5) >= 3:
        flags = s5.per_bar["displacement"].to_numpy()[-3:]
        dirs = np.sign((m5["close"] - m5["open"]).to_numpy()[-3:])
        disp["last_3_5m_bars"] = [int(d) if f else 0 for f, d in zip(flags, dirs)]
        nz = [d for d in disp["last_3_5m_bars"] if d]
        disp["direction"] = nz[-1] if nz else 0
        n5 = len(m5)
        fv = s5.fvgs
        if len(fv):
            act = fv[(fv["idx"] >= n5 - 48) & (fv["inverted_idx"] < 0)]
            fvg_info["active"] = int(len(act))
            inside = act[(act["bottom"] <= price) & (price <= act["top"])]
            if len(inside):
                r = inside.iloc[-1]
                fvg_info["inside"] = {"direction": int(r.direction), "bottom": float(r.bottom), "top": float(r.top)}
            if len(act):
                dist = np.minimum((act["bottom"] - price).abs(), (act["top"] - price).abs())
                r = act.loc[dist.idxmin()]
                fvg_info["nearest"] = {"direction": int(r.direction), "bottom": float(r.bottom), "top": float(r.top),
                                       "distance_pts": float(dist.min())}
        ob = s5.order_blocks
        if len(ob):
            act = ob[(ob["invalidated_idx"] < 0) & (ob["known_idx"] >= n5 - 48)]
            ob_info["active"] = int(len(act))
            inside = act[(act["bottom"] <= price) & (price <= act["top"])]
            if len(inside):
                r = inside.iloc[-1]
                ob_info["inside"] = {"direction": int(r.direction), "bottom": float(r.bottom), "top": float(r.top)}

    no_trade, cautions = [], []
    if not (RTH_OPEN <= mod < RTH_CLOSE):
        no_trade.append("outside regular trading hours (09:30-16:00 ET)")
    elif mod < RTH_OPEN + OPEN_BLACKOUT:
        no_trade.append("first 5 minutes of the cash session (opening auction volatility)")
    elif mod >= RTH_CLOSE - CLOSE_BLACKOUT:
        no_trade.append("last 5 minutes of the cash session")
    if regime == "ABNORMAL":
        no_trade.append("abnormal bar range (> 6x median): likely news shock")
    if vol_regime == "UNKNOWN" or regime == "UNKNOWN":
        no_trade.append("not enough history to classify regime and volatility")
    last30 = h[h.index > t - pd.Timedelta(minutes=30)]
    if len(last30) > 1:
        gaps = np.diff(last30.index.as_unit("ns").asi8) / 60e9
        rth30 = (et_minute_of_day(last30.index) >= RTH_OPEN)[1:]
        if (gaps[rth30] > MAX_GAP_MIN).any():
            no_trade.append(f"data gap > {MAX_GAP_MIN} min inside RTH in the last 30 minutes")
    if regime == "CHOPPY" and not agree:
        no_trade.append("choppy regime without multi-timeframe confluence")
    if LUNCH[0] <= mod < LUNCH[1]:
        cautions.append("lunch window: lower liquidity, weaker follow-through")
    if vol_regime == "HIGH":
        cautions.append("high volatility: wider stops needed; size must shrink")
    if vol_regime == "LOW":
        cautions.append("low volatility: moves may not cover costs")

    rep = SetupReport(time_utc=str(t), session=sess, et_minute=mod, weekday=t.tz_convert("America/New_York").day_name(),
                      regime=regime, vol_regime=vol_regime, trend=trend, confluence=confluence, liquidity=liquidity,
                      displacement=disp, fvg=fvg_info, order_block=ob_info, no_trade=no_trade, cautions=cautions,
                      direction=direction)
    if direction in (1, -1):
        d = direction
        word = "long" if d > 0 else "short"
        if agree and confluence["direction"] == d:
            rep.supports.append("5M structure, 15M and 1H trend all agree with the trade")
        elif agree:
            rep.against.append("all three timeframes point the other way")
        else:
            rep.against.append(f"timeframes not aligned (up {signs.count(1)}, down {signs.count(-1)})")
        for s in swept:
            (rep.supports if s["implied_direction"] == d else rep.against).append(
                f"{s['level']} swept and reclaimed in the last {SWEEP_LOOKBACK} min (implies "
                f"{'long' if s['implied_direction'] > 0 else 'short'})")
        if disp["direction"]:
            (rep.supports if disp["direction"] == d else rep.against).append(
                f"recent 5M displacement {'up' if disp['direction'] > 0 else 'down'}")
        if fvg_info["inside"]:
            (rep.supports if fvg_info["inside"]["direction"] == d else rep.against).append(
                "price is inside an unfilled 5M fair value gap of the "
                f"{'same' if fvg_info['inside']['direction'] == d else 'opposite'} direction")
        if ob_info["inside"]:
            (rep.supports if ob_info["inside"]["direction"] == d else rep.against).append(
                "price is inside an active 5M order block of the "
                f"{'same' if ob_info['inside']['direction'] == d else 'opposite'} direction")
        if no_trade:
            rep.verdict = "NO_TRADE"
        elif len(rep.supports) >= 2 and not rep.against:
            rep.verdict = "VALID_CONTEXT"
        else:
            rep.verdict = "WEAK_CONTEXT"
        rep.explanation = (f"{word.upper()} at {t:%Y-%m-%d %H:%M} UTC: {rep.verdict}. "
                           + ("No-trade: " + "; ".join(no_trade) + ". " if no_trade else "")
                           + ("For: " + "; ".join(rep.supports) + ". " if rep.supports else "")
                           + ("Against: " + "; ".join(rep.against) + ". " if rep.against else "")
                           + ("Cautions: " + "; ".join(cautions) + ". " if cautions else "")
                           + "Advisory only; the risk engine decides.")
    else:
        rep.verdict = "NO_TRADE" if no_trade else "CONTEXT_ONLY"
        rep.explanation = ("No-trade: " + "; ".join(no_trade) + ". " if no_trade else "Context only. ") + \
            "Advisory only; the risk engine decides."
    return rep


def explain_at(df: pd.DataFrame, t, direction: int | None = None) -> SetupReport:
    t = pd.Timestamp(t)
    return explain(df[df.index <= t], direction)
