import numpy as np
import pytest

from nasdaq_trader.contracts import MNQ
from nasdaq_trader.data.synthetic import make_bars
from nasdaq_trader.strategies.context import FeatureContext
from nasdaq_trader.strategies.library import SmtDivergence
from nasdaq_trader.strategies.registry import research_strategies

CTX_STRATS = [s for s in research_strategies() if hasattr(s, "_run")]


@pytest.fixture(scope="module")
def data():
    return make_bars("2026-09-20 21:00", "2026-10-17 00:00", seed=31, vol_points=3.5)


@pytest.fixture(scope="module")
def ctx(data):
    return FeatureContext.build(data)


@pytest.mark.parametrize("strat", CTX_STRATS, ids=lambda s: s.name)
def test_signals_are_well_formed(strat, data, ctx):
    sigs = strat.generate(data, ctx=ctx)
    times = [s.time for s in sigs]
    assert times == sorted(times) and len(set(times)) == len(times)
    for s in sigs:
        assert s.time in data.index
        assert MNQ.on_grid(s.stop)
        basis = s.entry_price if s.entry_price is not None else s.reference_price
        assert (basis - s.stop) * s.direction > 0
        assert s.reward_risk is not None or s.target is not None


@pytest.mark.parametrize("strat", [s for s in CTX_STRATS if s.name != "SMT_DIVERGENCE"], ids=lambda s: s.name)
def test_prefix_invariance(strat, data, ctx):
    full = strat.generate(data, ctx=ctx)
    keys_full = [(s.time, s.direction, s.stop, s.entry_price, s.target) for s in full]
    # cut exactly at signal bars (where look-ahead would show) and at arbitrary points
    cuts = sorted({data.index.get_loc(s.time) + 1 for s in full[:: max(1, len(full) // 4)]} | {9000, 15000})
    for cut in cuts[:5]:
        part = strat.generate(data.iloc[:cut])
        tcut = data.index[cut - 1]
        expect = [k for k in keys_full if k[0] <= tcut]
        got = [(s.time, s.direction, s.stop, s.entry_price, s.target) for s in part]
        assert got == expect, f"{strat.name}: mismatch at cut {cut}"


def test_some_strategies_fire(data, ctx):
    counts = {s.name: len(s.generate(data, ctx=ctx)) for s in CTX_STRATS}
    assert sum(v > 0 for v in counts.values()) >= 8, counts


def test_smt_blocked_without_other_and_works_with_other(data, ctx):
    s = SmtDivergence(None)
    assert s.generate(data, ctx=ctx) == [] and "NO_CORRELATED" in s.blocked_reason
    other = data.copy()
    rng = np.random.default_rng(0)
    other[["open", "high", "low", "close"]] += np.cumsum(rng.normal(0, 2, len(other)))[:, None].round() * 0.25
    other["high"] = other[["open", "high", "close"]].max(axis=1)
    other["low"] = other[["open", "low", "close"]].min(axis=1)
    assert len(SmtDivergence(other).generate(data, ctx=ctx)) > 0


def test_emit_diagnostics_account_for_every_signal(data):
    fresh = FeatureContext.build(data)           # own context: counters start at zero
    for strat in CTX_STRATS:
        sigs = strat.generate(data, ctx=fresh)
        emitted = fresh.emit_stats[(strat.name, "EMITTED")]
        assert emitted >= len(sigs)               # dedup to one signal per bar can only reduce
        for why in ("STOP_TOO_TIGHT", "STOP_TOO_WIDE"):
            assert len(fresh.rejected_risk_points[(strat.name, why)]) == fresh.emit_stats[(strat.name, why)]
