"""Compare simple vs complex models out-of-sample with purged walk-forward splits.

Rule: a more complex model is preferred only if it beats the simpler one on OOS Brier
score by more than ``min_improvement`` in a majority of folds. Otherwise the simpler
model (ultimately the base rate, i.e. "no model") wins.
"""
from __future__ import annotations

import numpy as np

from .models import BaseRate, DecisionTree, LogisticRegression, auc, brier, purged_walk_forward_splits

MODELS = {
    "base_rate": lambda: BaseRate(),
    "logistic": lambda: LogisticRegression(l2=5.0),
    "tree_d3": lambda: DecisionTree(max_depth=3, min_leaf=30),
}
ORDER = ["base_rate", "logistic", "tree_d3"]  # increasing complexity


def compare_models(X: np.ndarray, y: np.ndarray, n_folds: int = 5, embargo: int = 5, min_improvement: float = 0.002) -> dict:
    X, y = np.asarray(X, float), np.asarray(y, float)
    folds = list(purged_walk_forward_splits(len(X), n_folds=n_folds, embargo=embargo))
    per = {k: [] for k in ORDER}
    aucs = {k: [] for k in ORDER}
    used = 0
    for tr, te in folds:
        if len(np.unique(y[tr])) < 2 or len(te) == 0:
            continue
        used += 1
        for k in ORDER:
            m = MODELS[k]().fit(X[tr], y[tr])
            p = m.predict_proba(X[te])
            per[k].append(brier(p, y[te]))
            aucs[k].append(auc(p, y[te]) if len(np.unique(y[te])) == 2 else np.nan)
    chosen = "base_rate"
    for k in ORDER[1:]:
        wins = sum(b < c - min_improvement for b, c in zip(per[k], per[chosen]))
        if used and wins > used / 2:
            chosen = k
    return {"folds_used": used, "brier": {k: float(np.mean(v)) if v else float("nan") for k, v in per.items()},
            "auc": {k: float(np.nanmean(v)) if v and not np.all(np.isnan(v)) else float("nan") for k, v in aucs.items()},
            "brier_by_fold": per, "chosen": chosen,
            "verdict": "NO_PREDICTIVE_SKILL" if chosen == "base_rate" else f"{chosen.upper()}_BEATS_SIMPLER"}
