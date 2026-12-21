"""Directional bias engine: P(price higher in H hours) from a validated model.

Probabilities come ONLY from a model fitted on a training window and evaluated
on a later, purged test window. If the model does not beat climatology (base
rate) on Brier score out-of-sample, ``has_skill`` is False and ``predict``
returns the climatological probability - the engine never presents an
unvalidated number as a calibrated probability.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..data.timeframes import align_to
from ..features import indicators as ind
from ..ml.models import BaseRate, LogisticRegression, auc, brier, log_loss, reliability_table
from . import structure

FEATURES = ["r1", "r4", "r23", "ema20_slope", "dist_ema200", "trend_1h", "trend_4h", "pd_pos_1h", "rsi14"]


def bias_features(h1: pd.DataFrame, h4: pd.DataFrame | None = None) -> pd.DataFrame:
    c = h1["close"]
    a = ind.atr(h1, 14)
    f = pd.DataFrame(index=h1.index)
    f["r1"] = np.log(c / c.shift(1))
    f["r4"] = np.log(c / c.shift(4))
    f["r23"] = np.log(c / c.shift(23))
    e20 = ind.ema(c, 20)
    f["ema20_slope"] = (e20 - e20.shift(3)) / a
    f["dist_ema200"] = (c - ind.ema(c, 200)) / a
    st1 = structure.analyze(h1, strength=2)
    f["trend_1h"] = st1.per_bar["trend"].to_numpy()
    f["pd_pos_1h"] = st1.per_bar["pd_position"].clip(-1, 2).fillna(0.5).to_numpy()  # undefined range -> neutral
    if h4 is not None and len(h4) > 10:
        st4 = structure.analyze(h4, strength=2)
        f["trend_4h"] = align_to(h1.index, st4.per_bar, ["trend"])["trend"].to_numpy()
    else:
        f["trend_4h"] = 0.0
    f["rsi14"] = ind.rsi(c, 14) / 100.0
    return f[FEATURES]


def forward_label(h1: pd.DataFrame, horizon: int) -> pd.Series:
    fwd = h1["close"].shift(-horizon)
    lab = (fwd > h1["close"]).astype(float)
    lab[fwd.isna()] = np.nan
    return lab


@dataclass
class DirectionalBias:
    horizon: int = 4
    l2: float = 5.0
    model: LogisticRegression | None = None
    base: BaseRate = field(default_factory=BaseRate)
    has_skill: bool = False
    metrics: dict = field(default_factory=dict)

    def fit_evaluate(self, h1: pd.DataFrame, h4: pd.DataFrame | None, train_end: pd.Timestamp,
                     test_end: pd.Timestamp | None = None) -> dict:
        X = bias_features(h1, h4)
        y = forward_label(h1, self.horizon)
        valid = X.notna().all(axis=1) & y.notna()
        # purge: a training label at t looks ``horizon`` bars ahead, so drop the last
        # ``horizon`` training rows to keep labels strictly before the test window.
        tr = valid & (h1.index < train_end)
        tr_idx = np.nonzero(tr.to_numpy())[0]
        if len(tr_idx) > self.horizon:
            tr.iloc[tr_idx[-self.horizon:]] = False
        te = valid & (h1.index >= train_end)
        if test_end is not None:
            te &= h1.index < test_end
        if tr.sum() < 100 or te.sum() < 30:
            self.metrics = {"status": "INSUFFICIENT_DATA", "n_train": int(tr.sum()), "n_test": int(te.sum())}
            self.has_skill = False
            return self.metrics
        self.base.fit(None, y[tr].to_numpy())
        self.model = LogisticRegression(l2=self.l2).fit(X[tr].to_numpy(), y[tr].to_numpy(), FEATURES)
        p = self.model.predict_proba(X[te].to_numpy())
        yt = y[te].to_numpy()
        pb = self.base.predict_proba(yt)
        self.metrics = {
            "status": "EVALUATED", "horizon_hours": self.horizon, "n_train": int(tr.sum()), "n_test": int(te.sum()),
            "brier_model": brier(p, yt), "brier_climatology": brier(pb, yt),
            "logloss_model": log_loss(p, yt), "logloss_climatology": log_loss(pb, yt),
            "auc": auc(p, yt), "test_base_rate": float(yt.mean()), "train_base_rate": float(self.base.p_),
            "reliability": reliability_table(p, yt, bins=5), "weights": self.model.weights(),
        }
        self.has_skill = self.metrics["brier_model"] < self.metrics["brier_climatology"]
        self.metrics["has_skill"] = bool(self.has_skill)
        return self.metrics

    def predict(self, h1: pd.DataFrame, h4: pd.DataFrame | None = None) -> pd.DataFrame:
        """P(up over horizon), known at each 1H close. Falls back to base rate without skill."""
        X = bias_features(h1, h4)
        if self.model is None or not self.has_skill:
            p = np.full(len(X), self.base.p_)
            src = "CLIMATOLOGY"
        else:
            p = self.model.predict_proba(X.to_numpy())
            p[X.isna().any(axis=1).to_numpy()] = self.base.p_
            src = "MODEL"
        return pd.DataFrame({"p_up": p, "source": src}, index=h1.index)
