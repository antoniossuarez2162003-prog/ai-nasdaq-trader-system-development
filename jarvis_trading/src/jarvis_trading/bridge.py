"""One-way bridge: mirror department status reports into a JARVIS ``TaskStore`` (no second orchestrator).

Each mirrored report becomes one JARVIS task of type ``trading.status_report`` under objective
``trading:<department>``. The bridge drives it ``pending -> ready -> running -> succeeded`` itself, so no JARVIS
worker can claim it. It never claims, changes or cancels any task it did not create. It never dispatches work.
The store is passed in (duck-typed against ``jarvis.core.task_store.TaskStore``), so this module imports nothing
from JARVIS or from either department.

Pointing it at the live ``jarvis.db`` is NOT done by any tool in this repository. That needs owner approval
(``JARVIS_TRADING_AUTONOMY_POLICY.md``). Tests use ``TaskStore(":memory:")`` and a fake store.
"""
from __future__ import annotations

import hashlib
import json

from .contract import validate, worker_summary

TASK_TYPE = "trading.status_report"
AGENT = "trading-bridge"
TITLE_PREFIX = "trading-report:"


def _sha(doc: dict) -> str:
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def summary(doc: dict) -> dict:
    est = doc.get("emergency_stop") or {}
    research = [{"study_id": r.get("study_id"), "verdicts": r.get("verdicts")} for r in doc.get("research") or []]
    paper = doc.get("paper")
    return {"department": doc["department"], "generated_utc": doc["generated_utc"], "mode": doc["mode"],
            "status_sha256": _sha(doc), "emergency_stop_engaged": est.get("engaged"),
            "workers": worker_summary(doc), "tasks": (doc.get("tasks") or {}).get("counts"),
            "data_kind": doc["data"]["kind"], "research": research,
            "paper": None if not paper else [{"id": b.get("id"), "equity": b.get("equity"), "killed": b.get("killed"),
                                              "kind": "SIMULATED"} for b in paper],
            "advisory_only": True}


class JarvisTaskBridge:
    def __init__(self, store):
        self.store = store

    def _key(self, doc: dict) -> str:
        return f"{TITLE_PREFIX}{doc['department']}:{doc['generated_utc']}:{_sha(doc)[:16]}"

    def find(self, doc: dict) -> str | None:
        key = self._key(doc)
        for t in self.store.list_tasks(objective_id=f"trading:{doc['department']}", limit=5000):
            if t.get("title") == key:
                return t["id"]
        return None

    def report(self, doc: dict) -> tuple[str, bool]:
        """Mirror one status document. Returns (task id, created). A repeat of the same document is a no-op."""
        validate(doc)
        existing = self.find(doc)
        if existing:
            return existing, False
        tid = self.store.create_task(TASK_TYPE, summary(doc), priority=900, max_attempts=1,
                                     objective_id=f"trading:{doc['department']}", assigned_agent=AGENT,
                                     title=self._key(doc))
        # A JARVIS scheduler may promote pending -> ready on its own; tolerate that, but never take over a task
        # that something else has claimed.
        if self.store.get_task(tid)["status"] == "pending":
            self.store.transition(tid, "ready", reason="trading bridge: report recorded")
        cur = self.store.get_task(tid)
        if cur["status"] != "ready" or cur.get("claimed_by"):
            raise RuntimeError(f"bridge task {tid} was taken over (status {cur['status']}); not touching it")
        self.store.transition(tid, "running", reason="trading bridge: recording")
        self.store.finish(tid, result={"mirrored": True, "status_sha256": _sha(doc), "orders_placed": 0})
        return tid, True

    def history(self, department: str) -> list[dict]:
        return [t for t in self.store.list_tasks(objective_id=f"trading:{department}", limit=5000)
                if str(t.get("title", "")).startswith(TITLE_PREFIX)]
