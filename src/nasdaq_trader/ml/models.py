"""Small, dependency-free (numpy) models with leakage-safe time-series validation.

Models are deliberately simple and auditable. Complexity is only justified if a
more complex model beats simpler ones out-of-sample (see ml/compare.py).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


class Standardizer:
    def fit(self, X: np.ndarray) -> Standardizer:
        self.mu = np.nanmean(X, axis=0)
        sd = np.nanstd(X, axis=0)
        self.sd = np.where(sd > 1e-12, sd, 1.0)
        return self

    def transform(self, X: np.ndarray) -> np.ndarray:
        Z = (X - self.mu) / self.sd
        return np.nan_to_num(Z, nan=0.0)


@dataclass
class LogisticRegression:
    l2: float = 1.0
    max_iter: int = 100
    tol: float = 1e-8
    coef_: np.ndarray | None = None
    intercept_: float = 0.0
    scaler: Standardizer | None = None
    feature_names: list[str] = field(default_factory=list)

    def fit(self, X: np.ndarray, y: np.ndarray, feature_names: list[str] | None = None) -> LogisticRegression:
        X = np.asarray(X, float)
        y = np.asarray(y, float)
        if len(np.unique(y)) < 2:
            raise ValueError("need both classes to fit")
        self.scaler = Standardizer().fit(X)
        Z = np.c_[np.ones(len(X)), self.scaler.transform(X)]
        w = np.zeros(Z.shape[1])
        reg = np.full(Z.shape[1], self.l2)
        reg[0] = 0.0  # no penalty on intercept
        for _ in range(self.max_iter):  # Newton / IRLS
            p = 1 / (1 + np.exp(-np.clip(Z @ w, -35, 35)))
            g = Z.T @ (p - y) + reg * w
            H = (Z * (p * (1 - p))[:, None]).T @ Z + np.diag(reg) + 1e-9 * np.eye(len(w))
            step = np.linalg.solve(H, g)
            w -= step
            if np.max(np.abs(step)) < self.tol:
                break
        self.intercept_, self.coef_ = float(w[0]), w[1:]
        self.feature_names = list(feature_names or [f"x{i}" for i in range(X.shape[1])])
        return self

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        if self.coef_ is None or self.scaler is None:
            raise RuntimeError("model not fitted")
        z = self.intercept_ + self.scaler.transform(np.asarray(X, float)) @ self.coef_
        return 1 / (1 + np.exp(-np.clip(z, -35, 35)))

    def weights(self) -> dict[str, float]:
        return dict(zip(self.feature_names, map(float, self.coef_)))


@dataclass
class BaseRate:
    p_: float = 0.5

    def fit(self, X, y, feature_names=None) -> BaseRate:
        self.p_ = float(np.mean(y))
        return self

    def predict_proba(self, X) -> np.ndarray:
        return np.full(len(X), self.p_)


@dataclass
class _Node:
    feature: int = -1
    threshold: float = 0.0
    left: _Node | None = None
    right: _Node | None = None
    value: float = 0.5


@dataclass
class DecisionTree:
    """Shallow CART classifier (Gini) - the 'more complex' comparator."""
    max_depth: int = 3
    min_leaf: int = 30
    root: _Node | None = None

    def fit(self, X, y, feature_names=None) -> DecisionTree:
        X = np.nan_to_num(np.asarray(X, float))
        y = np.asarray(y, float)
        self.root = self._grow(X, y, 0)
        return self

    def _grow(self, X, y, depth) -> _Node:
        node = _Node(value=(y.sum() + 1) / (len(y) + 2))  # Laplace-smoothed leaf probability
        if depth >= self.max_depth or len(y) < 2 * self.min_leaf or y.min() == y.max():
            return node
        best = (None, None, np.inf)
        for j in range(X.shape[1]):
            qs = np.unique(np.quantile(X[:, j], np.linspace(0.1, 0.9, 9)))
            for t in qs:
                m = X[:, j] <= t
                nl, nr = m.sum(), (~m).sum()
                if nl < self.min_leaf or nr < self.min_leaf:
                    continue
                pl, pr = y[m].mean(), y[~m].mean()
                gini = nl * pl * (1 - pl) + nr * pr * (1 - pr)
                if gini < best[2]:
                    best = (j, t, gini)
        if best[0] is None:
            return node
        j, t, _ = best
        m = X[:, j] <= t
        node.feature, node.threshold = j, float(t)
        node.left = self._grow(X[m], y[m], depth + 1)
        node.right = self._grow(X[~m], y[~m], depth + 1)
        return node

    def predict_proba(self, X) -> np.ndarray:
        X = np.nan_to_num(np.asarray(X, float))
        out = np.empty(len(X))
        for i, x in enumerate(X):
            n = self.root
            while n.left is not None:
                n = n.left if x[n.feature] <= n.threshold else n.right
            out[i] = n.value
        return out


def purged_walk_forward_splits(n: int, n_folds: int = 5, min_train: int | None = None, embargo: int = 0):
    """Expanding-window splits over time-ordered samples with an embargo gap.

    Yields (train_idx, test_idx); every train index < every test index - embargo.
    ``embargo`` must be >= the label horizon (in samples) to prevent label leakage.
    """
    min_train = min_train or n // (n_folds + 1)
    test_size = (n - min_train) // n_folds
    if test_size <= 0:
        raise ValueError("not enough samples for the requested folds")
    for k in range(n_folds):
        test_start = min_train + k * test_size
        test_end = n if k == n_folds - 1 else test_start + test_size
        train_end = max(0, test_start - embargo)
        yield np.arange(0, train_end), np.arange(test_start, test_end)


def brier(p: np.ndarray, y: np.ndarray) -> float:
    return float(np.mean((np.asarray(p) - np.asarray(y)) ** 2))


def log_loss(p: np.ndarray, y: np.ndarray) -> float:
    p = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6)
    y = np.asarray(y, float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def auc(p: np.ndarray, y: np.ndarray) -> float:
    p, y = np.asarray(p, float), np.asarray(y, int)
    pos, neg = p[y == 1], p[y == 0]
    if len(pos) == 0 or len(neg) == 0:
        return float("nan")
    import pandas as pd
    ranks = pd.Series(np.r_[pos, neg]).rank(method="average").to_numpy()
    return float((ranks[: len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def reliability_table(p: np.ndarray, y: np.ndarray, bins: int = 10) -> list[dict]:
    p, y = np.asarray(p, float), np.asarray(y, float)
    edges = np.linspace(0, 1, bins + 1)
    rows = []
    for a, b in zip(edges[:-1], edges[1:]):
        m = (p >= a) & ((p < b) if b < 1 else (p <= b))
        if m.sum():
            rows.append({"bin": f"{a:.1f}-{b:.1f}", "n": int(m.sum()), "mean_pred": float(p[m].mean()),
                         "observed": float(y[m].mean())})
    return rows
