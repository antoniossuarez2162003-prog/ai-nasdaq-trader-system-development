"""Broker-independent interface. Implementations: SimBroker (simulation),
TradovateAdapter (placeholder that refuses to operate - live trading disabled)."""
from __future__ import annotations

from abc import ABC, abstractmethod

from .orders import AuthorizedOrder


class Broker(ABC):
    @abstractmethod
    def submit_bracket(self, order: AuthorizedOrder, now, bar_index: int) -> tuple[str | None, str]: ...

    @abstractmethod
    def cancel(self, order_id: str, reason: str = "") -> bool: ...

    @abstractmethod
    def flatten_all(self, bar_index: int, reason: str) -> None: ...

    @abstractmethod
    def net_position(self) -> int: ...

    @abstractmethod
    def reconcile(self, expected_net_position: int) -> dict: ...


class TradovateAdapter(Broker):
    """Placeholder for a future Tradovate integration. Live trading is DISABLED.

    Any construction attempt raises. Integration requires: verified API
    permissions, a demo-environment-only credential, simulation reliability
    sign-off, and an explicit change to the deployment policy (DEPLOYMENT_READINESS.md).
    """

    def __init__(self, *args, **kwargs):
        from ..security import LiveTradingDisabledError
        raise LiveTradingDisabledError("Tradovate adapter is not enabled: this system is simulation-only")

    def submit_bracket(self, order, now, bar_index):  # pragma: no cover
        raise NotImplementedError

    def cancel(self, order_id, reason=""):  # pragma: no cover
        raise NotImplementedError

    def flatten_all(self, bar_index, reason):  # pragma: no cover
        raise NotImplementedError

    def net_position(self):  # pragma: no cover
        raise NotImplementedError

    def reconcile(self, expected_net_position):  # pragma: no cover
        raise NotImplementedError
