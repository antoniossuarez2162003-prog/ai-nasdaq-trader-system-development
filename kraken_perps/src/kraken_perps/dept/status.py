"""Department status contract (``trading_status/v1``) read by the shared JARVIS Trading Command Centre.

Everything in it is read from the ledger, the capture tree, paper snapshots and published reports. Nothing is
estimated. Fields that cannot be determined are null, with a reason.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from . import risk as risk_mod

SCHEMA = "trading_status/v1"


def _latest_result(ledger, task_type):
    done = [t for t in ledger.tasks() if t["task_type"] == task_type and t["state"] == "APPROVED"]
    return (done[-1]["result"], done[-1]["updated_at"]) if done else (None, None)


def capture_history(data_root: Path, mirror_root: Path | None = None) -> dict:
    days = sorted(p.parent.name for p in Path(data_root).glob("*/DONE.json"))
    mirrored = sorted(p.parent.name for p in Path(mirror_root).glob("*/MIRROR_VERIFIED.json")) \
        if mirror_root and Path(mirror_root).exists() else None
    return {"days_captured": len(days), "first_day": days[0] if days else None, "last_day": days[-1] if days else None,
            "days": days[-30:], "usb_verified_days": None if mirrored is None else len(mirrored),
            "usb_note": None if mirrored is not None else "USB mirror not reachable from this run"}


def build_status(dept, data_root: Path, mirror_root: Path | None = None) -> dict:
    led = dept.ledger
    now = datetime.fromtimestamp(dept.clock(), timezone.utc)
    data, data_at = _latest_result(led, "validate_data")
    fund, fund_at = _latest_result(led, "monitor_funding")
    paper, paper_at = _latest_result(led, "paper_update")
    reports = []
    for f in sorted((dept.ctx.state_dir / "reports").glob("*_report.json")):
        r = json.loads(f.read_text())
        reports.append({"study_id": r["study_id"], "period": r["period"], "published_utc": r["published_utc"],
                        "verdicts": {k: v["verdict"] for k, v in r["tests"].items()},
                        "audit_passed": all(r["audit"].values()), "advanced": r["advanced_to_confirmation"]})
    tasks = led.tasks()
    counts = led.counts()
    est = dept.estop.status()
    return {
        "schema": SCHEMA, "department": "kraken", "name": "KRAKEN PERPETUALS",
        "generated_utc": now.isoformat(timespec="seconds"),
        "mode": "SIMULATION ONLY - public market data, simulated fills, no exchange account",
        "engine": {"package": "kraken_perps", "simulation_only": True},
        "emergency_stop": est,
        "risk": {"policy": {k: v for k, v in risk_mod.POLICY.__dict__.items()},
                 "policy_sha256": risk_mod.POLICY.sha256, "authoritative": "deterministic engine; AI cannot override"},
        "workers": dept.health(),
        "tasks": {"counts": counts, "running": counts["RUNNING"] + counts["ASSIGNED"],
                  "completed": counts["APPROVED"], "failed": counts["FAILED"] + counts["REJECTED"],
                  "blocked": counts["BLOCKED"], "pending_review": counts["UNDER_REVIEW"] + counts["COMPLETED"],
                  "recent": [{"type": t["task_type"], "state": t["state"], "key": t["idempotency_key"],
                              "reviewer": t["reviewer"], "error": (t["last_error"] or "")[:200]}
                             for t in tasks[-15:]]},
        "data": {"validated_at": data_at and datetime.fromtimestamp(data_at, timezone.utc).isoformat(timespec="seconds"),
                 "kind": "REAL public market data (Kraken Futures)",
                 "symbols": {s: {k: v[k] for k in ("candles", "last_close_utc", "candle_gaps", "funding_records",
                                                   "funding_last_utc", "data_age_hours")}
                             for s, v in (data or {}).get("symbols", {}).items()},
                 "issues": (data or {}).get("issues", [])},
        "capture": capture_history(data_root, mirror_root),
        "funding": None if fund is None else fund["symbols"],
        "paper": None if paper is None else [{k: b[k] for k in (
            "id", "label", "symbol", "start_utc", "last_bar_close_utc", "equity", "return_since_start", "max_drawdown",
            "position_qty", "fees", "funding", "killed", "kill_reason", "liquidations", "max_leverage_used",
            "equity_daily")} for b in paper["books"]],
        "research": reports,
        "audits": [{"study_id": r["study_id"], "passed": r["audit_passed"]} for r in reports],
    }
