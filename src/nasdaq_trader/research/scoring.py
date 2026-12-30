"""Setup quality score (0-100).

The score is a monotone transform of a model fitted on DEVELOPMENT trades only:
P(trade R > 0 | causal setup features), estimated by L2 logistic regression, and
reported as the percentile of that probability within the training distribution.
Weights are therefore derived from data, not intuition. With fewer than ``min_trades``
training trades no data-derived score is produced; the scorer returns a neutral 50
and status INSUFFICIENT_DATA rather than a fabricated weighting.
The score informs; it never authorizes. Risk authorization is independent.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..ml.models import LogisticRegression, auc, brier


@dataclass
class SetupScorer:
    min_trades: int = 150
    l2: float = 5.0
    status: str = "UNFITTED"
    model: LogisticRegression | None = None
    train_probs: np.ndarray | None = None
    features: list[str] = field(default_factory=list)
    train_n: int = 0

    def fit(self, X: pd.DataFrame, r_multiple: np.ndarray) -> SetupScorer:
        y = (np.asarray(r_multiple, float) > 0).astype(float)
        self.features, self.train_n = list(X.columns), len(X)
        if len(X) < self.min_trades or len(np.unique(y)) < 2:
            self.status = "INSUFFICIENT_DATA"
            return self
        self.model = LogisticRegression(l2=self.l2).fit(X.to_numpy(float), y, self.features)
        self.train_probs = np.sort(self.model.predict_proba(X.to_numpy(float)))
        self.status = "FITTED"
        return self

    def probability(self, X: pd.DataFrame) -> np.ndarray:
        if self.status != "FITTED":
            return np.full(len(X), np.nan)
        return self.model.predict_proba(X[self.features].to_numpy(float))

    def score(self, X: pd.DataFrame) -> np.ndarray:
        if self.status != "FITTED":
            return np.full(len(X), 50.0)
        p = self.probability(X)
        return 100.0 * np.searchsorted(self.train_probs, p, side="right") / len(self.train_probs)

    def weights(self) -> dict:
        return self.model.weights() if self.model else {}

    def evaluate(self, X: pd.DataFrame, r_multiple: np.ndarray, buckets=(0, 40, 60, 80, 101)) -> dict:
        r = np.asarray(r_multiple, float)
        y = (r > 0).astype(float)
        s = self.score(X)
        rows = []
        for lo, hi in zip(buckets[:-1], buckets[1:]):
            m = (s >= lo) & (s < hi)
            rows.append({"bucket": f"{lo}-{min(hi, 100)}", "n": int(m.sum()),
                         "win_rate": float(y[m].mean()) if m.any() else float("nan"),
                         "expectancy_r": float(r[m].mean()) if m.any() else float("nan")})
        out = {"status": self.status, "buckets": rows}
        if self.status == "FITTED" and len(np.unique(y)) == 2:
            p = self.probability(X)
            out.update({"auc": auc(p, y), "brier": brier(p, y), "brier_base": brier(np.full(len(y), y.mean()), y),
                        "spearman_score_r": float(pd.Series(s).rank().corr(pd.Series(r).rank()))})
        return out
