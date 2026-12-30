"""Security and safety guards: simulation-only enforcement, secret handling, config."""
from __future__ import annotations

import os
import re

from . import SIMULATION_ONLY


class LiveTradingDisabledError(RuntimeError):
    pass


def assert_simulation_only(requested_mode: str = "SIMULATION") -> None:
    """Refuse any mode other than simulation/paper. Cannot be bypassed by env vars."""
    if not SIMULATION_ONLY or requested_mode.upper() not in ("SIMULATION", "PAPER", "BACKTEST"):
        raise LiveTradingDisabledError(f"mode {requested_mode!r} refused: live trading is disabled")


SECRET_KEYS = re.compile(r"(passw(or)?d|secret|token|api[_-]?key|credential|^cid$|^sec$)", re.I)


def redact(mapping: dict) -> dict:
    """Copy of a mapping with secret-looking values masked (for logs/journals)."""
    out = {}
    for k, v in mapping.items():
        if isinstance(v, dict):
            out[k] = redact(v)
        elif SECRET_KEYS.search(str(k)):
            out[k] = "***REDACTED***" if v else v
        else:
            out[k] = v
    return out


def get_secret(name: str, required: bool = False) -> str | None:
    """Secrets come ONLY from environment variables, never from files in the repo."""
    v = os.environ.get(name)
    if required and not v:
        raise KeyError(f"environment variable {name} is not set")
    return v


def runtime_mode() -> str:
    mode = os.environ.get("NASDAQ_TRADER_MODE", "SIMULATION").upper()
    assert_simulation_only(mode)
    return mode
