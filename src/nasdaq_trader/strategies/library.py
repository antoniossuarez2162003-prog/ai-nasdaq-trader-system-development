"""Independent research strategies (v2). Parameters are fixed a priori (pre-registered in
docs/PREREGISTRATION.md) - they are NOT tuned on the evaluation data. Each strategy is a
separate hypothesis; none is combined with another until validated on its own."""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..execution.orders import OrderType
from .base import Signal, Strategy
from .context import FeatureContext

TICK = 0.25
NY_TRADE = (9 * 60 + 30, 15 * 60 + 30)


def _win(mod, a, b):
    return (mod >= a) & (mod < b)


class _CtxStrategy(Strategy):
    version = "1.0"

    def generate(self, df: pd.DataFrame, ctx: FeatureContext | None = None) -> list[Signal]:
        ctx = ctx or FeatureContext.build(df)
        out = [s for s in self._run(ctx) if s is not None]
        out.sort(key=lambda s: s.time)
        dedup, seen = [], set()
        for s in out:  # at most one signal per 1M bar
            if s.time not in seen:
                dedup.append(s)
                seen.add(s.time)
        return dedup

    def _run(self, ctx: FeatureContext):  # pragma: no cover - abstract
        raise NotImplementedError


class LiquiditySweepReversal(_CtxStrategy):
    name = "LIQ_SWEEP_REVERSAL"
    description = "5M wick through a known liquidity level (PDH/PDL, Asia/London H/L, EQH/EQL) and close back inside; fade it."
    LEVELS_HIGH = ("pdh", "asia_high", "london_high", "eqh")
    LEVELS_LOW = ("pdl", "asia_low", "london_low", "eql")

    def _run(self, ctx):
        m5, lvp = ctx.m5, ctx.lv5_prev
        h, l, c = m5["high"].to_numpy(), m5["low"].to_numpy(), m5["close"].to_numpy()
        ok_sess = np.isin(ctx.session, ["LONDON", "NY_PRE", "NY_AM", "NY_PM"])
        used = set()
        for k in range(1, len(m5)):
            if not ok_sess[k]:
                continue
            for names, d in ((self.LEVELS_HIGH, -1), (self.LEVELS_LOW, 1)):
                for nm in names:
                    L = lvp[nm].iat[k]
                    if not np.isfinite(L):
                        continue
                    swept = (h[k] > L and c[k] < L) if d == -1 else (l[k] < L and c[k] > L)
                    key = (ctx.tdate[k], nm, L)
                    if swept and key not in used:
                        used.add(key)
                        ext = h[k] + 2 * TICK if d == -1 else l[k] - 2 * TICK
                        yield ctx.emit(self, k, d, ext, f"sweep of {nm} {L}", level=nm, level_price=float(L))
                        break


class LiquiditySweepContinuation(_CtxStrategy):
    name = "LIQ_SWEEP_CONTINUATION"
    description = "5M displacement close through a liquidity level in the direction of the 1H structure trend."

    def _run(self, ctx):
        m5, lvp = ctx.m5, ctx.lv5_prev
        l, h, c = m5["low"].to_numpy(), m5["high"].to_numpy(), m5["close"].to_numpy()
        disp = ctx.s5.per_bar["displacement"].to_numpy()
        ok = np.isin(ctx.session, ["LONDON", "NY_AM", "NY_PM"])
        for k in range(1, len(m5)):
            if not (ok[k] and disp[k]):
                continue
            tr = ctx.h1_trend[k]
            if tr == 1:
                for nm in ("pdh", "asia_high", "london_high"):
                    L = lvp[nm].iat[k]
                    if np.isfinite(L) and c[k - 1] <= L < c[k]:
                        yield ctx.emit(self, k, 1, l[k] - 2 * TICK, f"continuation through {nm}", level=nm)
                        break
            elif tr == -1:
                for nm in ("pdl", "asia_low", "london_low"):
                    L = lvp[nm].iat[k]
                    if np.isfinite(L) and c[k - 1] >= L > c[k]:
                        yield ctx.emit(self, k, -1, h[k] + 2 * TICK, f"continuation through {nm}", level=nm)
                        break


class FvgRetracement(_CtxStrategy):
    name = "FVG_RETRACEMENT"
    description = "Limit entry at the proximal edge of a fresh 5M displacement FVG aligned with the 1H trend."

    def _run(self, ctx):
        fv = ctx.s5.fvgs
        disp = ctx.s5.per_bar["displacement"].to_numpy()
        for r in fv.itertuples(index=False):
            k = int(r.idx)
            if not disp[k - 1] or ctx.h1_trend[k] != r.direction:
                continue
            if not _win(ctx.et_mod[k], 2 * 60, 15 * 60):
                continue
            size = r.top - r.bottom
            if size < 2 * TICK:
                continue
            if r.direction == 1:
                yield ctx.emit(self, k, 1, r.bottom - 2 * TICK, "bullish FVG retracement", entry_type=OrderType.LIMIT,
                               entry_price=float(r.top), expiry_bars=60, fvg_size=float(size))
            else:
                yield ctx.emit(self, k, -1, r.top + 2 * TICK, "bearish FVG retracement", entry_type=OrderType.LIMIT,
                               entry_price=float(r.bottom), expiry_bars=60, fvg_size=float(size))


class MarketStructureShift(_CtxStrategy):
    name = "MSS"
    description = "5M market-structure shift (CHOCH with displacement) shortly after a sweep of the opposite extreme."

    def _run(self, ctx):
        m5 = ctx.m5
        l, h = m5["low"].to_numpy(), m5["high"].to_numpy()
        sw = ctx.s5.swings
        ev = ctx.s5.events
        for e in ev[ev["mss"]].itertuples(index=False):
            k = int(e.idx)
            if k < 7 or not _win(ctx.et_mod[k], 2 * 60, 15 * 60):
                continue
            lo, hi = l[k - 6:k].min(), h[k - 6:k].max()
            # a confirmed opposite-side swing must have been run within the window
            prior = sw[(sw["confirm_idx"] < k - 6) & (sw["kind"] == -e.direction)]
            if prior.empty:
                continue
            lvl = float(prior.iloc[-1]["price"])
            swept = (lo < lvl) if e.direction == 1 else (hi > lvl)
            if not swept:
                continue
            stop = lo - 2 * TICK if e.direction == 1 else hi + 2 * TICK
            yield ctx.emit(self, k, int(e.direction), stop, "MSS after sweep", swept_level=lvl)


class OpeningRangeBreakout(_CtxStrategy):
    name = "ORB"
    description = "First 5M close beyond the 09:30-09:45 ET opening range before 11:30 ET; stop at OR midpoint."

    def _run(self, ctx):
        m5, lv = ctx.m5, ctx.lv5
        c = m5["close"].to_numpy()
        done = set()
        for k in range(1, len(m5)):
            if not _win(ctx.et_mod[k], 9 * 60 + 45, 11 * 60 + 30) or ctx.tdate[k] in done:
                continue
            orh, orl = lv["or_high"].iat[k], lv["or_low"].iat[k]
            if not (np.isfinite(orh) and np.isfinite(orl)):
                continue
            mid = (orh + orl) / 2
            if c[k] > orh:
                done.add(ctx.tdate[k])
                yield ctx.emit(self, k, 1, mid, "ORB long", or_width=float(orh - orl))
            elif c[k] < orl:
                done.add(ctx.tdate[k])
                yield ctx.emit(self, k, -1, mid, "ORB short", or_width=float(orh - orl))


class TrendContinuation(_CtxStrategy):
    name = "TREND_CONTINUATION"
    description = "1H EMA50/200 trend; 5M pullback to EMA20 then close beyond the prior 5M bar's extreme."

    def _run(self, ctx):
        m5, he = ctx.m5, ctx.h1_ema
        o, h, l, c, e20 = (m5[x].to_numpy() for x in ("open", "high", "low", "close", "ema20"))
        up = (he["close"] > he["ema50"]) & (he["ema50"] > he["ema200"])
        dn = (he["close"] < he["ema50"]) & (he["ema50"] < he["ema200"])
        for k in range(6, len(m5)):
            if not _win(ctx.et_mod[k], *NY_TRADE) or not np.isfinite(e20[k]):
                continue
            if up.iat[k] and (l[k - 3:k] <= e20[k - 3:k]).any() and c[k] > h[k - 1] and c[k] > e20[k]:
                yield ctx.emit(self, k, 1, l[k - 6:k + 1].min() - 2 * TICK, "trend pullback long")
            elif dn.iat[k] and (h[k - 3:k] >= e20[k - 3:k]).any() and c[k] < l[k - 1] and c[k] < e20[k]:
                yield ctx.emit(self, k, -1, h[k - 6:k + 1].max() + 2 * TICK, "trend pullback short")


class VwapMeanReversion(_CtxStrategy):
    name = "VWAP_MEAN_REVERSION"
    uses_volume = True
    description = "Range/choppy regime: 5M close back inside VWAP +/-2 sd after closing outside; target VWAP."

    def _run(self, ctx):
        m5 = ctx.m5
        h, l, c, vw, sd = (m5[x].to_numpy() for x in ("high", "low", "close", "vwap", "vwap_std"))
        reg = ctx.reg["regime"].to_numpy()
        for k in range(1, len(m5)):
            if not _win(ctx.et_mod[k], 10 * 60, 15 * 60 + 30) or reg[k] not in ("RANGE", "CHOPPY"):
                continue
            if not (np.isfinite(vw[k]) and np.isfinite(sd[k]) and sd[k] > 0):
                continue
            lo_b, hi_b = vw[k] - 2 * sd[k], vw[k] + 2 * sd[k]
            if c[k - 1] < vw[k - 1] - 2 * sd[k - 1] and c[k] > lo_b:
                yield ctx.emit(self, k, 1, min(l[k - 1], l[k]) - 2 * TICK, "VWAP -2sd reversion", target=float(vw[k]))
            elif c[k - 1] > vw[k - 1] + 2 * sd[k - 1] and c[k] < hi_b:
                yield ctx.emit(self, k, -1, max(h[k - 1], h[k]) + 2 * TICK, "VWAP +2sd reversion", target=float(vw[k]))


class SessionBreakout(_CtxStrategy):
    name = "SESSION_BREAKOUT"
    description = "London (02:00-05:00 ET) first 5M close beyond the completed Asia range; stop at Asia midpoint."

    def _run(self, ctx):
        m5, lv = ctx.m5, ctx.lv5
        c = m5["close"].to_numpy()
        done = set()
        for k in range(1, len(m5)):
            if not _win(ctx.et_mod[k], 2 * 60, 5 * 60) or ctx.tdate[k] in done:
                continue
            ah, al = lv["asia_high"].iat[k], lv["asia_low"].iat[k]
            if not (np.isfinite(ah) and np.isfinite(al)):
                continue
            mid = (ah + al) / 2
            if c[k] > ah:
                done.add(ctx.tdate[k])
                yield ctx.emit(self, k, 1, mid, "Asia range breakout long", max_stop_points=60.0)
            elif c[k] < al:
                done.add(ctx.tdate[k])
                yield ctx.emit(self, k, -1, mid, "Asia range breakout short", max_stop_points=60.0)


class SmtDivergence(_CtxStrategy):
    name = "SMT_DIVERGENCE"
    description = "Correlated-index divergence: MNQ makes a new 12-bar 5M extreme that the other index fails to confirm."

    def __init__(self, other: pd.DataFrame | None = None, lookback: int = 12):
        self.other, self.lookback = other, lookback
        self.blocked_reason = "" if other is not None else "NO_CORRELATED_INSTRUMENT_DATA (needs ES/YM 1M bars)"

    def _run(self, ctx):
        if self.other is None:
            return
        from ..data.timeframes import resample
        o5 = resample(self.other, "5min").reindex(ctx.m5.index)
        a_l, a_h = ctx.m5["low"].to_numpy(), ctx.m5["high"].to_numpy()
        b_l, b_h = o5["low"].to_numpy(), o5["high"].to_numpy()
        n = self.lookback
        for k in range(n + 1, len(ctx.m5)):
            if not _win(ctx.et_mod[k], 2 * 60, 15 * 60) or np.isnan(b_l[k - n:k + 1]).any():
                continue
            if a_l[k] < a_l[k - n:k].min() and b_l[k] > b_l[k - n:k].min():
                yield ctx.emit(self, k, 1, a_l[k] - 2 * TICK, "bullish SMT")
            elif a_h[k] > a_h[k - n:k].max() and b_h[k] < b_h[k - n:k].max():
                yield ctx.emit(self, k, -1, a_h[k] + 2 * TICK, "bearish SMT")


class FailedBreakout(_CtxStrategy):
    name = "FAILED_BREAKOUT"
    description = "5M close beyond PDH/PDL that closes back inside within 3 bars; fade toward the range."

    def _run(self, ctx):
        m5, lvp = ctx.m5, ctx.lv5_prev
        h, l, c = m5["high"].to_numpy(), m5["low"].to_numpy(), m5["close"].to_numpy()
        pending: dict[int, tuple[int, float]] = {}
        used = set()
        for k in range(1, len(m5)):
            pdh, pdl = lvp["pdh"].iat[k], lvp["pdl"].iat[k]
            if np.isfinite(pdh) and c[k] > pdh and c[k - 1] <= pdh:
                pending[1] = (k, pdh)
            if np.isfinite(pdl) and c[k] < pdl and c[k - 1] >= pdl:
                pending[-1] = (k, pdl)
            for side, (kb, L) in list(pending.items()):
                if k - kb > 3:
                    del pending[side]
                    continue
                if k > kb and ((side == 1 and c[k] < L) or (side == -1 and c[k] > L)):
                    del pending[side]
                    key = (ctx.tdate[k], side)
                    if key in used or not _win(ctx.et_mod[k], 2 * 60, 15 * 60 + 30):
                        continue
                    used.add(key)
                    if side == 1:
                        yield ctx.emit(self, k, -1, h[kb:k + 1].max() + 2 * TICK, "failed PDH breakout")
                    else:
                        yield ctx.emit(self, k, 1, l[kb:k + 1].min() - 2 * TICK, "failed PDL breakout")


class Momentum(_CtxStrategy):
    name = "MOMENTUM"
    description = "Strong 1H momentum (12h ROC > 1.5 ATR) plus a 5M 20-bar breakout; stop 2x 5M ATR."

    def _run(self, ctx):
        m5 = ctx.m5
        h, l, c, a = (m5[x].to_numpy() for x in ("high", "low", "close", "atr"))
        roc = ctx.h1_ema["roc12_atr"].to_numpy()
        for k in range(21, len(m5)):
            if not _win(ctx.et_mod[k], *NY_TRADE) or not (np.isfinite(roc[k]) and np.isfinite(a[k])):
                continue
            if roc[k] > 1.5 and c[k] > h[k - 20:k].max():
                yield ctx.emit(self, k, 1, c[k] - 2 * a[k], "momentum breakout long")
            elif roc[k] < -1.5 and c[k] < l[k - 20:k].min():
                yield ctx.emit(self, k, -1, c[k] + 2 * a[k], "momentum breakout short")


class VolatilityExpansion(_CtxStrategy):
    name = "VOLATILITY_EXPANSION"
    description = "Bollinger squeeze (bandwidth in bottom decile of last 500 5M bars) then close outside the band."

    def _run(self, ctx):
        m5 = ctx.m5
        c, up, dn, mid, bw = (m5[x].to_numpy() for x in ("close", "bb_up", "bb_dn", "bb_mid", "bb_width_pct"))
        for k in range(1, len(m5)):
            if not np.isfinite(bw[k - 1]) or bw[k - 1] > 0.10 or not _win(ctx.et_mod[k], 2 * 60, 15 * 60 + 30):
                continue
            if c[k] > up[k]:
                yield ctx.emit(self, k, 1, mid[k], "squeeze expansion long")
            elif c[k] < dn[k]:
                yield ctx.emit(self, k, -1, mid[k], "squeeze expansion short")
