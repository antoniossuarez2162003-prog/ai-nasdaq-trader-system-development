"""kraken_perps must stay independent of the MNQ project and must contain no private-API capability."""
import re
from pathlib import Path

KP = Path(__file__).resolve().parents[1]
REPO = KP.parent
SRC = sorted((KP / "src").rglob("*.py")) + sorted((KP / "tools").rglob("*.py"))


def test_no_imports_from_mnq_project():
    for f in SRC:
        assert not re.search(r"^\s*(from|import)\s+nasdaq_trader", f.read_text(), re.M), f


def test_mnq_project_does_not_import_kraken():
    for f in sorted((REPO / "src").rglob("*.py")) + sorted((REPO / "tools").rglob("*.py")):
        assert "kraken_perps" not in f.read_text(), f


def test_no_private_api_capability_in_source():
    banned = ["sendorder", "editorder", "cancelorder", "cancelallorders", "batchorder", "openpositions",
              "/accounts", "withdrawal", "transfer", "authent", "apikey", "api_key", "api-key", "x-api",
              "import hmac", "hmac.new", "nonce", "secret", "/derivatives/api/v3/orders"]
    for f in SRC:
        text = f.read_text().lower()
        for b in banned:
            assert b not in text, f"{f.name} contains {b!r}"


def test_simulation_only_flag():
    import kraken_perps
    assert kraken_perps.SIMULATION_ONLY is True
    kraken_perps.assert_simulation_only()
