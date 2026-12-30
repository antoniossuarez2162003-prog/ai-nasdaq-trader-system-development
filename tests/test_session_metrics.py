import pandas as pd

from nasdaq_trader.data.sessions import SESSION_WINDOWS
from nasdaq_trader.stats.metrics import session_breakdown


def test_session_breakdown_includes_all_zero_trade_sessions():
    result = session_breakdown(pd.DataFrame())
    assert list(result.index) == list(SESSION_WINDOWS)
    assert (result["trades"] == 0).all()
    assert (result["net_pnl"] == 0).all()


def test_session_breakdown_groups_by_entry_session_and_keeps_empty_buckets():
    trades = pd.DataFrame(
        {
            # Bar-close UTC timestamps: 18:00 ET ASIA, 03:00 ET London,
            # and 09:30 ET NY AM (winter / EST).
            "entry_time": pd.to_datetime([
                "2026-11-16T23:01:00Z",
                "2026-11-17T08:01:00Z",
                "2026-11-17T14:31:00Z",
            ]),
            "net_pnl": [100.0, -50.0, 25.0],
            "r_multiple": [2.0, -1.0, 0.5],
        }
    )
    result = session_breakdown(trades)
    assert result.loc["ASIA", "trades"] == 1
    assert result.loc["ASIA", "net_pnl"] == 100.0
    assert result.loc["LONDON", "net_pnl"] == -50.0
    assert result.loc["NY_AM", "expectancy_r"] == 0.5
    assert result.loc["NY_PM", "trades"] == 0
    assert list(result.index) == list(SESSION_WINDOWS)


def test_session_breakdown_surfaces_off_session_entries():
    trades = pd.DataFrame(
        {
            "entry_time": pd.to_datetime(["2026-11-21T22:01:00Z"]),  # Saturday maintenance halt (17:00 ET)
            "net_pnl": [10.0],
            "r_multiple": [0.2],
        }
    )
    result = session_breakdown(trades)
    assert result.loc["OFF", "trades"] == 1
    assert result.loc["OFF", "net_pnl"] == 10.0


def test_dashboard_renders_session_breakdown_with_empty_sessions():
    from nasdaq_trader.dashboard.report import render

    trades = pd.DataFrame(
        {
            "entry_time": pd.to_datetime(["2026-11-16T23:01:00Z"]),
            "net_pnl": [12.5],
            "r_multiple": [0.25],
        }
    )
    html = render("session report", {"trades": 1}, trades, None, {})
    assert "Performance by entry session (ET)" in html
    assert "ASIA" in html and "LONDON" in html and "NY_AM" in html
    assert "NY_PM" in html and "CLOSE" in html
