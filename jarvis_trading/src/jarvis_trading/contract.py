"""Validation of ``trading_status/v1`` department documents (read-only consumer side)."""
from __future__ import annotations

from datetime import datetime, timezone

SCHEMA = "trading_status/v1"
DEPARTMENTS = {"nasdaq": "AI NASDAQ TRADER", "kraken": "KRAKEN PERPETUALS"}
REQUIRED = ("schema", "department", "name", "generated_utc", "mode", "engine", "emergency_stop", "workers",
            "data", "research")
STALE_HOURS = 26.0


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


def worker_summary(doc: dict) -> dict:
    ws = doc.get("workers") or []
    counts: dict[str, int] = {}
    for w in ws:
        counts[w.get("health", "UNKNOWN")] = counts.get(w.get("health", "UNKNOWN"), 0) + 1
    return {"total": len(ws), "by_health": counts, "resident_processes": sum(1 for w in ws if w.get("resident") is True),
            "note": doc.get("workers_note") or (ws[0].get("note") if ws else "no workers reported")}
