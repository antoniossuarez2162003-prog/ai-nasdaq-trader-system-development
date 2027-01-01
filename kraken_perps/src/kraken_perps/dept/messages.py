"""Kraken department message contract: which worker may send which structured JSON message to whom.

Every message goes through ``Ledger.send``, which calls ``validate`` before storing it. A message that breaks the
contract is refused with ``MessageRejected`` and never stored. Messages are append-only; processing state is kept
separately in receipts (``Ledger.ack``), so an interrupted worker can resume from its unprocessed inbox and a message
is never processed twice by the same worker.

Kinds (sender role -> recipient), with the body keys each must carry:

  task_assigned     supervisor -> the task's owner role          task_id, task_type
  review_requested  supervisor -> the task's reviewer role       task_id, task_type
  review_result     reviewer role -> supervisor                  task_id, approved
  work_request      any worker -> supervisor                     task_type, reason, chain
  work_result       supervisor -> requesting worker              task_id, state
  error_report      any worker -> supervisor                     task_id, error
  escalation        supervisor -> owner (the human)              task_id, state, reason
  note              any worker -> any worker or '*'              (free, informational only; never acted on)
"""
from __future__ import annotations

OWNER = "owner"           # the human; not a worker, can only receive
BROADCAST = "*"
MAX_CHAIN = 3             # a work request may pass through at most 3 roles (prevents request loops)

KINDS: dict[str, dict] = {
    "task_assigned": {"from": {"supervisor"}, "to": "task_owner", "required": ("task_id", "task_type")},
    "review_requested": {"from": {"supervisor"}, "to": "task_reviewer", "required": ("task_id", "task_type")},
    "review_result": {"from": {"audit", "supervisor"}, "to": {"supervisor"}, "required": ("task_id", "approved")},
    "work_request": {"from": None, "to": {"supervisor"}, "required": ("task_type", "reason", "chain")},
    "work_result": {"from": {"supervisor"}, "to": None, "required": ("task_id", "state")},
    "error_report": {"from": None, "to": {"supervisor"}, "required": ("task_id", "error")},
    "escalation": {"from": {"supervisor"}, "to": {OWNER}, "required": ("task_id", "state", "reason")},
    "note": {"from": None, "to": None, "required": ()},
}


class MessageRejected(ValueError):
    """A message that breaks the contract. It is not stored."""


def validate(kind: str, sender: str, sender_role: str, recipient: str, recipient_role: str | None, body,
             task: dict | None = None) -> None:
    spec = KINDS.get(kind)
    if spec is None:
        raise MessageRejected(f"unknown message kind {kind!r}")
    if not isinstance(body, dict):
        raise MessageRejected("message body must be a JSON object")
    if recipient == sender:
        raise MessageRejected("a worker cannot send a message to itself")
    if recipient == BROADCAST and kind != "note":
        raise MessageRejected("only informational notes may be broadcast")
    if recipient == OWNER and kind != "escalation":
        raise MessageRejected("only escalations go to the owner")
    if spec["from"] is not None and sender_role not in spec["from"]:
        raise MessageRejected(f"role {sender_role} may not send {kind}")
    missing = [k for k in spec["required"] if k not in body]
    if missing:
        raise MessageRejected(f"{kind} body is missing {missing}")
    to = spec["to"]
    if to == "task_owner" or to == "task_reviewer":
        if task is None:
            raise MessageRejected(f"{kind} must name an existing task")
        need = task["owner_role"] if to == "task_owner" else task["reviewer_role"]
        if recipient_role != need:
            raise MessageRejected(f"{kind} for {task['task_type']} must go to role {need}, not {recipient_role}")
    elif isinstance(to, set):
        target = recipient if recipient == OWNER else recipient_role
        if target not in to:
            raise MessageRejected(f"{kind} may not be sent to {recipient}")
    if kind == "work_request":
        chain = body["chain"]
        if not isinstance(chain, list) or len(chain) > MAX_CHAIN:
            raise MessageRejected(f"work_request chain must be a list of at most {MAX_CHAIN} roles")
        if len(set(chain)) != len(chain):
            raise MessageRejected("circular work request (a role appears twice in the chain)")
