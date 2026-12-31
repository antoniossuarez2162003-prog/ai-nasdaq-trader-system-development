"""JARVIS V2 MNQ hypotheses H15-H19: causal (prefix-invariant), well-formed, and no overlap with rejected IDs."""
import pandas as pd
import pytest

from nasdaq_trader.data.synthetic import make_bars
from nasdaq_trader.research.hypotheses import REGISTRY, Ctx
from nasdaq_trader.research.hypotheses_jv2 import ALREADY_REJECTED, REGISTRY_JV2


@pytest.fixture(scope="module")
def synth():
    return make_bars("2026-09-01", "2026-10-30", seed=21, vol_points=5.0)


@pytest.fixture(scope="module")
def full_events(synth):
    x = Ctx(synth)
    return {h.hid: h.detector(x) for h in REGISTRY_JV2}


@pytest.mark.parametrize("hyp", REGISTRY_JV2, ids=lambda h: h.hid)
def test_prefix_invariant_and_well_formed(synth, full_events, hyp):
    full = full_events[hyp.hid]
    assert set(full.columns) >= {"time", "direction", "exit_time"}
    assert set(full["direction"].unique()) <= {-1, 1}
    assert len(full) > 0, f"{hyp.hid} produced no events on synthetic data"
    assert (full["exit_time"] > full["time"]).all()
    for cut in ("2026-10-08 15:47", "2026-10-21 18:03"):
        part = synth[synth.index <= pd.Timestamp(cut, tz="UTC")]
        ev = hyp.detector(Ctx(part))
        ref = full[full["time"] <= part.index[-1]]
        pd.testing.assert_frame_equal(ev[["time", "direction"]].reset_index(drop=True),
                                      ref[["time", "direction"]].reset_index(drop=True))


def test_new_ids_do_not_reuse_rejected_ids():
    old = {h.hid for h in REGISTRY}
    new = {h.hid for h in REGISTRY_JV2}
    assert not old & new
    rejected = {i for ids in ALREADY_REJECTED.values() for i in ids}
    assert rejected <= old
