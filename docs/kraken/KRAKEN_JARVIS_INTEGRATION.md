# Kraken Perpetuals: JARVIS Integration

| Integration | State | Evidence |
|---|---|---|
| Emergency stop read from JARVIS (`emergency_stop`, read-only) | **live** in the daily job | status: `jarvis.readable: true, engaged: false` |
| Status contract `trading_status/v1` | **live**: `C:\…\KRAKEN_PERPS\status\kraken_status.json`, written by `dept_daily.py` | contract-validated by `jarvis_trading` |
| Mirror into the JARVIS TaskStore (`jarvis_trading/bridge.py`) | **tested, not enabled** | PC self-test against the real `TaskStore(":memory:")`: 8/8 checks; `jarvis.db` SHA-256 unchanged (1aae3034…db7fc7). Owner decided on 2027-01-01 to keep it disabled. |
| Command Centre | **built**: `C:\…\JARVIS_TRADING\command_centre.html` (static) | `jarvis_trading/tools/build_command_centre.py` |
| JARVIS dashboard panel | **proposed only** | `jarvis_trading/proposals/JARVIS_DASHBOARD_PATCH.md` |
| Model collaboration | local Ollama only (llama3.2:3b, qwen3.5:4b installed). Notes are advisory; `as_approval` raises. | `jarvis_trading/advisors.py` |

JARVIS settings `auto_dispatch=false` and `claude_launch_enabled=false` were left unchanged. Nothing was written to
the JARVIS repository or database.
