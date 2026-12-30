"""Read-only client for Kraken Futures PUBLIC endpoints.

Only paths on an explicit allowlist can be requested, on one fixed host, with GET and no custom headers. There is
no code path that can add credentials or reach a private endpoint.
"""
from __future__ import annotations

import hashlib
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

HOST = "https://futures.kraken.com"
USER_AGENT = "kraken-perps-research/0.1"
CHART_INTERVALS = ("1m", "5m", "15m", "30m", "1h", "4h", "12h", "1d", "1w")
ALLOWED_PATHS = (
    re.compile(r"^/derivatives/api/v3/instruments$"),
    re.compile(r"^/derivatives/api/v3/instruments/status$"),
    re.compile(r"^/derivatives/api/v3/tickers$"),
    re.compile(r"^/derivatives/api/v3/orderbook$"),
    re.compile(r"^/derivatives/api/v3/historical-funding-rates$"),
    re.compile(r"^/derivatives/api/v3/feeschedules$"),  # public; /feeschedules/volumes is private
    re.compile(r"^/api/charts/v1/(trade|mark|spot)/[A-Z0-9_]{3,30}/(" + "|".join(CHART_INTERVALS) + r")$"),
)
ALLOWED_PARAMS = {"symbol", "from", "to"}


class PublicEndpointError(ValueError):
    """A request outside the public allowlist, or a failed public request."""


@dataclass(frozen=True)
class Response:
    url: str
    status: int
    body: bytes
    sha256: str
    retrieved_utc: str


Transport = Callable[[str, float], tuple[int, bytes]]


def urllib_transport(url: str, timeout: float) -> tuple[int, bytes]:
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def check_path(path: str) -> None:
    if not any(p.match(path) for p in ALLOWED_PATHS):
        raise PublicEndpointError(f"path not on the public allowlist: {path!r}")


class PublicClient:
    def __init__(self, transport: Transport | None = None, min_interval_s: float = 0.5, timeout_s: float = 30.0,
                 monotonic: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
                 utcnow: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self._transport = transport or urllib_transport
        self._min_interval = float(min_interval_s)
        self._timeout = float(timeout_s)
        self._monotonic, self._sleep, self._utcnow = monotonic, sleep, utcnow
        self._last: float | None = None
        self.requests = 0

    def build_url(self, path: str, params: dict | None = None) -> str:
        check_path(path)
        params = dict(params or {})
        bad = set(params) - ALLOWED_PARAMS
        if bad:
            raise PublicEndpointError(f"query parameters not allowed: {sorted(bad)}")
        q = urllib.parse.urlencode(sorted((k, str(v)) for k, v in params.items()))
        return HOST + path + ("?" + q if q else "")

    def get(self, path: str, params: dict | None = None) -> Response:
        url = self.build_url(path, params)
        if self._last is not None:
            wait = self._min_interval - (self._monotonic() - self._last)
            if wait > 0:
                self._sleep(wait)
        retrieved = self._utcnow().isoformat(timespec="seconds").replace("+00:00", "Z")
        status, body = self._transport(url, self._timeout)
        self._last = self._monotonic()
        self.requests += 1
        if status != 200:
            raise PublicEndpointError(f"HTTP {status} for {url}: {body[:200]!r}")
        return Response(url, status, body, hashlib.sha256(body).hexdigest(), retrieved)
