"""Department process lock: at most one live process drives a department's ledger at a time.

The lock is an OS file lock (``fcntl.flock`` on POSIX, ``msvcrt.locking`` on Windows) on ``<state>/dept.lock``. The
operating system releases it when the holding process exits for any reason, including a crash or power loss, so a
successful ``acquire`` proves that no live process owns tasks left ASSIGNED or RUNNING. That is what makes orphan
recovery safe (no duplicate execution). No process is ever signalled or terminated to take the lock.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path


class DepartmentBusy(RuntimeError):
    """Another live process holds the department lock."""


class DeptLock:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.info_path = self.path.with_suffix(".json")
        self._fh = None

    @property
    def held(self) -> bool:
        return self._fh is not None

    def acquire(self) -> bool:
        if self._fh is not None:
            return True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, "a+b")
        try:
            if os.name == "nt":
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False
        self._fh = fh
        self.info_path.write_text(json.dumps({"pid": os.getpid(),
                                              "acquired_utc": datetime.now(timezone.utc).isoformat()}))
        return True

    def release(self) -> None:
        if self._fh is None:
            return
        try:
            if os.name == "nt":
                import msvcrt
                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        finally:
            self._fh.close()
            self._fh = None
