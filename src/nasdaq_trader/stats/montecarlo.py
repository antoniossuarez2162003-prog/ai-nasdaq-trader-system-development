"""Monte Carlo simulation of trade sequences (>=10,000 runs by default).

Methods
- 'shuffle'  : permutation of the observed trades (path risk only; final P&L fixed).
- 'bootstrap': iid resampling with replacement (outcome uncertainty).
- 'block'    : moving-block bootstrap preserving short-range dependence.
Costs can be stressed by subtracting extra cost per trade.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class MonteCarloResult:
    method: str
    runs: int
    n_trades: int
    final_pnl_pct: dict
    max_dd_pct: dict
    prob_loss: float
    prob_ruin: float
    ruin_threshold_usd: float
    prob_daily_style_limit: float | None
    expected_final: float

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def _pct(a):
    return {str(q): float(np.quantile(a, q / 100)) for q in (1, 5, 25, 50, 75, 95, 99)}


def simulate(pnl: np.ndarray, runs: int = 10_000, method: str = "bootstrap", seed: int = 7,
             ruin_threshold_usd: float = 1_000.0, extra_cost_per_trade: float = 0.0, block: int = 5,
             horizon: int | None = None) -> MonteCarloResult:
    x = np.asarray(pnl, float) - extra_cost_per_trade
    n = len(x)
    if n == 0:
        raise ValueError("no trades to simulate")
    h = horizon or n
    rng = np.random.default_rng(seed)
    if method == "shuffle":
        if h != n:
            raise ValueError("shuffle requires horizon == n")
        idx = np.argsort(rng.random((runs, n)), axis=1)
    elif method == "bootstrap":
        idx = rng.integers(0, n, size=(runs, h))
    elif method == "block":
        nb = -(-h // block)
        starts = rng.integers(0, max(n - block + 1, 1), size=(runs, nb))
        idx = np.minimum((starts[:, :, None] + np.arange(block)).reshape(runs, -1)[:, :h], n - 1)
    else:
        raise ValueError(method)
    paths = np.cumsum(x[idx], axis=1)
    peaks = np.maximum.accumulate(np.c_[np.zeros(runs), paths], axis=1)[:, 1:]
    dd = (peaks - paths).max(axis=1)
    dd = np.maximum(dd, -np.minimum(paths.min(axis=1), 0))
    final = paths[:, -1]
    return MonteCarloResult(method, runs, h, _pct(final), _pct(dd), float((final < 0).mean()),
                            float((dd >= ruin_threshold_usd).mean()), ruin_threshold_usd, None, float(final.mean()))


def cost_stress(pnl: np.ndarray, contracts: np.ndarray, extra_per_side: list[float], tick_value: float = 0.5,
                extra_slip_ticks: list[int] = (0, 1, 2)) -> list[dict]:
    """Deterministic re-costing: each trade pays 2*extra_per_side + 2*slip*tick_value per contract more."""
    x, c = np.asarray(pnl, float), np.asarray(contracts, float)
    rows = []
    for e in extra_per_side:
        for s in extra_slip_ticks:
            adj = x - c * (2 * e + 2 * s * tick_value)
            gl = -adj[adj < 0].sum()
            rows.append({"extra_comm_per_side": e, "extra_slip_ticks": s, "net_pnl": float(adj.sum()),
                         "expectancy": float(adj.mean()), "profit_factor": float(adj[adj > 0].sum() / gl) if gl > 0 else float("inf")})
    return rows
