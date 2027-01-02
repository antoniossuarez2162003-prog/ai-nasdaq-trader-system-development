"""Research HQ owner command line.

  hq.py --config C status                          print the registry, task counts, approvals, emergency stop
  hq.py --config C approvals                       list approval requests
  hq.py --config C request ACTION SUMMARY --args JSON   add an approval request (sensitive categories only)
  hq.py --config C decide ID APPROVED|DENIED --confirm SHA12 [--note TEXT]   owner decision (must repeat the hash)
  hq.py --config C estop-engage --reason TEXT      engage the HQ emergency stop (reset: delete the file by hand)
  hq.py --config C ai-prepare AGENT KIND TITLE --instructions TEXT [--ref R ...]
  hq.py --config C ai-submit TASK AGENT FILE       record a relayed response (refused without its TASK-ID line)
  hq.py --config C ai-review TASK REVIEWER APPROVED|REJECTED --reason TEXT [--reason ...]
  hq.py --config C trace TASK                      full history of one task: events and messages

Decisions are recorded for the actor "owner" only; there is no way for a worker or an AI agent to decide.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from jarvis_trading.hq import collab  # noqa: E402
from jarvis_trading.hq.departments import load_config  # noqa: E402
from jarvis_trading.hq.runtime import Timing  # noqa: E402
from jarvis_trading.hq.status import build  # noqa: E402
from jarvis_trading.hq.store import OWNER, HQStore  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hq_worker import estop_from  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True, type=Path)
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("status")
    sp.add_parser("approvals")
    sp.add_parser("render", help="rewrite hq_status.json and the Command Centre page from the store (keeps last_job)")
    r = sp.add_parser("request")
    r.add_argument("action")
    r.add_argument("summary")
    r.add_argument("--args", default="{}")
    r.add_argument("--by", default=OWNER, help="who files the request (recorded; only the owner can decide)")
    d = sp.add_parser("decide")
    d.add_argument("id")
    d.add_argument("decision", choices=("APPROVED", "DENIED"))
    d.add_argument("--confirm", required=True)
    d.add_argument("--note", default="")
    e = sp.add_parser("estop-engage")
    e.add_argument("--reason", required=True)
    p = sp.add_parser("ai-prepare")
    p.add_argument("agent", choices=sorted(collab.AGENTS))
    p.add_argument("kind", choices=collab.KINDS)
    p.add_argument("title")
    p.add_argument("--instructions", required=True)
    p.add_argument("--ref", action="append", default=[])
    s = sp.add_parser("ai-submit")
    s.add_argument("task")
    s.add_argument("agent")
    s.add_argument("file", type=Path)
    v = sp.add_parser("ai-review")
    v.add_argument("task")
    v.add_argument("reviewer")
    v.add_argument("verdict", choices=("APPROVED", "REJECTED"))
    v.add_argument("--reason", action="append", required=True)
    t = sp.add_parser("trace")
    t.add_argument("task")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    state = Path(cfg["state_dir"])
    store = HQStore(state / "hq.db")
    out = state / "ai_outbox"
    inbox = state / "ai_inbox"
    if a.cmd == "status":
        doc = build(store, estop_from(cfg), Timing(**cfg.get("timing", {})).hb_timeout, cfg)
        print(json.dumps({"registry_summary": doc["registry_summary"], "tasks": doc["tasks"]["counts"],
                          "approvals_pending": doc["approvals"]["pending"], "emergency_stop": doc["emergency_stop"],
                          "workers": {w["name"]: w["status"] for w in doc["registry"]}}, indent=1))
    elif a.cmd == "render":
        from hq_daily import publish_status
        old = Path(cfg["status_out"])
        last = json.loads(old.read_text(encoding="utf-8")).get("last_job") if old.exists() else None
        doc, page = publish_status(store, estop_from(cfg), Timing(**cfg.get("timing", {})).hb_timeout, cfg, last)
        print(json.dumps({"status_out": cfg["status_out"], "page": page,
                          "approvals_pending": doc["approvals"]["pending"]}, indent=1))
    elif a.cmd == "approvals":
        print(json.dumps(store.approvals(), indent=1, default=str))
    elif a.cmd == "request":
        print(store.request_approval(a.action, a.summary, json.loads(a.args), a.by))
    elif a.cmd == "decide":
        store.decide(a.id, a.decision, OWNER, a.confirm, a.note)
        print(a.id, a.decision)
    elif a.cmd == "estop-engage":
        estop_from(cfg).engage(OWNER, a.reason)
        print("emergency stop engaged")
    elif a.cmd == "ai-prepare":
        collab.register_agents(store)
        print(collab.prepare(store, out, a.agent, a.kind, a.title, a.instructions, a.ref))
    elif a.cmd == "ai-submit":
        print(collab.submit(store, inbox, a.task, a.agent, a.file.read_text(encoding="utf-8")))
    elif a.cmd == "ai-review":
        print(collab.review(store, out, a.task, a.reviewer, a.verdict, a.reason))
    elif a.cmd == "trace":
        print(collab.as_json(collab.trace(store, a.task)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
