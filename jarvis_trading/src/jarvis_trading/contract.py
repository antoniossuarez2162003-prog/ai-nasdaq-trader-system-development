"""Validation of ``trading_status/v1`` department documents (read-only consumer side)."""
from __future__ import annotations

from datetime import datetime, timezone

SCHEMA = "trading_status/v1"
DEPARTMENTS = {"nasdaq": "AI NASDAQ TRADER", "kraken": "KRAKEN PERPETUALS"}
REQUIRED = ("schema", "department", "name", "generated_utc", "mode", "engine", "emergency_stop", "workers",
            "data", "research")
STALE_HOURS = 26.0
DATA_STALE_HOURS = 48.0          # same limit as the Kraken daily job (DAILY_MAX_DATA_AGE_H)


class ContractError(ValueError):
    pass


def problems(doc: dict) -> list[str]:
    out = [f"missing field: {k}" for k in REQUIRED if k not in doc]
    if out:
        return out
    if doc["schema"] != SCHEMA:
        out.append(f"schema {doc['schema']!r} != {SCHEMA}")
    if doc["department"] not in DEPARTMENTS:
        out.append(f"unknown department {doc['department']!r}")
    if not isinstance(doc["engine"], dict) or doc["engine"].get("simulation_only") is not True:
        out.append("engine.simulation_only must be true (live trading is prohibited)")
    if not any(w in str(doc["mode"]).upper() for w in ("SIMULATION", "RESEARCH")):
        out.append("mode must state SIMULATION or RESEARCH")
    if not isinstance(doc["workers"], list):
        out.append("workers must be a list")
    if not isinstance(doc["data"], dict) or not doc["data"].get("kind"):
        out.append("data.kind must label the data (real or simulated)")
    try:
        t = datetime.fromisoformat(doc["generated_utc"])
        if t.tzinfo is None:
            out.append("generated_utc must carry a timezone")
    except (TypeError, ValueError):
        out.append("generated_utc is not ISO 8601")
    return out


def validate(doc: dict) -> dict:
    p = problems(doc)
    if p:
        raise ContractError("; ".join(p))
    return doc


def age_hours(doc: dict, now: datetime | None = None) -> float:
    now = now or datetime.now(timezone.utc)
    return (now - datetime.fromisoformat(doc["generated_utc"])).total_seconds() / 3600


ONLINE = ("ONLINE_IDLE", "ONLINE_BUSY")
FAILED = ("UNHEALTHY", "CRASHED")


def worker_summary(doc: dict) -> dict:
    """Counts by reported health. A worker counts as online only if its department reported ONLINE_*; a module
    existing, or a worker being registered, is not enough."""
    ws = doc.get("workers") or []
    counts: dict[str, int] = {}
    for w in ws:
        counts[w.get("health", "UNKNOWN")] = counts.get(w.get("health", "UNKNOWN"), 0) + 1
    return {"total": len(ws), "by_health": counts, "resident_processes": sum(1 for w in ws if w.get("resident") is True),
            "online": sum(counts.get(h, 0) for h in ONLINE), "failed": sum(counts.get(h, 0) for h in FAILED),
            "note": doc.get("workers_note") or (ws[0].get("note") if ws else "no workers reported")}


def department_health(doc: dict, now: datetime | None = None) -> tuple[str, list[str]]:
    """(level, reasons) from the document alone: critical, warning or good."""
    crit, warn = [], []
    if (doc.get("emergency_stop") or {}).get("engaged") is True:
        crit.append("emergency stop engaged")
    p = problems(doc)
    if p:
        crit.append("contract: " + "; ".join(p))
    ws = worker_summary(doc)
    if ws["failed"]:
        crit.append(f"{ws['failed']} worker(s) unhealthy or crashed")
    if not p and age_hours(doc, now) > STALE_HOURS:
        warn.append("status older than 26 h")
    t = doc.get("tasks") or {}
    if t.get("failed_assignments"):
        warn.append(f"{len(t['failed_assignments'])} failed or blocked assignment(s)")
    if t.get("rejected_reviews"):
        warn.append(f"{len(t['rejected_reviews'])} rejected review(s)")
    lj = doc.get("last_job") or {}
    if lj and lj.get("exit_code") not in (0, None):
        warn.append(f"last job exit {lj.get('exit_code')}" + (f": {lj['error']}" if lj.get("error") else ""))
    cyc = doc.get("research_cycle") or {}
    if cyc and cyc.get("status") != "COMPLETED":
        warn.append(f"last research cycle {cyc.get('status')}")
    for sym, v in ((doc.get("data") or {}).get("symbols") or {}).items():
        age = (v or {}).get("data_age_hours")
        if age is not None and age > DATA_STALE_HOURS:
            warn.append(f"{sym} market data {age:.1f} h old (limit {DATA_STALE_HOURS:.0f} h)")
    for i in (doc.get("data") or {}).get("issues") or []:
        warn.append(str(i))
    if crit:
        return "critical", crit + warn
    return ("warning", warn) if warn else ("good", ["no problems reported"])
