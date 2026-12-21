import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from nasdaq_trader.data.synthetic import make_bars  # noqa: E402


@pytest.fixture(scope="session")
def bars_small():
    # ~2 trading weeks spanning the 2026-11-01 US DST change
    return make_bars("2026-10-25 21:00", "2026-11-07 00:00", seed=11)


@pytest.fixture(scope="session")
def bars_month():
    return make_bars("2026-09-13 21:00", "2026-10-31 00:00", seed=3)
