"""Controlled ChatGPT and Claude collaboration through the HQ task store.

No AI service is connected. ChatGPT and Claude are registered as external agents with ``kind='external'`` and status
OFFLINE, and the note says "manual relay; no API integration configured". The workflow is a traceable relay:

1. ``prepare`` creates a task owned by the agent (state ASSIGNED) and writes an assignment packet to the outbox.
   The packet carries the task id and its SHA-256; a response must quote the task id.
2. The owner gives the packet to the agent and brings the answer back with ``submit``. It is refused if it does not
   quote the task id, comes from a different agent than the one assigned, or looks like it contains a secret (API key,
   private key, password). Accepted responses are stored with their SHA-256, and the task goes COMPLETED.
3. ``review`` records an independent review. The reviewer must be a different agent, or the owner, never the
   author. A rejection returns the task to its author for correction (revision + 1, with the review notes in a new
   packet) until ``max_revisions``; after that it stays REJECTED.

An API integration would need a key and a paid plan, which the €0 budget forbids; ``integration`` reports that
honestly instead of pretending a connection exists.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from .store import OWNER, HQStore, StoreError

AGENTS = {"chatgpt": "ChatGPT (OpenAI)", "claude": "Claude (Anthropic)"}
KINDS = ("research", "code_review", "finding", "recommendation")
SECRET_PATTERNS = [re.compile(p, re.I) for p in (
    r"sk-[A-Za-z0-9_\-]{16,}", r"AKIA[0-9A-Z]{16}", r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"\b(api[_-]?key|secret[_-]?key|password|passwd|bearer)\s*[:=]\s*\S{8,}", r"xox[abp]-[A-Za-z0-9\-]{10,}",
    r"ghp_[A-Za-z0-9]{20,}")]


class CollabError(StoreError):
    pass


def integration(agent: str, config: dict | None = None) -> dict:
    mode = ((config or {}).get(agent) or {}).get("mode", "manual")
    if mode != "manual":
        return {"agent": agent, "connected": False, "mode": mode,
                "note": "API integrations are not implemented: they need credentials and a paid plan (EUR 0 budget)"}
    return {"agent": agent, "connected": False, "mode": "manual",
            "note": "manual relay; no API integration configured"}


def register_agents(store: HQStore) -> None:
    for a, label in AGENTS.items():
        store.register(a, "ai_collab", "external_agent", kind="external", source="manual_relay", status="OFFLINE",
                       note=f"{label}: manual relay; no API integration configured")


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _packet(task: dict, notes: list[str] | None) -> str:
    p = task["payload"]
    lines = [f"# JARVIS assignment {task['id']}", "", f"TASK-ID: {task['id']}", f"Agent: {task['owner']}", f"Kind: {p['kind']}",
             f"Revision: {task['revision']}", f"Title: {p['title']}", "", "## Instructions", p["instructions"], ""]
    if p.get("context_refs"):
        lines += ["## Context (references only; no credentials are ever included)"] + \
                 [f"- {r}" for r in p["context_refs"]] + [""]
    if notes:
        lines += ["## Independent review asked for these corrections"] + [f"- {n}" for n in notes] + [""]
    lines += ["## Reply format", f"Start your reply with the line: TASK-ID: {task['id']}",
              "Do not include API keys, passwords or private credentials.", ""]
    return "\n".join(lines)


def prepare(store: HQStore, outbox: Path, agent: str, kind: str, title: str, instructions: str,
            context_refs: list[str] = (), parent_task: str | None = None, reviewer: str | None = None,
            max_revisions: int = 2, key: str | None = None) -> str:
    if agent not in AGENTS:
        raise CollabError(f"unknown agent {agent}")
    if kind not in KINDS:
        raise CollabError(f"kind must be one of {KINDS}")
    reviewer = reviewer or next(a for a in AGENTS if a != agent)
    if reviewer == agent:
        raise CollabError("an agent cannot be assigned to review its own work")
    payload = {"kind": kind, "title": title, "instructions": instructions, "context_refs": list(context_refs),
               "planned_reviewer": reviewer}
    tid = store.submit(f"ai.{kind}", "ai_collab", "external_agent", payload, key or f"ai:{agent}:{title}",
                       reviewer_role="external_agent", requested_by="hq-supervisor", parent_task=parent_task,
                       max_revisions=max_revisions, max_attempts=1, max_runtime_s=7 * 86400)
    t = store.task(tid)
    if t["state"] == "QUEUED":
        with store._tx() as con:
            store._move(con, tid, "ASSIGNED", "hq-supervisor", f"assignment for {agent} (manual relay)", owner=agent,
                        assigned_at=store.clock())
            con.execute("UPDATE tasks SET author=? WHERE id=?", (agent, tid))
    return _write_packet(store, outbox, tid)


def _write_packet(store, outbox, tid, notes=None) -> str:
    t = store.task(tid)
    text = _packet(t, notes).encode()
    outbox = Path(outbox)
    outbox.mkdir(parents=True, exist_ok=True)
    f = outbox / f"{tid}_r{t['revision']}.md"
    if not f.exists():
        f.write_bytes(text)
        store.send("hq-supervisor", t["owner"], "ai_assignment", {"task_id": tid, "packet_sha256": _sha(text),
                                                                  "revision": t["revision"]}, tid)
    return tid


def submit(store: HQStore, inbox: Path, task_id: str, agent: str, text: str) -> str:
    t = store.task(task_id)
    if t is None or not t["type"].startswith("ai."):
        raise CollabError(f"{task_id} is not an AI assignment")
    if t["owner"] != agent:
        raise CollabError(f"task {task_id} is assigned to {t['owner']}, not {agent}")
    if t["state"] != "ASSIGNED":
        raise CollabError(f"task {task_id} is {t['state']}; it is not waiting for a response")
    if f"TASK-ID: {task_id}" not in text:
        raise CollabError("the response does not quote its TASK-ID line; it cannot be traced to the task")
    for p in SECRET_PATTERNS:
        if p.search(text):
            raise CollabError("the response appears to contain a credential; it was refused and not stored")
    b = text.encode()
    inbox = Path(inbox)
    inbox.mkdir(parents=True, exist_ok=True)
    f = inbox / f"{task_id}_r{t['revision']}_{agent}.md"
    f.write_bytes(b)
    tok = store.start(task_id, agent, lease_s=7 * 86400)
    store.finish(task_id, agent, tok, "OK", result={"response_sha256": _sha(b), "via": "manual relay",
                                                     "revision": t["revision"]},
                 output_ref=str(f), output_sha=_sha(b))
    with store._tx() as con:
        store._send(con, agent, "hq-supervisor", "ai_submission", {"task_id": task_id, "response_sha256": _sha(b)},
                    task_id)
    return _sha(b)


def review(store: HQStore, outbox: Path, task_id: str, reviewer: str, verdict: str, reasons: list[str]) -> str:
    """Independent review by the other agent (relayed) or by the owner."""
    t = store.task(task_id)
    if reviewer == t["author"]:
        raise CollabError(f"{reviewer} wrote this response and cannot review it")
    if reviewer not in AGENTS and reviewer != OWNER:
        raise CollabError("the reviewer must be the other agent or the owner")
    if not reasons:
        raise CollabError("a review must give its reasons")
    if t["state"] == "COMPLETED":
        if reviewer == OWNER:
            with store._tx() as con:
                store._move(con, task_id, "UNDER_REVIEW", OWNER, "owner review", reviewer=OWNER)
        else:
            store.to_review(task_id, reviewer)
    t = store.task(task_id)
    if t["state"] != "UNDER_REVIEW" or t["reviewer"] != reviewer:
        raise CollabError(f"task {task_id} is not under review by {reviewer}")
    if reviewer == OWNER:
        with store._tx() as con:
            con.execute("UPDATE tasks SET claim_token='owner' WHERE id=?", (task_id,))
        tok = "owner"
    else:
        tok = store.start_review(task_id, reviewer, lease_s=7 * 86400)
    new = store.finish_review(task_id, reviewer, tok, verdict, reasons)
    if new == "ASSIGNED":
        _write_packet(store, outbox, task_id, reasons)
    return new


def trace(store: HQStore, task_id: str) -> dict:
    return {"task": {k: v for k, v in store.task(task_id).items() if not k.endswith("_json")},
            "events": store.events(task_id), "messages": store.messages(task_id)}


def as_json(o) -> str:
    return json.dumps(o, indent=1, default=str)
