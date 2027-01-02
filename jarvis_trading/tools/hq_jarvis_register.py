"""Register the Research HQ workers in the JARVIS agent registry (migration with rollback).

This is the "protected database change" of docs/architecture/JARVIS_PHASE_R_JARVIS_DB_MIGRATION_PLAN.md.

  plan      (default) print what would be written; writes nothing
  apply     back up the database, then create each agent through JARVIS's own AgentRegistry.create_agent (audited,
            probation, one read-only permission) and immediately suspend it (no effective JARVIS permissions)
  verify    check that every HQ agent exists, is suspended and has no effective permissions
  rollback  remove the HQ agents (only rows created by 'research-hq'), audited through JARVIS's AuditLog

Against the LIVE database (--live-db names it) apply and rollback refuse to run unless an owner approval of category
protected_database_change for exactly these arguments exists in the HQ store; it is consumed (one use). Copies can
be used freely for rehearsal. The HQ's own state never depends on this: hq.db remains the source of live status.

Usage: python hq_jarvis_register.py MODE --jarvis-src <JARVIS_V2/src> --db <jarvis.db> --live-db <live jarvis.db>
       --backup-dir <dir> [--hq-db <hq.db> --approval <id>]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from jarvis_trading.hq.store import HQStore  # noqa: E402

CREATED_BY = "research-hq"
PERMISSIONS = {"memory.read"}                 # explicit: an empty set would give the whole role ceiling in JARVIS
ROLE = "research"
AGENTS = [
    ("hq-ops", "jarvis_ops", "ops"), ("hq-auditor", "jarvis_ops", "auditor"),
    ("hq-supervisor", "jarvis_ops", "supervisor"), ("hq-kraken-gateway", "kraken", "kraken_gateway"),
    ("nasdaq-data", "nasdaq", "nasdaq_data"), ("nasdaq-research", "nasdaq", "nasdaq_research"),
    ("nasdaq-backtest", "nasdaq", "nasdaq_backtest"), ("nasdaq-review", "nasdaq", "nasdaq_review"),
    ("kraken-supervisor", "kraken", "supervisor"), ("kraken-market-data", "kraken", "market_data"),
    ("kraken-funding", "kraken", "funding"), ("kraken-strategy", "kraken", "strategy"),
    ("kraken-risk", "kraken", "risk"), ("kraken-backtest", "kraken", "backtest"), ("kraken-audit", "kraken", "audit"),
]


def approval_args(db: Path) -> dict:
    return {"tool": "hq_jarvis_register", "version": 1, "db": str(Path(db).resolve()), "role": ROLE,
            "permissions": sorted(PERMISSIONS), "agents": [a[0] for a in AGENTS], "then": "suspend"}


def sha(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def backup(db: Path, out_dir: Path, mode: str) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / f"jarvis_before_hq_{mode}_{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}_{uuid.uuid4().hex[:6]}.db"
    if dst.exists():
        raise SystemExit(f"{dst} exists; backups are never overwritten")
    src = sqlite3.connect(f"file:{Path(db).as_posix()}?mode=ro", uri=True)
    d = sqlite3.connect(dst)
    src.backup(d)                             # consistent snapshot even while JARVIS is running
    ok = d.execute("PRAGMA integrity_check").fetchone()[0]
    d.close()
    src.close()
    if ok != "ok":
        raise SystemExit(f"backup failed integrity_check: {ok}")
    rec = {"backup": str(dst), "sha256": sha(dst), "integrity_check": ok, "bytes": dst.stat().st_size}
    (dst.with_suffix(".json")).write_text(json.dumps(rec, indent=1))
    return rec


def registry(jarvis_src: Path, db: Path):
    sys.path.insert(0, str(jarvis_src))
    from jarvis.agents.registry import AgentRegistry, STATUSES  # noqa: F401
    from jarvis.governance.audit import AuditLog
    from jarvis.governance.owner_auth import OwnerAuthenticator
    audit = AuditLog(db)
    return AgentRegistry(db, audit, OwnerAuthenticator(db, audit)), audit


def require_approval(a, args: dict) -> None:
    if Path(a.db).resolve() != Path(a.live_db).resolve():
        return
    if not (a.hq_db and a.approval):
        raise SystemExit("REFUSED: this is the live JARVIS database; an owner approval (protected_database_change) "
                         "for exactly these arguments is required (--hq-db, --approval)")
    HQStore(a.hq_db).consume(a.approval, "protected_database_change", args, CREATED_BY)


def verify(db: Path) -> list[str]:
    """Read-only (mode=ro): every HQ agent exists, was created by the HQ and is suspended (JARVIS gives a suspended
    agent no effective permissions)."""
    con = sqlite3.connect(f"file:{Path(db).as_posix()}?mode=ro", uri=True)
    rows = {r[0]: r[1:] for r in con.execute("SELECT name, status, created_by, permissions_json FROM agents")}
    con.close()
    bad = []
    for name, dept, role in AGENTS:
        if name not in rows:
            bad.append(f"{name}: missing")
            continue
        status, by, perms = rows[name]
        if status != "suspended":
            bad.append(f"{name}: status {status} (must be suspended)")
        if by != CREATED_BY:
            bad.append(f"{name}: created by {by}")
        if set(json.loads(perms)) - PERMISSIONS:
            bad.append(f"{name}: permissions {perms}")
    return bad


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", nargs="?", default="plan", choices=("plan", "apply", "verify", "rollback"))
    ap.add_argument("--jarvis-src", required=True, type=Path)
    ap.add_argument("--db", required=True, type=Path)
    ap.add_argument("--live-db", required=True, type=Path)
    ap.add_argument("--backup-dir", type=Path)
    ap.add_argument("--hq-db", type=Path)
    ap.add_argument("--approval")
    a = ap.parse_args(argv)
    args = approval_args(a.db)
    if a.mode == "plan":
        print(json.dumps({"would_write": args, "args_sha256": hashlib.sha256(json.dumps(
            args, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
            "live": Path(a.db).resolve() == Path(a.live_db).resolve()}, indent=1))
        return 0
    if a.mode == "verify":
        bad = verify(a.db)
        print(json.dumps({"ok": not bad, "problems": bad}, indent=1))
        return 0 if not bad else 1
    if not a.backup_dir:
        raise SystemExit("--backup-dir is required for apply and rollback")
    require_approval(a, args)                 # before anything opens the database for writing
    rec = backup(a.db, a.backup_dir, a.mode)
    print("backup", json.dumps(rec))
    reg, audit = registry(a.jarvis_src, a.db)
    if a.mode == "apply":
        for name, dept, role in AGENTS:
            try:
                reg.get(name)
                print(f"{name}: already registered, left as is")
                continue
            except KeyError:
                pass
            reg.create_agent(name, ROLE, f"Research HQ {dept}/{role}: registry entry only. Runs in the Research HQ "
                                         f"(research and paper simulation); never acts through JARVIS.",
                             set(PERMISSIONS), created_by=CREATED_BY)
            reg.suspend(name, actor=CREATED_BY, reason="HQ registry entry: no JARVIS permissions")
            print(f"{name}: registered (probation) and suspended")
        bad = verify(a.db)
        print(json.dumps({"verify_ok": not bad, "problems": bad}))
        return 0 if not bad else 1
    # rollback
    con = sqlite3.connect(a.db, timeout=30)
    names = [n for n, _, _ in AGENTS]
    n = con.execute(f"DELETE FROM agents WHERE created_by=? AND name IN ({','.join('?' * len(names))})",
                    (CREATED_BY, *names)).rowcount
    con.commit()
    con.close()
    audit.append("agent_rollback", actor=CREATED_BY, removed=n, agents=names, backup=rec["backup"])
    print(f"rollback: removed {n} HQ agent rows (backup {rec['backup']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
