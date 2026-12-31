"""Setup intelligence: decision-time only, explains validity, never authorises a trade."""
import pandas as pd
import pytest

from nasdaq_trader.data.synthetic import make_bars
from nasdaq_trader.intelligence.setup import explain, explain_at


@pytest.fixture(scope="module")
def bars():
    return make_bars("2026-03-02", "2026-03-31", seed=11)


def test_explain_at_equals_explain_on_prefix_and_ignores_future(bars):
    t = pd.Timestamp("2026-03-25 15:00", tz="UTC")        # 11:00 ET
    a = explain_at(bars, t, direction=1).to_dict()
    b = explain(bars[bars.index <= t], direction=1).to_dict()
    assert a == b
    poisoned = bars.copy()
    poisoned.loc[poisoned.index > t, ["open", "high", "low", "close"]] *= 3   # change only the future
    assert explain_at(poisoned, t, direction=1).to_dict() == a


def test_never_authorises_and_always_explains(bars):
    for t in pd.date_range("2026-03-24 14:00", "2026-03-24 20:00", freq="47min", tz="UTC"):
        for d in (1, -1, None):
            r = explain_at(bars, t, d)
            assert r.authorizes_trade is False
            assert r.verdict in ("VALID_CONTEXT", "WEAK_CONTEXT", "NO_TRADE", "CONTEXT_ONLY")
            assert "risk engine decides" in r.explanation


def test_no_trade_outside_rth_and_opening_minutes(bars):
    r = explain_at(bars, pd.Timestamp("2026-03-24 08:00", tz="UTC"), 1)        # 04:00 ET
    assert r.verdict == "NO_TRADE" and any("outside regular trading hours" in x for x in r.no_trade)
    r = explain_at(bars, pd.Timestamp("2026-03-24 13:32", tz="UTC"), 1)        # 09:32 ET (EDT)
    assert any("first 5 minutes" in x for x in r.no_trade)


def test_insufficient_history_is_no_trade(bars):
    r = explain(bars.iloc[:400], 1)
    assert r.verdict == "NO_TRADE" and any("not enough history" in x for x in r.no_trade)


def test_sweep_detection():
    idx = pd.date_range("2026-03-24 13:00", periods=60, freq="1min", tz="UTC") + pd.Timedelta(minutes=1)
    base = make_bars("2026-03-02", "2026-03-24 13:00", seed=3)
    px = float(base["close"].iloc[-1])
    from nasdaq_trader.intelligence.setup import _levels
    lv = _levels(base)
    onh = lv["ONH"]
    rows = []
    for i, ts in enumerate(idx):
        if i == 50:
            rows.append((onh - 1, onh + 3, onh - 2, onh - 1.5))   # trade above ONH, close back below
        else:
            p = min(px, onh - 5)
            rows.append((p, p + 0.5, p - 0.5, p))
    add = pd.DataFrame(rows, index=idx, columns=["open", "high", "low", "close"]).assign(volume=100.0)
    df = pd.concat([base, add])
    r = explain(df, -1)
    names = [s["level"] for s in r.liquidity["swept_and_reclaimed"]]
    assert "ONH" in names
    assert any("ONH swept" in s for s in r.supports)
