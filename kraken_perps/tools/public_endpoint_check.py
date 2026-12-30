"""Read-only check of Kraken Futures PUBLIC endpoints (no keys, no account, GET only).

Usage: python -I public_endpoint_check.py <empty output dir>. Writes raw bodies and probe_log.json there.
The output is market data: keep it out of git.
"""
import hashlib, json, sys, time, urllib.request, urllib.error
from datetime import datetime, timezone
out = sys.argv[1]
B = "https://futures.kraken.com"
T = [("instruments", "/derivatives/api/v3/instruments"),
     ("instruments_status", "/derivatives/api/v3/instruments/status"),
     ("tickers", "/derivatives/api/v3/tickers"),
     ("orderbook_PF_XBTUSD", "/derivatives/api/v3/orderbook?symbol=PF_XBTUSD"),
     ("funding_hyphen_PF_XBTUSD", "/derivatives/api/v3/historical-funding-rates?symbol=PF_XBTUSD"),
     ("funding_nohyphen_PF_XBTUSD", "/derivatives/api/v3/historicalfundingrates?symbol=PF_XBTUSD"),
     ("funding_v4_PF_XBTUSD", "/derivatives/api/v4/historicalfundingrates?symbol=PF_XBTUSD"),
     ("charts_root", "/api/charts/v1/"),
     ("charts_trade_PF_XBTUSD_1m", "/api/charts/v1/trade/PF_XBTUSD/1m"),
     ("charts_trade_PF_XBTUSD_1h", "/api/charts/v1/trade/PF_XBTUSD/1h"),
     ("charts_mark_PF_XBTUSD_1h", "/api/charts/v1/mark/PF_XBTUSD/1h"),
     ("history_executions_PF_XBTUSD", "/api/history/v2/market/PF_XBTUSD/executions")]
log = []
for name, path in T:
    t0 = time.time(); rec = {"name": name, "url": B + path, "retrieved_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    try:
        req = urllib.request.Request(B + path, headers={"User-Agent": "research-feasibility-check/1.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read(); rec["status"] = r.status
            rec["headers"] = {k: v for k, v in r.headers.items() if k.lower() in ("content-type", "date", "x-ratelimit-limit", "x-ratelimit-remaining", "retry-after")}
    except urllib.error.HTTPError as e:
        body = e.read(); rec["status"] = e.code
    except Exception as e:
        body = b""; rec["status"] = None; rec["error"] = f"{type(e).__name__}: {e}"[:200]
    rec["ms"] = int((time.time() - t0) * 1000); rec["bytes"] = len(body); rec["sha256"] = hashlib.sha256(body).hexdigest()
    with open(f"{out}/{name}.body", "wb") as fh: fh.write(body)
    try:
        j = json.loads(body); rec["json"] = True
        rec["top_keys"] = sorted(j)[:15] if isinstance(j, dict) else f"list[{len(j)}]"
        if isinstance(j, dict) and "result" in j: rec["result"] = j["result"]
        if isinstance(j, dict) and "error" in j: rec["api_error"] = str(j["error"])[:120]
    except Exception:
        rec["json"] = False; rec["head"] = body[:120].decode("utf-8", "replace")
    log.append(rec); time.sleep(0.5)
json.dump(log, open(f"{out}/probe_log.json", "w"), indent=1)
for r in log:
    print(f'{r["name"]:30} {r["status"]} {r["bytes"]:>8}B {r["ms"]:>5}ms json={r["json"]} {r.get("result","")} {r.get("api_error","")} {r.get("error","")} {r.get("top_keys","") if r["json"] else r.get("head","")[:60]!r}')
