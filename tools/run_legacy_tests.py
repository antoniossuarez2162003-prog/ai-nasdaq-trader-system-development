"""Run the ORIGINAL legacy test suites on read-only copies (Phase A baseline).

Originals are never executed in place: each suite is copied under
work/legacy_tests/<name>/ and run there with bytecode writing and the pytest
cache disabled. Before running, every copied .py file is screened for imports
that could reach a network or a broker; a hit aborts that suite.
"""
import ast
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(HERE)
WORK = os.path.join(HERE, "work", "legacy_tests")
OUT = os.path.join(HERE, "reports", "baseline")
RISKY = {"requests", "urllib", "urllib3", "http", "socket", "websocket", "websockets",
         "aiohttp", "ib_insync", "ibapi", "alpaca", "alpaca_trade_api", "ccxt",
         "tradovate", "ninjatrader", "smtplib", "ftplib", "paramiko", "yfinance"}

SUITES = [
    # name, source dir (relative to ROOT), copy mode, command (run inside copy)
    ("staging_dec03", "staging_dec03", "tree", ["-m", "unittest", "discover", "-s", "tests", "-v"]),
    ("staging_dec03_pytest", "staging_dec03", "tree", ["-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"]),
    ("nda_v2_repair", r"NDA_V2_STAGE1_EXTRACTED\nda_v2_repair", "tree", ["-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"]),
    ("root_test_liquidity", ".", "toplevel_py", ["test_liquidity.py"]),  # plain script with module-level asserts
    ("nda_audit_test_liquidity", "CLAUDE_NDA_AUDIT_UPLOAD", "toplevel_py", ["test_liquidity.py"]),  # plain script with module-level asserts
]


def copy_suite(src, dst, mode):
    if os.path.exists(dst):
        shutil.rmtree(dst)
    if mode == "tree":
        shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "*.pyc", ".venv", "venv"))
    else:  # only top-level .py files: avoids copying large data
        os.makedirs(dst)
        for f in os.listdir(src):
            if f.endswith(".py") and os.path.isfile(os.path.join(src, f)):
                shutil.copy2(os.path.join(src, f), dst)


def screen(dst):
    hits = []
    for dp, _, fs in os.walk(dst):
        for f in fs:
            if not f.endswith(".py"):
                continue
            p = os.path.join(dp, f)
            try:
                with open(p, encoding="utf-8", errors="replace") as fh:
                    tree = ast.parse(fh.read())
            except SyntaxError as e:
                hits.append((os.path.relpath(p, dst), f"SYNTAX_ERROR {e.lineno}"))
                continue
            for n in ast.walk(tree):
                mods = []
                if isinstance(n, ast.Import):
                    mods = [a.name for a in n.names]
                elif isinstance(n, ast.ImportFrom) and n.module:
                    mods = [n.module]
                for m in mods:
                    if m.split(".")[0] in RISKY:
                        hits.append((os.path.relpath(p, dst), m))
    return hits


def main():
    os.makedirs(WORK, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    env.pop("PYTHONPATH", None)
    summary = []
    for name, rel, mode, cmd in SUITES:
        src = os.path.normpath(os.path.join(ROOT, rel))
        dst = os.path.join(WORK, name)
        rec = {"suite": name, "source": rel, "command": "python " + " ".join(cmd)}
        if not os.path.isdir(src):
            rec["status"] = "SOURCE_MISSING"
            summary.append(rec)
            continue
        copy_suite(src, dst, mode)
        hits = screen(dst)
        risky = [h for h in hits if not h[1].startswith("SYNTAX_ERROR")]
        rec["screen_hits"] = hits
        if risky:
            rec["status"] = "SKIPPED_RISKY_IMPORTS"
            summary.append(rec)
            continue
        t0 = time.time()
        try:
            r = subprocess.run([sys.executable] + cmd, cwd=dst, env=env, capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=900)
            rec["exit_code"] = r.returncode
            log = r.stdout + "\n--- STDERR ---\n" + r.stderr
        except subprocess.TimeoutExpired as e:
            rec["exit_code"] = "TIMEOUT"
            log = str(e)
        rec["seconds"] = round(time.time() - t0, 1)
        with open(os.path.join(OUT, f"legacy_{name}.log"), "w", encoding="utf-8") as fh:
            fh.write(log)
        tail = [ln for ln in log.splitlines() if ln.strip()][-6:]
        rec["tail"] = tail
        rec["status"] = "RAN"
        summary.append(rec)
        print(name, rec["exit_code"], rec["seconds"], "|", " / ".join(tail[-2:]))
    with open(os.path.join(OUT, "legacy_test_summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
    print("WROTE", os.path.join(OUT, "legacy_test_summary.json"))


if __name__ == "__main__":
    main()
