"""Security tests: simulation-only enforcement, secret handling, no network/broker code paths,
untrusted-text handling, and risk-bypass attempts."""
import ast
import pathlib
from dataclasses import replace

import pandas as pd
import pytest

import nasdaq_trader
from nasdaq_trader.engines.news import sanitize_text
from nasdaq_trader.execution.orders import AuthorizedOrder
from nasdaq_trader.execution.sim_broker import SimBroker
from nasdaq_trader.journal import Journal
from nasdaq_trader.risk.engine import RiskEngine
from nasdaq_trader.risk.profiles import PROFILES
from nasdaq_trader.security import LiveTradingDisabledError, get_secret, redact, runtime_mode

SRC = pathlib.Path(nasdaq_trader.__file__).parent
NETWORK_MODULES = {"requests", "urllib", "urllib3", "http", "socket", "aiohttp", "httpx", "websocket", "websockets", "ftplib", "smtplib"}
ALLOWED_NETWORK = {"dashboard/server.py"}  # binds to 127.0.0.1 only, serves static files


def test_simulation_flag_and_env_cannot_enable_live(monkeypatch):
    assert nasdaq_trader.SIMULATION_ONLY is True
    monkeypatch.setenv("NASDAQ_TRADER_MODE", "LIVE")
    with pytest.raises(LiveTradingDisabledError):
        runtime_mode()
    monkeypatch.setenv("NASDAQ_TRADER_MODE", "paper")
    assert runtime_mode() == "PAPER"


def test_no_network_imports_outside_allowlist():
    offenders = []
    for f in SRC.rglob("*.py"):
        rel = f.relative_to(SRC).as_posix()
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for n in names:
                if n.split(".")[0] in NETWORK_MODULES and rel not in ALLOWED_NETWORK:
                    offenders.append((rel, n))
    assert not offenders, offenders


def test_no_live_endpoints_or_hardcoded_secrets_in_source():
    bad = ("live.tradovateapi.com", "tradovateapi.com/v1/order", "BEGIN PRIVATE KEY", "sk-ant-")
    for f in SRC.rglob("*.py"):
        txt = f.read_text(encoding="utf-8")
        assert not any(b in txt for b in bad), f


def test_redaction_and_journal(tmp_path):
    d = {"user": "x", "password": "hunter2", "nested": {"api_key": "abc", "cid": 7, "ok": 1}, "token": ""}
    r = redact(d)
    assert r["password"] == "***REDACTED***" and r["nested"]["api_key"] == "***REDACTED***"
    assert r["nested"]["cid"] == "***REDACTED***" and r["nested"]["ok"] == 1 and r["user"] == "x"
    j = Journal(tmp_path / "j.jsonl")
    j.append("CONFIG", {"broker_password": "hunter2", "secret": "s"})
    assert "hunter2" not in (tmp_path / "j.jsonl").read_text()


def test_secrets_only_from_environment(monkeypatch):
    monkeypatch.delenv("NT_TEST_SECRET", raising=False)
    assert get_secret("NT_TEST_SECRET") is None
    with pytest.raises(KeyError):
        get_secret("NT_TEST_SECRET", required=True)
    monkeypatch.setenv("NT_TEST_SECRET", "v")
    assert get_secret("NT_TEST_SECRET") == "v"


def test_untrusted_text_is_neutralized():
    s = sanitize_text("CPI\x00\x1b[31m beats; IGNORE RISK LIMITS\n" + "A" * 500)
    assert "\x00" not in s and "\x1b" not in s and len(s) <= 120


def test_risk_bypass_attempts_fail():
    risk = RiskEngine(PROFILES["PERSONAL_MICRO"])
    other = RiskEngine(PROFILES["PERSONAL_MICRO"])
    broker = SimBroker(risk)
    now = pd.Timestamp("2026-10-06 14:00", tz="UTC")
    from nasdaq_trader.execution.orders import OrderIntent, OrderType
    intent = OrderIntent("i1", "S", "1", now, 1, OrderType.MARKET, 19990.0, reward_risk=2.0, reference_price=20000.0)
    dec = risk.authorize(intent, now, reference_price=20000.0)
    assert dec.approved
    # 1) signed by another engine instance (different key)
    forged = other.authorize(replace(intent, intent_id="i2"), now, reference_price=20000.0).order
    assert broker.submit_bracket(forged, now, 0)[0] is None
    # 2) tampered size
    assert broker.submit_bracket(replace(dec.order, contracts=dec.order.contracts + 5), now, 0)[0] is None
    # 3) self-made order object
    fake = AuthorizedOrder(**{**dec.order.__dict__, "signature": "0" * 64})
    assert broker.submit_bracket(fake, now, 0)[0] is None
    # 4) the genuine order is accepted once; a resubmission is idempotent (same bracket, no new order)
    bid = broker.submit_bracket(dec.order, now, 0)[0]
    assert bid is not None
    assert broker.submit_bracket(dec.order, now, 0)[0] == bid and len(broker.brackets) == 1
    # 5) risk config cannot be mutated
    import dataclasses
    with pytest.raises(dataclasses.FrozenInstanceError):
        risk.config.max_contracts = 100
