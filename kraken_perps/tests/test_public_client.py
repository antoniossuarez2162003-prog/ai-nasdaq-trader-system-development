import pytest

from kraken_perps.public_client import PublicClient, PublicEndpointError


class FakeTransport:
    def __init__(self, status=200, body=b'{"result":"success"}'):
        self.calls, self.status, self.body = [], status, body

    def __call__(self, url, timeout):
        self.calls.append(url)
        return self.status, self.body


@pytest.mark.parametrize("path", [
    "/derivatives/api/v3/instruments", "/derivatives/api/v3/instruments/status", "/derivatives/api/v3/tickers",
    "/derivatives/api/v3/orderbook", "/derivatives/api/v3/historical-funding-rates", "/derivatives/api/v3/feeschedules",
    "/api/charts/v1/trade/PF_XBTUSD/1h", "/api/charts/v1/mark/PF_ETHUSD/1m"])
def test_public_paths_allowed(path):
    t = FakeTransport()
    PublicClient(transport=t, min_interval_s=0).get(path)
    assert t.calls[0].startswith("https://futures.kraken.com" + path)


@pytest.mark.parametrize("path", [
    "/derivatives/api/v3/sendorder", "/derivatives/api/v3/accounts", "/derivatives/api/v3/openpositions",
    "/derivatives/api/v3/cancelallorders", "/derivatives/api/v3/instruments?x=1", "https://evil.example/x",
    "/derivatives/api/v3/instruments/../sendorder", "/api/charts/v1/trade/PF_XBTUSD/2h",
    "/derivatives/api/v3/historicalfundingrates", "/derivatives/api/v3/feeschedules/volumes"])
def test_everything_else_refused_before_any_request(path):
    t = FakeTransport()
    with pytest.raises(PublicEndpointError):
        PublicClient(transport=t, min_interval_s=0).get(path)
    assert t.calls == []


def test_unknown_query_params_refused():
    t = FakeTransport()
    with pytest.raises(PublicEndpointError):
        PublicClient(transport=t).get("/derivatives/api/v3/tickers", {"apiKey": "x"})
    assert t.calls == []


def test_non_200_raises():
    with pytest.raises(PublicEndpointError):
        PublicClient(transport=FakeTransport(status=429, body=b"slow down"), min_interval_s=0).get(
            "/derivatives/api/v3/tickers")


def test_requests_are_spaced():
    now, slept = [100.0], []
    c = PublicClient(transport=FakeTransport(), min_interval_s=0.5, monotonic=lambda: now[0],
                     sleep=lambda s: slept.append(s))
    c.get("/derivatives/api/v3/tickers")
    now[0] += 0.1
    c.get("/derivatives/api/v3/tickers")
    assert slept == [pytest.approx(0.4)]


def test_response_is_hashed():
    import hashlib
    r = PublicClient(transport=FakeTransport(body=b"abc"), min_interval_s=0).get("/derivatives/api/v3/tickers")
    assert r.sha256 == hashlib.sha256(b"abc").hexdigest() and r.body == b"abc"
