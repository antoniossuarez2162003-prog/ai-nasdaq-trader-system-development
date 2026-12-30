"""Statistics for pre-registered studies: daily returns, Sharpe, block bootstrap, Holm. Pure Python, seeded."""
from __future__ import annotations

import math
import random

DAY_MS = 86_400_000


def daily_returns(equity_curve: list[tuple[int, float]], start_ms: int, end_ms: int,
                  final_adjust: float = 0.0) -> list[float]:
    """Returns between consecutive 00:00 UTC equity marks in [start_ms, end_ms]. ``final_adjust`` is added to the
    last mark (e.g. the cost of closing an open position)."""
    marks = [(t, e) for t, e in equity_curve if start_ms <= t <= end_ms and t % DAY_MS == 0]
    if len(marks) < 2:
        return []
    eq = [e for _, e in marks]
    eq[-1] += final_adjust
    return [b / a - 1 for a, b in zip(eq, eq[1:])]


def sharpe(rets: list[float], periods: int = 365) -> float:
    if len(rets) < 2:
        return float("nan")
    m = sum(rets) / len(rets)
    sd = math.sqrt(sum((r - m) ** 2 for r in rets) / (len(rets) - 1))
    return m / sd * math.sqrt(periods) if sd > 0 else float("nan")


def block_bootstrap_p(rets: list[float], block: int = 5, n: int = 10_000, seed: int = 20261230) -> float:
    """One-sided p-value for H0: mean <= 0, by circular block bootstrap of the de-meaned series."""
    k = len(rets)
    if k < 2 * block:
        return float("nan")
    obs = sum(rets) / k
    centred = [r - obs for r in rets]
    rng = random.Random(seed)
    nb = math.ceil(k / block)
    hits = 0
    for _ in range(n):
        s, cnt = 0.0, 0
        for _ in range(nb):
            st = rng.randrange(k)
            for j in range(block):
                if cnt == k:
                    break
                s += centred[(st + j) % k]
                cnt += 1
        if s / k >= obs:
            hits += 1
    return (hits + 1) / (n + 1)


def holm(pvals: dict[str, float]) -> dict[str, float]:
    """Holm-Bonferroni adjusted p-values (monotone); NaN counts as 1."""
    items = sorted(pvals.items(), key=lambda kv: 1.0 if math.isnan(kv[1]) else kv[1])
    m, out, running = len(items), {}, 0.0
    for i, (k, p) in enumerate(items):
        p = 1.0 if math.isnan(p) else p
        running = max(running, min(1.0, (m - i) * p))
        out[k] = running
    return out
