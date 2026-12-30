"""Statistical inference: bootstrap confidence intervals, significance tests, multiple-testing
corrections and the probabilistic / deflated Sharpe ratio. numpy + stdlib only."""
from __future__ import annotations

import math
from statistics import NormalDist

import numpy as np

_N = NormalDist()
EULER_GAMMA = 0.5772156649015329


def bootstrap_ci(x: np.ndarray, stat=np.mean, n: int = 10_000, alpha: float = 0.05, seed: int = 0,
                 block: int = 1) -> tuple[float, float, float]:
    """Percentile bootstrap (moving-block when block>1). Returns (point, lo, hi)."""
    x = np.asarray(x, float)
    if len(x) < 2:
        return (float(stat(x)) if len(x) else float("nan"), float("nan"), float("nan"))
    rng = np.random.default_rng(seed)
    m = len(x)
    if block <= 1:
        idx = rng.integers(0, m, size=(n, m))
    else:
        nb = math.ceil(m / block)
        starts = rng.integers(0, m - block + 1, size=(n, nb))
        idx = (starts[:, :, None] + np.arange(block)).reshape(n, -1)[:, :m]
    samples = x[idx]
    vals = np.apply_along_axis(stat, 1, samples) if stat not in (np.mean, np.sum) else stat(samples, axis=1)
    return float(stat(x)), float(np.quantile(vals, alpha / 2)), float(np.quantile(vals, 1 - alpha / 2))


def profit_factor(x):
    x = np.asarray(x, float)
    gl = -x[x < 0].sum()
    return x[x > 0].sum() / gl if gl > 0 else np.inf


def t_test_mean(x: np.ndarray, mu0: float = 0.0) -> dict:
    """One-sided test of mean > mu0 (normal approximation to Student-t for n>=30; flagged otherwise)."""
    x = np.asarray(x, float)
    n = len(x)
    if n < 2 or x.std(ddof=1) == 0:
        return {"n": n, "t": float("nan"), "p_one_sided": float("nan"), "small_sample": True}
    t = (x.mean() - mu0) / (x.std(ddof=1) / math.sqrt(n))
    # Student-t tail via Cornish-Fisher-free approximation: use normal for n>=30, else a conservative df correction
    df = n - 1
    z = t * (1 - 1 / (4 * df)) / math.sqrt(1 + t * t / (2 * df)) if df < 30 else t
    return {"n": n, "t": float(t), "p_one_sided": float(1 - _N.cdf(z)), "small_sample": n < 30}


def bootstrap_p_value(x: np.ndarray, n: int = 10_000, seed: int = 0) -> float:
    """One-sided bootstrap p-value for mean > 0 under the null shifted to zero mean."""
    x = np.asarray(x, float)
    if len(x) < 2:
        return float("nan")
    rng = np.random.default_rng(seed)
    x0 = x - x.mean()
    means = x0[rng.integers(0, len(x), size=(n, len(x)))].mean(axis=1)
    return float((np.sum(means >= x.mean()) + 1) / (n + 1))


def holm(pvals: list[float]) -> list[float]:
    p = np.asarray(pvals, float)
    m = len(p)
    order = np.argsort(p)
    adj = np.empty(m)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * p[i]))
        adj[i] = running
    return adj.tolist()


def benjamini_hochberg(pvals: list[float]) -> list[float]:
    p = np.asarray(pvals, float)
    m = len(p)
    order = np.argsort(p)[::-1]
    adj = np.empty(m)
    running = 1.0
    for k, i in enumerate(order):
        rank = m - k
        running = min(running, p[i] * m / rank)
        adj[i] = running
    return adj.tolist()


def _moments(x):
    x = np.asarray(x, float)
    mu, sd = x.mean(), x.std(ddof=0)
    if sd == 0:
        return 0.0, 3.0
    z = (x - mu) / sd
    return float((z ** 3).mean()), float((z ** 4).mean())


def probabilistic_sharpe(returns: np.ndarray, sr_benchmark: float = 0.0) -> float:
    """PSR (Bailey & Lopez de Prado): P(true per-period SR > benchmark)."""
    r = np.asarray(returns, float)
    n = len(r)
    if n < 3 or r.std(ddof=1) == 0:
        return float("nan")
    sr = r.mean() / r.std(ddof=1)
    g3, g4 = _moments(r)
    denom = math.sqrt(max(1e-12, 1 - g3 * sr + (g4 - 1) / 4 * sr * sr))
    return float(_N.cdf((sr - sr_benchmark) * math.sqrt(n - 1) / denom))


def expected_max_sharpe(n_trials: int, sr_variance: float) -> float:
    """Expected maximum per-period SR among n_trials skill-less strategies."""
    if n_trials <= 1:
        return 0.0
    a = _N.inv_cdf(1 - 1 / n_trials)
    b = _N.inv_cdf(1 - 1 / (n_trials * math.e))
    return math.sqrt(max(sr_variance, 0.0)) * ((1 - EULER_GAMMA) * a + EULER_GAMMA * b)


def deflated_sharpe(returns: np.ndarray, n_trials: int, sr_variance: float) -> float:
    return probabilistic_sharpe(returns, expected_max_sharpe(n_trials, sr_variance))


def min_trades_for_significance(win_rate: float, rr: float, alpha: float = 0.05, power: float = 0.8) -> float:
    """Approximate trades needed to detect expectancy (in R) of a binary +rr/-1 payoff vs 0."""
    e = win_rate * rr - (1 - win_rate)
    var = win_rate * (rr - e) ** 2 + (1 - win_rate) * (-1 - e) ** 2
    if e <= 0:
        return float("inf")
    z = _N.inv_cdf(1 - alpha) + _N.inv_cdf(power)
    return float((z * math.sqrt(var) / e) ** 2)
