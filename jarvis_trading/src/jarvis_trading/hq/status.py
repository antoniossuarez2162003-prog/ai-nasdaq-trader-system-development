"""``hq_status/v1``: the Research HQ's state for the Command Centre, built only from the HQ store, the emergency stop
and (read-only) the departments' own status files. A worker whose recorded status is live but whose heartbeat is
older than ``hb_timeout`` is reported as ERROR ("heartbeat lost"), never as online.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .collab import AGENTS, integration
from .safety import EmergencyStop
from .store import LIVE, HQStore

SCHEMA = "hq_status/v1"


def _iso(t):
    return None if t is None else datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds")


def _task_row(t: dict, now: float) -> dict:
    return {"id": t["id"], "type": t["type"], "department": t["department"], "state": t["state"],
            "owner": t["owner"], "reviewer": t["reviewer"], "priority": t["priority"], "attempts": t["attempts"],
            "max_attempts": t["max_attempts"], "created_utc": _iso(t["created"]), "started_utc": _iso(t["started_at"]),
            "finished_utc": _iso(t["finished_at"]),
            "duration_s": None if not t["started_at"] else round((t["finished_at"] or now) - t["started_at"], 1),
            "error": t["error"], "review": t["review"], "output_ref": t["output_ref"], "output_sha256": t["output_sha"],
            "cycle": t["cycle_id"], "inputs": t["inputs"], "lease_extensions": t["lease_extensions"]}


def build(store: HQStore, estop: EmergencyStop, hb_timeout: float, cfg: dict | None = None,
          now: float | None = None) -> dict:
    cfg = cfg or {}
    now = store.clock() if now is None else now
    reg = []
    for w in store.workers():
        st, note = w["status"], w["note"]
        if w["kind"] == "process" and st in LIVE and (w["last_heartbeat"] or 0) < now - hb_timeout:
            st, note = "ERROR", "heartbeat lost (not yet recovered by the supervisor)"
        h = json.loads(w["health_json"]) if w["health_json"] else None
        cur = store.task(w["current_task"]) if w["current_task"] else None
        reg.append({"name": w["name"], "department": w["department"], "role": w["role"], "kind": w["kind"],
                    "source": w["source"], "status": st, "online": st in LIVE, "last_heartbeat_utc":
                    _iso(w["last_heartbeat"]), "current_task": cur and {"id": cur["id"], "type": cur["type"]},
                    "task_started_utc": _iso(w["task_started"]),
                    "task_duration_s": None if not w["task_started"] or st not in LIVE else round(now - w["task_started"],
                                                                                                 1),
                    "last_success_task": w["last_success_task"], "last_success_utc": _iso(w["last_success_at"]),
                    "last_error": w["last_error"], "health_checks_passed": None if h is None else h.get("passed"),
                    "health_checks": None if h is None else h.get("checks"), "restarts": w["restarts"],
                    "recovery_status": w["recovery_status"], "started_utc": _iso(w["started"]),
                    "stopped_utc": _iso(w["stopped"]), "note": note})
    counts = store.counts()
    tasks = store.tasks()
    last_cycle = (store.cycles() or [None])[-1]
    cyc = None
    if last_cycle:
        ct = store.tasks("cycle_id=?", (last_cycle["id"],))
        cyc = {"id": last_cycle["id"], "status": last_cycle["status"], "started_utc": _iso(last_cycle["started"]),
               "finished_utc": _iso(last_cycle["finished"]), "summary": last_cycle["summary"],
               "tasks": [_task_row(t, now) for t in ct]}
    sched = {}
    for label, p in (cfg.get("scheduled_status") or {}).items():
        try:
            d = json.loads(Path(p).read_text(encoding="utf-8"))
            sched[label] = {"generated_utc": d.get("generated_utc"), "last_job": d.get("last_job")}
        except (OSError, ValueError) as e:
            sched[label] = {"error": f"unreadable: {type(e).__name__}"}
    esc = [m for m in store.messages() if m["kind"] == "escalation"]
    procs = [r for r in reg if r["kind"] == "process"]
    return {
        "schema": SCHEMA, "generated_utc": _iso(now), "mode": "RESEARCH AND PAPER SIMULATION ONLY - no live orders",
        "live_trading": "PROHIBITED",
        "registry": reg,
        "registry_summary": {
            "total": len(reg), "process_workers": len(procs), "mirrored": sum(r["kind"] == "mirror" for r in reg),
            "external_agents": sum(r["kind"] == "external" for r in reg),
            "online": sum(r["online"] for r in reg), "offline": sum(r["status"] == "OFFLINE" for r in reg),
            "busy": sum(r["status"] == "BUSY" for r in reg), "error": sum(r["status"] == "ERROR" for r in reg),
            "recovering": sum(r["status"] == "RECOVERING" for r in reg)},
        "tasks": {"counts": counts, "total": len(tasks),
                  "active": [_task_row(t, now) for t in tasks if t["state"] in ("ASSIGNED", "RUNNING")],
                  "pending_review": [_task_row(t, now) for t in tasks if t["state"] in ("COMPLETED", "UNDER_REVIEW")],
                  "failed_or_blocked": [_task_row(t, now) for t in tasks if t["state"] in ("FAILED", "BLOCKED",
                                                                                          "REJECTED")][-30:],
                  "recent": [_task_row(t, now) for t in tasks][-40:]},
        "last_cycle": cyc,
        "cycles": [{"id": c["id"], "status": c["status"], "started_utc": _iso(c["started"]),
                    "finished_utc": _iso(c["finished"])} for c in store.cycles()][-10:],
        "approvals": {"pending": [{k: a[k] for k in ("id", "action", "summary", "args_sha", "requested_by")} |
                                  {"created_utc": _iso(a["created"])} for a in store.approvals("PENDING")],
                      "decided": [{k: a[k] for k in ("id", "action", "state", "decided_by")} |
                                  {"decided_utc": _iso(a["decided_at"])} for a in store.approvals()
                                  if a["state"] != "PENDING"][-20:]},
        "ai_collaboration": {"integrations": [integration(a, cfg.get("ai")) for a in AGENTS],
                             "tasks": [_task_row(t, now) for t in tasks if t["type"].startswith("ai.")][-20:]},
        "supervisor": next((r for r in reg if r["name"] == "hq-supervisor"), None),
        "scheduled_runs": sched,
        "emergency_stop": estop.status(),
        "escalations": [{"at_utc": _iso(m["at"]), **m["body"]} for m in esc][-20:],
        "messages_total": len(store.messages()),
        "store_integrity": store.integrity(),
        "resident": False,
        "resident_note": "HQ workers run only while a daily cycle or manual run is active; none is a resident service",
    }
