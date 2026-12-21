"""Research runner: evaluates each pre-registered hypothesis on a split, then walk-forward,
Monte Carlo and cost stress, with multiple-testing control across ALL hypotheses tried.

Signals are generated on the full loaded history (warm-up allowed), which is safe because
every strategy is prefix-invariant (tested); only signals timestamped inside the evaluated
window are traded, on that window's bars."""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..backtest.engine import run_backtest
from ..execution.sim_broker import CostModel, FillModel
from ..risk.engine import RiskConfig
from ..risk.profiles import PROFILES
from ..stats import inference as inf
from ..stats.metrics import compute_metrics
from ..stats.montecarlo import simulate
from ..strategies.context import FeatureContext

BASE_COSTS = CostModel(commission_per_side=1.0, entry_slippage_ticks=1, stop_slippage_ticks=1)
STRESS_COSTS = CostModel(commission_per_side=1.5, entry_slippage_ticks=2, stop_slippage_ticks=2, target_slippage_ticks=1)


@dataclass
class StrategyEval:
    name: str
    window: tuple
    metrics: dict
    trades: pd.DataFrame
    signals: list
    tests: dict = field(default_factory=dict)
    blocked: str = ""


def generate(strategy, df: pd.DataFrame, ctx: FeatureContext | None):
    try:
        return strategy.generate(df, ctx=ctx) if ctx is not None and hasattr(strategy, "_run") else strategy.generate(df)
    except TypeError:
        return strategy.generate(df)


def evaluate_window(strategy, df: pd.DataFrame, start, end, ctx: FeatureContext | None = None,
                    signals: list | None = None, risk: RiskConfig | None = None,
                    costs: CostModel = BASE_COSTS, fills: FillModel | None = None) -> StrategyEval:
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    sigs = signals if signals is not None else generate(strategy, df, ctx)
    sub = df[(df.index >= start) & (df.index < end)]
    win = [s for s in sigs if start <= s.time < end]
    res = run_backtest(sub, win, risk or PROFILES["RESEARCH_1LOT"], costs=costs, fills=fills or FillModel(),
                       journal_decisions=False)
    m = compute_metrics(res.trades, window=(start, end))
    m["signals"] = len(win)
    m["rejected"] = len(res.rejections)
    ev = StrategyEval(strategy.name, (start, end), m, res.trades, win,
                      blocked=getattr(strategy, "blocked_reason", ""))
    if len(res.trades) >= 2:
        r = res.trades["r_multiple"].to_numpy(float)
        p = res.trades["net_pnl"].to_numpy(float)
        ev.tests = {"p_boot_mean_pnl": inf.bootstrap_p_value(p, n=10_000),
                    "t_test": inf.t_test_mean(p),
                    "ci_expectancy_usd": inf.bootstrap_ci(p, n=10_000),
                    "ci_expectancy_r": inf.bootstrap_ci(r, n=10_000),
                    "ci_profit_factor": inf.bootstrap_ci(p, stat=inf.profit_factor, n=2_000)}
    return ev


def walk_forward(strategy, df: pd.DataFrame, start, end, n_folds: int = 6, ctx: FeatureContext | None = None,
                 signals: list | None = None, costs: CostModel = BASE_COSTS) -> dict:
    """Fixed-parameter walk-forward: consecutive, non-overlapping time folds. Reports the share of
    folds with positive net P&L (consistency) - no parameter is fitted, so no fold leaks."""
    sigs = signals if signals is not None else generate(strategy, df, ctx)
    edges = pd.date_range(pd.Timestamp(start), pd.Timestamp(end), periods=n_folds + 1)
    folds = []
    for a, b in zip(edges[:-1], edges[1:]):
        e = evaluate_window(strategy, df, a, b, signals=sigs, costs=costs)
        folds.append({"start": str(a), "end": str(b), "trades": e.metrics["trades"],
                      "net_pnl": e.metrics["net_pnl"], "expectancy_r": e.metrics["expectancy_r"]})
    active = [f for f in folds if f["trades"] > 0]
    return {"folds": folds, "positive_share": float(np.mean([f["net_pnl"] > 0 for f in active])) if active else 0.0}


def walk_forward_rr_selection(strategy_factory, df, start, end, grid=(1.5, 2.0, 3.0), n_folds: int = 4,
                              ctx: FeatureContext | None = None, costs: CostModel = BASE_COSTS) -> dict:
    """Anchored walk-forward with in-sample parameter (R:R) selection and OOS application."""
    edges = pd.date_range(pd.Timestamp(start), pd.Timestamp(end), periods=n_folds + 2)
    cache = {rr: generate(strategy_factory(rr), df, ctx) for rr in grid}
    rows, oos = [], []
    for i in range(1, n_folds + 1):
        tr_end, te_end = edges[i], edges[i + 1]
        scores = {rr: evaluate_window(strategy_factory(rr), df, edges[0], tr_end, signals=cache[rr], costs=costs).metrics
                  for rr in grid}
        best = max(grid, key=lambda rr: (scores[rr]["expectancy_r"] if scores[rr]["trades"] >= 10 else -9))
        te = evaluate_window(strategy_factory(best), df, tr_end, te_end, signals=cache[best], costs=costs)
        rows.append({"train_end": str(tr_end), "test_end": str(te_end), "chosen_rr": best,
                     "is_expectancy_r": scores[best]["expectancy_r"], "oos_trades": te.metrics["trades"],
                     "oos_net_pnl": te.metrics["net_pnl"], "oos_expectancy_r": te.metrics["expectancy_r"]})
        oos.append(te.trades)
    allo = pd.concat([t for t in oos if len(t)], ignore_index=True) if any(len(t) for t in oos) else pd.DataFrame()
    return {"folds": rows, "oos_trades": len(allo), "oos_net_pnl": float(allo["net_pnl"].sum()) if len(allo) else 0.0}


def research_suite(strategies, df: pd.DataFrame, start, end, label: str, mc_runs: int = 10_000,
                   wf_folds: int = 6, log=print) -> dict:
    t0 = time.time()
    ctx = FeatureContext.build(df)
    log(f"[{label}] context built in {time.time() - t0:.1f}s")
    rows, evals = [], {}
    for s in strategies:
        t1 = time.time()
        sigs = generate(s, df, ctx)
        base = evaluate_window(s, df, start, end, signals=sigs)
        stress = evaluate_window(s, df, start, end, signals=sigs, costs=STRESS_COSTS)
        wf = walk_forward(s, df, start, end, wf_folds, signals=sigs)
        mc = None
        if base.metrics["trades"] >= 5:
            mc = simulate(base.trades["net_pnl"].to_numpy(), runs=mc_runs, method="bootstrap",
                          ruin_threshold_usd=1000).to_dict()
        evals[s.name] = {"base": base, "stress": stress, "wf": wf, "mc": mc}
        rows.append({"strategy": s.name, "trades": base.metrics["trades"], "net_pnl": base.metrics["net_pnl"],
                     "pf": base.metrics["profit_factor"], "exp_r": base.metrics["expectancy_r"],
                     "win_rate": base.metrics["win_rate"], "max_dd": base.metrics["max_drawdown_usd"],
                     "sharpe": base.metrics["sharpe"], "stress_net": stress.metrics["net_pnl"],
                     "wf_pos_share": wf["positive_share"], "p_raw": base.tests.get("p_boot_mean_pnl", np.nan),
                     "mc_prob_loss": mc["prob_loss"] if mc else np.nan, "blocked": base.blocked})
        log(f"[{label}] {s.name}: {base.metrics['trades']} trades net {base.metrics['net_pnl']:.2f} ({time.time() - t1:.1f}s)")
    table = pd.DataFrame(rows)
    tested = table["p_raw"].notna()
    table["p_holm"] = np.nan
    table["p_bh"] = np.nan
    if tested.any():
        # family = every hypothesis evaluated, untestable (0-1 trade) ones count as p=1
        p_all = table["p_raw"].fillna(1.0).tolist()
        table["p_holm"], table["p_bh"] = inf.holm(p_all), inf.benjamini_hochberg(p_all)
    return {"label": label, "window": (str(start), str(end)), "table": table, "evals": evals}
