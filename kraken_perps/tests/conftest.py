import pytest


def tier(th, im, mm):
    return {"numNonContractUnits": th, "initialMargin": im, "maintenanceMargin": mm}


@pytest.fixture
def instruments_payload():
    """Synthetic /instruments payload with the live schema's fields (numbers are made up for tests)."""
    base = {"type": "flexible_futures", "tickSize": 1, "contractSize": 1, "contractValueTradePrecision": 4,
            "maxPositionSize": 100.0, "maxRelativeFundingRate": 0.005, "tradeable": True, "suspended": False,
            "postOnly": False, "base": "BTC", "quote": "USD",
            "retailMarginLevels": [tier(0, 0.01, 0.005)],
            "marginSchedules": {"europa": {"retail": [tier(1_000_000, 0.2, 0.1), tier(0, 0.1, 0.05)],
                                           "professional": [tier(0, 0.02, 0.01)]},
                                "dlt": {"retail": [tier(0, 0.5, 0.25)]}}}
    loose = dict(base, symbol="PF_LOOSEUSD",
                 marginSchedules={"europa": {"retail": [tier(0, 0.02, 0.01)]}})
    no_eu = dict(base, symbol="PF_NOEUUSD", marginSchedules={"dlt": {"retail": [tier(0, 0.5, 0.25)]}})
    return {"result": "success", "instruments": [dict(base, symbol="PF_XBTUSD"), loose, no_eu]}
