# jarvis_trading (shared layer)

Shared JARVIS layer for the two trading departments. It imports neither department and places no orders.

| Module | Purpose |
|---|---|
| `contract.py` | validates `trading_status/v1` documents (simulation-only, labelled data, timezone) |
| `bridge.py` | one-way mirror of status reports into a JARVIS `TaskStore` (tested in memory; disabled for the live `jarvis.db` by owner decision 2027-01-01) |
| `advisors.py` | local Ollama advisory notes; loopback only; redacted prompts; never an approval |
| `dashboard.py` | static, responsive Command Centre page (Global / NASDAQ / Kraken) |

Tools:

```
python tools/build_command_centre.py --kraken <kraken_status.json> --nasdaq <nasdaq_status.json> --out command_centre.html
python tools/bridge_selftest_jarvis.py --jarvis-src <JARVIS_V2/src> --status <status.json> [--status ...]
python tools/advisory_note.py --status <status.json> --out note.json
```

Tests: `python -m pytest -q jarvis_trading/tests`
