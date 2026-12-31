"""Department emergency stop.

Engaged when EITHER the department stop file exists OR the shared JARVIS emergency stop is engaged. The JARVIS
database is opened read-only (``mode=ro``); if a JARVIS database is configured but cannot be read, the stop counts
as engaged (fail closed). Engaging writes only the department file; resetting it is a manual owner action
(delete the file), deliberately not exposed as a function a worker could call.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


class EmergencyStop:
    def __init__(self, state_dir: Path, jarvis_db: Path | None = None):
        self.file = Path(state_dir) / "EMERGENCY_STOP.json"
        self.jarvis_db = Path(jarvis_db) if jarvis_db else None

    def engage(self, actor: str, reason: str) -> None:
        if not reason.strip():
            raise ValueError("a reason is required")
        self.file.parent.mkdir(parents=True, exist_ok=True)
        if not self.file.exists():
            self.file.write_text(json.dumps({"engaged_by": actor, "reason": reason,
                                             "at_utc": datetime.now(timezone.utc).isoformat()}))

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
        j = self.jarvis_state()
        return {"engaged": bool(local) or bool(j.get("engaged")), "department_stop": local, "jarvis": j}

    def is_engaged(self) -> bool:
        return self.status()["engaged"]
