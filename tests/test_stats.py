import numpy as np
import pandas as pd
import pytest

from nasdaq_trader.stats import inference as inf
from nasdaq_trader.stats.metrics import compute_metrics, max_drawdown
from nasdaq_trader.stats.montecarlo import cost_stress, simulate


def _trades(pnls, start="2026-10-05 14:00"):
    t = pd.date_range(start, periods=len(pnls), freq="1D", tz="UTC")
    return pd.DataFrame({"net_pnl": pnls, "gross_pnl": pnls, "commission": 0.0, "r_multiple": np.array(pnls) / 100,
                         "entry_time": t, "exit_time": t + pd.Timedelta("30min"), "direction": 1, "mae_points": 1.0,
                         "mfe_points": 2.0, "exit_reason": "TARGET"})


def test_max_drawdown_known():
    dd, i, j = max_drawdown(np.cumsum([100, -50, -70, 30, 200, -10]))
    assert dd == 120 and (i, j) == (0, 2)
    assert max_drawdown(np.cumsum([-10, -20]))[0] == 30


def test_metrics_hand_computed():
    m = compute_metrics(_trades([200, -100, -100, 300]))
    assert m["net_pnl"] == 300 and m["win_rate"] == 0.5
    assert m["profit_factor"] == pytest.approx(2.5)
    assert m["max_drawdown_usd"] == 200 and m["max_consecutive_losses"] == 2
    assert m["expectancy_usd"] == 75


def test_holm_bh_known_values():
    p = [0.01, 0.04, 0.03, 0.005]
    assert inf.holm(p) == pytest.approx([0.03, 0.06, 0.06, 0.02])
    assert inf.benjamini_hochberg(p) == pytest.approx([0.02, 0.04, 0.04, 0.02])


def test_bootstrap_ci_covers_and_p_values():
    rng = np.random.default_rng(1)
    x = rng.normal(1.0, 1.0, 400)
    pt, lo, hi = inf.bootstrap_ci(x, n=4000)
    assert lo < 1.0 < hi and lo < pt < hi
    assert inf.bootstrap_p_value(x, n=4000) < 0.01
    assert inf.bootstrap_p_value(rng.normal(0, 1, 400) - 0.05, n=4000) > 0.05
    assert inf.t_test_mean(x)["p_one_sided"] < 1e-6


def test_deflated_sharpe_penalizes_trials():
    rng = np.random.default_rng(2)
    r = rng.normal(0.05, 1, 500)
    psr = inf.probabilistic_sharpe(r)
    dsr = inf.deflated_sharpe(r, n_trials=50, sr_variance=0.05 ** 2 * 4)
    assert 0 < dsr < psr < 1


def test_monte_carlo_shapes_and_logic():
    pnl = np.array([100.0] * 60 + [-90.0] * 40)
    s = simulate(pnl, runs=10_000, method="shuffle", ruin_threshold_usd=500)
    assert s.runs == 10_000 and s.final_pnl_pct["50"] == pytest.approx(2400)
    assert s.prob_loss == 0.0 and 0 <= s.prob_ruin <= 1
    b = simulate(pnl, runs=10_000, method="bootstrap")
    assert 0 < b.prob_loss < 0.2
    blk = simulate(pnl, runs=2000, method="block", block=5)
    assert blk.n_trades == 100
    worse = simulate(pnl, runs=10_000, method="bootstrap", extra_cost_per_trade=30)
    assert worse.prob_loss > b.prob_loss


def test_cost_stress_monotone():
    rows = cost_stress(np.array([50.0, -40.0, 60.0]), np.array([1, 1, 2]), [0, 0.5], extra_slip_ticks=(0, 1))
    nets = [r["net_pnl"] for r in rows]
    assert nets[0] == 70 and nets == sorted(nets, reverse=True)[:2] + nets[2:] and rows[-1]["net_pnl"] < nets[0]
