import pytest

from kraken_perps.contracts import SpecError, spec_from_instruments


def test_uses_platform_retail_schedule_not_generic_levels(instruments_payload):
    s = spec_from_instruments(instruments_payload, "PF_XBTUSD")
    assert s.platform == "europa" and s.client_class == "retail"
    assert s.tiers[0].initial == 0.1              # europa retail, not the 1% generic retailMarginLevels
    assert s.max_leverage(1_000) == pytest.approx(10)


def test_tiers_sorted_and_selected_by_notional(instruments_payload):
    s = spec_from_instruments(instruments_payload, "PF_XBTUSD")
    assert [t.threshold for t in s.tiers] == [0, 1_000_000]
    assert s.initial_margin(500_000) == pytest.approx(50_000)
    assert s.initial_margin(2_000_000) == pytest.approx(400_000)
    assert s.max_leverage(2_000_000) == pytest.approx(5)


def test_leverage_hard_capped_at_10x_even_if_schedule_allows_more(instruments_payload):
    s = spec_from_instruments(instruments_payload, "PF_LOOSEUSD")
    assert 1 / s.tiers[0].initial == pytest.approx(50)
    assert s.max_leverage() == 10


def test_missing_platform_schedule_refused(instruments_payload):
    with pytest.raises(SpecError, match="no 'retail' margin schedule"):
        spec_from_instruments(instruments_payload, "PF_NOEUUSD")


def test_unknown_symbol_and_bad_payload(instruments_payload):
    with pytest.raises(SpecError):
        spec_from_instruments(instruments_payload, "PF_NOPE")
    with pytest.raises(SpecError):
        spec_from_instruments({"result": "error"}, "PF_XBTUSD")


def test_quantity_rounds_toward_zero(instruments_payload):
    s = spec_from_instruments(instruments_payload, "PF_XBTUSD")
    assert s.min_qty == pytest.approx(0.0001)
    assert s.round_qty(0.12349) == pytest.approx(0.1234)
    assert s.round_qty(-0.12349) == pytest.approx(-0.1234)
    assert s.round_qty(0.00009) == 0.0
