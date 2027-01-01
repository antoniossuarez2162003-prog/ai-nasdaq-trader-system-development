"""Emergency stop and prohibited actions for the HQ.

The stop is engaged when ANY of these holds: the HQ stop file exists, a department stop file exists, or the shared
JARVIS emergency stop is engaged. ``jarvis.db`` is opened read-only (``mode=ro``); if it is configured but cannot be
read, the stop counts as engaged (fail closed). Engaging writes only the HQ file. Resetting is a manual owner action
(delete the file) and is deliberately not a function any worker or agent could call.

Live trading does not exist in this system. ``prohibit`` raises for every action in ``PROHIBITED``, with or without
an approval; there is no code path that places, edits or cancels an exchange or broker order.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

PROHIBITED = {
    "live_order": "live orders are prohibited; research and paper simulation only",
    "broker_connection": "no broker or exchange execution may be connected",
    "exchange_credentials": "exchange trading credentials may not be stored or used",
    "unlock_live_execution": "live execution cannot be unlocked by the HQ",
    "bypass_risk_engine": "deterministic risk controls cannot be bypassed",
    "unrestricted_dispatch": "unrestricted automatic dispatch is not available",
}


class ProhibitedAction(PermissionError):
    pass


def prohibit(action: str, **_ignored) -> None:
    """Always raises for a prohibited action. Approvals do not change this."""
    raise ProhibitedAction(PROHIBITED.get(action, f"{action}: not a permitted HQ action"))


def create_live_order(*_args, **_kwargs):
    """The only 'order' entry point in the HQ. It exists so that tests can prove it always refuses."""
    prohibit("live_order")


class EmergencyStop:
    def __init__(self, state_dir: Path, jarvis_db: Path | None = None, department_stop_files: tuple = ()):
        self.file = Path(state_dir) / "EMERGENCY_STOP.json"
        self.jarvis_db = Path(jarvis_db) if jarvis_db else None
        self.department_files = tuple(Path(p) for p in department_stop_files)

    def engage(self, actor: str, reason: str) -> None:
        if not reason.strip():
            raise ValueError("a reason is required")
        self.file.parent.mkdir(parents=True, exist_ok=True)
        if not self.file.exists():
            self.file.write_text(json.dumps({"engaged_by": actor, "reason": reason,
                                             "at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}))

    def jarvis_state(self) -> dict:
        if self.jarvis_db is None:
            return {"configured": False}
        try:
            con = sqlite3.connect(f"file:{self.jarvis_db.as_posix()}?mode=ro", uri=True, timeout=5)
            try:
                row = con.execute("SELECT engaged, reason, changed_at FROM emergency_stop").fetchone()
            finally:
                con.close()
        except sqlite3.Error as e:
            return {"configured": True, "readable": False, "engaged": True, "reason": f"unreadable: {e}"}
        if row is None:
            return {"configured": True, "readable": True, "engaged": True, "reason": "no emergency_stop row"}
        return {"configured": True, "readable": True, "engaged": bool(row[0]), "reason": row[1], "changed_at": row[2]}

    def status(self) -> dict:
        local = json.loads(self.file.read_text()) if self.file.exists() else None
        depts = [p.name for p in self.department_files if p.exists()]
        j = self.jarvis_state()
        return {"engaged": bool(local) or bool(depts) or bool(j.get("engaged")), "hq_stop": local,
                "department_stops": depts, "jarvis": j}

    def is_engaged(self) -> bool:
        return self.status()["engaged"]
