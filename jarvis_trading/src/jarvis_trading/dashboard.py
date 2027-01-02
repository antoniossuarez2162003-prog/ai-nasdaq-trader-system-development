"""JARVIS Trading Command Centre: a static, self-contained HTML page built from department status documents.

Every number on the page comes from a ``trading_status/v1`` document. Missing information is shown as missing.
Data is labelled REAL (market data) or SIMULATED (fills, equity). A worker is shown online only when its department
reported ONLINE_IDLE or ONLINE_BUSY from a completed health check; workers are not resident processes, so a status
written after a job shows them OFFLINE with their last run. Nothing on the page is "online" unless a document says so.
No external resources are loaded, so it works offline and leaks nothing.
"""
from __future__ import annotations

import html
from datetime import datetime, timezone

from .contract import DEPARTMENTS, STALE_HOURS, age_hours, department_health, problems, worker_summary

E = html.escape


def _fmt(v, nd=2, pct=False):
    if v is None:
        return '<span class="na">n/a</span>'
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (int, float)):
        return f"{v * 100:.{nd}f} %" if pct else (f"{v:,.{nd}f}" if isinstance(v, float) else f"{v:,}")
    return E(str(v))


def _ts(v) -> str:
    """ISO time as 'YYYY-MM-DD HH:MM' (UTC) for dense tables; the full value is kept in the tooltip."""
    if not v:
        return _fmt(None)
    try:
        t = datetime.fromisoformat(str(v)).astimezone(timezone.utc)
    except ValueError:
        return _fmt(v)
    return f'<span title="{E(str(v))}" class="nw">{t:%Y-%m-%d %H:%M}</span>'


def _chip(kind: str) -> str:
    cls = {"REAL": "real", "SIMULATED": "sim", "RESEARCH": "res"}.get(kind, "res")
    return f'<span class="chip {cls}">{E(kind)}</span>'


def _status(level: str, text: str) -> str:
    icon = {"good": "&#10003;", "warning": "!", "critical": "&#9632;", "neutral": "&#8226;"}[level]
    return f'<span class="st {level}"><span class="ic" aria-hidden="true">{icon}</span>{E(text)}</span>'


def _table(head: list[str], rows: list[list[str]], cls: str = "") -> str:
    th = "".join(f"<th>{E(h)}</th>" for h in head)
    tr = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<div class="tw"><table class="{cls}"><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table></div>'


def _estop(doc: dict) -> str:
    est = doc.get("emergency_stop") or {}
    eng = est.get("engaged")
    if eng is True:
        return _status("critical", "EMERGENCY STOP ENGAGED")
    if eng is False:
        return _status("good", "Emergency stop not engaged")
    return _status("neutral", "Emergency stop: " + (est.get("note") or "unknown"))


def _equity_chart(books: list[dict]) -> str:
    series = [(b["id"], [(t, e) for t, e in (b.get("equity_daily") or [])]) for b in books if b.get("equity_daily")]
    if not series:
        return '<p class="na">No simulated equity points yet.</p>'
    W, H, L, R, T, B = 640, 220, 64, 16, 12, 28
    ts = [t for _, s in series for t, _ in s]
    es = [e for _, s in series for _, e in s] + [10000.0]
    t0, t1 = min(ts), max(ts)
    lo, hi = min(es), max(es)
    pad = max((hi - lo) * 0.15, 25.0)
    lo, hi = lo - pad, hi + pad

    def x(t):
        return L + (W - L - R) * ((t - t0) / (t1 - t0) if t1 > t0 else 0.5)

    def y(e):
        return T + (H - T - B) * (1 - (e - lo) / (hi - lo))
    grid = []
    for i in range(5):
        v = lo + (hi - lo) * i / 4
        grid.append(f'<line class="grid" x1="{L}" x2="{W - R}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>'
                    f'<text class="tick" x="{L - 6}" y="{y(v) + 4:.1f}" text-anchor="end">{v:,.0f}</text>')
    for t in (t0, t1):
        d = datetime.fromtimestamp(t / 1000, timezone.utc).strftime("%m-%d")
        grid.append(f'<text class="tick" x="{x(t):.1f}" y="{H - 8}" text-anchor="middle">{d}</text>')
    ref = f'<line class="ref" x1="{L}" x2="{W - R}" y1="{y(10000):.1f}" y2="{y(10000):.1f}"/>' \
          f'<text class="tick" x="{W - R}" y="{y(10000) - 4:.1f}" text-anchor="end">start 10,000</text>'
    lines, pts = [], []
    for k, (name, s) in enumerate(series[:2]):
        path = " ".join(f"{'M' if i == 0 else 'L'}{x(t):.1f},{y(e):.1f}" for i, (t, e) in enumerate(s))
        lines.append(f'<path class="ln s{k + 1}" d="{path}"/>')
        for t, e in s:
            lab = f"{name} · {datetime.fromtimestamp(t / 1000, timezone.utc):%Y-%m-%d} · {e:,.2f} USD (simulated)"
            pts.append(f'<circle class="pt s{k + 1}" cx="{x(t):.1f}" cy="{y(e):.1f}" r="4"/>'
                       f'<circle class="hit" cx="{x(t):.1f}" cy="{y(e):.1f}" r="10" data-tip="{E(lab)}"/>')
    legend = "".join(f'<span class="lg"><span class="sw s{k + 1}"></span>{E(n)}</span>'
                     for k, (n, _) in enumerate(series[:2]))
    return (f'<div class="chart"><div class="legend">{legend}</div>'
            f'<div class="scroll"><svg viewBox="0 0 {W} {H}" role="img" aria-label="Simulated paper equity per day, USD">'
            f'{"".join(grid)}{ref}{"".join(lines)}{"".join(pts)}</svg></div><div class="tip" hidden></div></div>')


HEALTH = {"ONLINE_IDLE": ("good", "online, idle"), "ONLINE_BUSY": ("good", "online, busy"),
          "OFFLINE": ("neutral", "offline (not running)"), "NEVER_RAN": ("neutral", "never ran"),
          "UNHEALTHY": ("critical", "failed health check"), "CRASHED": ("critical", "crashed (heartbeat lost)"),
          "IDLE_RECENT": ("neutral", "legacy status: idle recently"), "BUSY": ("neutral", "legacy status: busy"),
          "STALE": ("warning", "legacy status: stale")}


def _health(h: str | None) -> str:
    lvl, txt = HEALTH.get(h or "", ("warning", f"unknown ({h})"))
    return _status(lvl, txt)


def _dept_health(doc: dict, now: datetime) -> str:
    lvl, why = department_health(doc, now)
    return _status(lvl, {"good": "healthy", "warning": "attention", "critical": "failing"}[lvl]) + \
        "".join(f'<div class="note">{E(w)}</div>' for w in why if lvl != "good")


def _workers_table(doc: dict) -> str:
    ws = doc.get("workers") or []
    if not ws:
        return f"<p class='na'>{E(doc.get('workers_note') or 'No workers registered.')}</p>"
    rows = []
    for w in ws:
        st = w                                     # department health() puts completed/failed/reviews at top level
        rows.append([E(w["name"]), E(w.get("role", "")), _health(w.get("health")),
                     _ts(w.get("last_started_utc")), _ts(w.get("last_stopped_utc")),
                     _ts(w.get("last_health_check_utc")),
                     _fmt(w.get("health_checks_passed")) if "health_checks_passed" in w else _fmt(None),
                     _fmt(st.get("completed")), _fmt(st.get("failed")), _fmt(st.get("reviews")),
                     E((st.get("last_error") or "")[:120]) or _fmt(None)])
    return _table(["Worker", "Role", "Health", "Last started (UTC)", "Last stopped (UTC)", "Last health check (UTC)", "Checks passed",
                   "Completed", "Failed", "Reviews", "Last error"], rows)


def _task_rows(rows: list[dict], why: str) -> list[list[str]]:
    return [[E(r.get("type", "")), _fmt(r.get("state")), _fmt(r.get("worker")), _fmt(r.get("reviewer")),
             _fmt(r.get("attempts")), _ts(r.get("updated_utc")), E(r.get(why) or r.get("error") or "") or _fmt(None)]
            for r in rows]


def _task_tables(doc: dict) -> str:
    t = doc.get("tasks")
    if not t:
        return f"<p class='na'>{E(doc.get('tasks_note') or 'No task ledger.')}</p>"
    c = t.get("counts") or {}
    head = ["Task", "State", "Worker", "Reviewer", "Attempts", "Updated (UTC)", "Reason"]
    out = _table(list(c.keys()), [[_fmt(v) for v in c.values()]])
    for key, title, why in (("queue", "Pending and running", "error"), ("review_queue", "Review queue", "error"),
                            ("failed_assignments", "Failed or blocked assignments", "error"),
                            ("rejected_reviews", "Rejected reviews", "review_reason")):
        rows = t.get(key)
        if rows is None:
            continue
        out += f"<h4>{E(title)} ({len(rows)})</h4>" + (_table(head, _task_rows(rows, why)) if rows
                                                       else "<p class='na'>None.</p>")
    esc = t.get("escalations")
    if esc is not None:
        out += f"<h4>Escalations to the owner ({len(esc)})</h4>" + (_table(
            ["Task", "State", "Reason", "At (UTC)"],
            [[_fmt(e.get("task_type")), _fmt(e.get("state")), E(e.get("reason") or ""), _ts(e.get("at_utc"))]
             for e in esc]) if esc else "<p class='na'>None.</p>")
    return out


def _common(doc: dict, now: datetime) -> str:
    age = age_hours(doc, now)
    stale = age > STALE_HOURS
    ws = worker_summary(doc)
    bad = problems(doc)
    rows = [["Mode", E(doc["mode"])],
            ["Status generated", f'{E(doc["generated_utc"])} ({age:.1f} h ago) '
             + (_status("warning", "STALE: older than 26 h") if stale else _status("good", "fresh"))],
            ["Emergency stop", _estop(doc)],
            ["Data", f'{_chip("REAL" if "REAL" in doc["data"]["kind"].upper() else "RESEARCH")} {E(doc["data"]["kind"])}'],
            ["Department health", _dept_health(doc, now)],
            *([["Last job", (_status("good", "completed (exit 0)") if lj.get("exit_code") == 0 else
                             _status("warning", f"exit {lj.get('exit_code')}")) + f" · run {E(str(lj.get('run_id')))}"
                + f" · finished {_ts(lj.get('finished_utc'))}" + (f" · {E(lj['error'])}" if lj.get("error") else "")]]
              if (lj := doc.get("last_job")) else []),
            ["Workers", f'{ws["total"]} registered · {ws["online"]} online · {ws["failed"]} failed · '
                        f'{ws["resident_processes"]} resident processes. {E(ws["note"] or "")}'],
            ["Contract check", _status("good", "valid") if not bad else _status("critical", "; ".join(bad))]]
    return _table(["", ""], rows, "kv")


def _counts(r: dict) -> tuple[int, int, int]:
    """(tests, rejected, candidates) for one study; explicit counts in the document win over counting verdicts."""
    v = r.get("verdicts") or {}
    n = r.get("hypotheses", len(v))
    rej = r.get("rejected", sum(1 for x in v.values() if str(x).startswith("REJECTED")))
    cand = r.get("candidates", sum(1 for x in v.values() if str(x).startswith(("CANDIDATE", "ADVANCE"))))
    return n, rej, cand


def _research_rows(doc: dict) -> list[list[str]]:
    out = []
    for r in doc.get("research") or []:
        v = r.get("verdicts") or {}
        n, rej, cand = _counts(r)
        out.append([E(r.get("study_id", "?")), _fmt(n), _fmt(rej), _fmt(cand),
                    E(r.get("review") or ("audit passed" if r.get("audit_passed") else "—")),
                    "<br>".join(f"{E(k)}: {E(str(x).split(' ')[0])}" for k, x in v.items())])
    return out


def kraken_view(doc: dict, now: datetime) -> str:
    parts = [_common(doc, now)]
    pol = (doc.get("risk") or {}).get("policy") or {}
    parts.append("<h3>Risk policy (deterministic; AI cannot change it)</h3>" + _table(
        ["Max leverage", "Daily loss limit", "Max drawdown", "Liquidations allowed", "Symbols", "Policy SHA-256"],
        [[_fmt(pol.get("max_leverage"), 1) + "x", _fmt(pol.get("daily_loss_limit"), 1, True),
          _fmt(pol.get("max_drawdown_limit"), 1, True), _fmt(pol.get("allow_liquidations")),
          E(", ".join(pol.get("allowed_symbols") or [])),
          f'<code>{E(str((doc.get("risk") or {}).get("policy_sha256", ""))[:16])}…</code>']]))
    parts.append("<h3>Workers</h3><p class='note'>Workers run only inside scheduled or manual jobs and are not "
                 "resident processes. ONLINE means the job was running and the worker had passed its health checks "
                 "when this status was written.</p>" + _workers_table(doc))
    parts.append("<h3>Task ledger</h3>" + _task_tables(doc))
    sy = (doc["data"].get("symbols") or {})
    parts.append(f"<h3>Market data {_chip('REAL')}</h3>" + _table(
        ["Symbol", "1h candles", "Last close (UTC)", "Gaps", "Funding records", "Last funding (UTC)", "Age (h)"],
        [[E(s), _fmt(v.get("candles")), _fmt(v.get("last_close_utc")), _fmt(v.get("candle_gaps")),
          _fmt(v.get("funding_records")), _fmt(v.get("funding_last_utc")), _fmt(v.get("data_age_hours"), 1)]
         for s, v in sy.items()]) + "".join(f"<p class='issue'>{_status('warning', i)}</p>"
                                           for i in doc["data"].get("issues") or []))
    cap = doc.get("capture") or {}
    parts.append("<h3>Daily capture</h3>" + _table(
        ["Days captured", "First", "Last", "USB-verified days"],
        [[_fmt(cap.get("days_captured")), _fmt(cap.get("first_day")), _fmt(cap.get("last_day")),
          _fmt(cap.get("usb_verified_days")) if cap.get("usb_verified_days") is not None else E(cap.get("usb_note") or "n/a")]]))
    fu = doc.get("funding") or {}
    parts.append(f"<h3>Funding {_chip('REAL')}</h3>" + _table(
        ["Symbol", "Latest (annualised)", "Latest (UTC)", "S2 z-score", "Decision time (UTC)"],
        [[E(s), _fmt(v.get("latest_annualised"), 2, True), _ts(v.get("latest_utc")), _z(v), _ts(v.get("z_decision_utc"))]
         for s, v in fu.items()]))
    books = doc.get("paper") or []
    parts.append(f"<h3>Paper books {_chip('SIMULATED')}</h3><p class='note'>Simulated fills on real prices. "
                 "Benchmarks are not strategies.</p>" + _equity_chart(books) + _table(
        ["Book", "Label", "Equity (USD)", "Return", "Max DD", "Fees", "Funding", "Max lev.", "Kill switch"],
        [[E(b["id"]), E(b.get("label", "")), _fmt(b.get("equity")), _fmt(b.get("return_since_start"), 2, True),
          _fmt(b.get("max_drawdown"), 2, True), _fmt(b.get("fees")), _fmt(b.get("funding")),
          _fmt(b.get("max_leverage_used")),
          _status("warning", f"latched: {b.get('kill_reason')}") if b.get("killed") else _status("good", "not triggered")]
         for b in books]) if books else "<p class='na'>No paper books.</p>")
    parts.append(f"<h3>Research {_chip('RESEARCH')}</h3>" + _table(
        ["Study", "Tests", "Rejected", "Advanced", "Review", "Verdicts"], _research_rows(doc)))
    return "".join(parts)


def nasdaq_view(doc: dict, now: datetime) -> str:
    parts = [_common(doc, now)]
    d = doc["data"]
    parts.append(f"<h3>Registered datasets {_chip('REAL')}</h3>" + _table(
        ["Dataset", "Contract", "Provenance", "Present", "SHA-256"],
        [[E(x["key"]), _fmt(x.get("contract")), E(x["provenance"]),
          _status("good", "present") if x["present"] else _status("neutral", x.get("note") or "absent"),
          f"<code>{E(x['sha256'][:16])}…</code>" if x.get("sha256") else _fmt(None)] for x in d.get("datasets") or []]))
    h = d.get("holdout") or {}
    parts.append("<h3>Locked final holdout</h3>" + _table(
        ["Window (UTC)", "Locked", "Guard"],
        [[f'{E(h.get("start_utc", "?"))} → {E(h.get("end_utc", "?"))}',
          _status("good", "locked") if h.get("locked") else _status("critical", "NOT LOCKED"), E(h.get("guard", ""))]]))
    ff = d.get("forward_feed") or {}
    parts.append("<h3>Forward data</h3>" + _table(["Connected", "Note"], [[
        _status("good", "yes") if ff.get("connected") else _status("warning", "no"), E(ff.get("note", ""))]]))
    cyc = doc.get("research_cycle")
    parts.append("<h3>Research cycle (staged, independently reviewed)</h3>" + (
        _table(["Stage", "Status", "Started (UTC)", "Finished (UTC)", "Stage ID"],
               [[E(r["stage"]), _status("good" if r["status"] == "OK" else "critical", r["status"]),
                 _fmt(r.get("started_utc")), _fmt(r.get("finished_utc")), f"<code>{E(r['id'][:8])}</code>"]
                for r in cyc.get("stages", [])])
        + f"<p class='note'>Cycle {E(str(cyc.get('status')))}"
        + (f": {E(str(cyc.get('error')))}" if cyc.get("error") else "") + "</p>"
        if cyc else "<p class='na'>No research cycle has been recorded in this status file.</p>"))
    parts.append("<h3>Workers</h3>" + _workers_table(doc))
    parts.append(f"<h3>Research {_chip('RESEARCH')}</h3>" + _table(
        ["Study", "Tests", "Rejected", "Candidates", "Review", "Verdicts"], _research_rows(doc)))
    rk = doc.get("risk") or {}
    parts.append("<h3>Risk engine</h3>" + _table(["Engine", "Authority"], [[E(rk.get("engine") or "n/a"),
                                                                           E(rk.get("authoritative") or "n/a")]]))
    rd = doc.get("readiness") or {}
    parts.append("<h3>Readiness</h3>" + _table(
        ["Candidate strategies", "Paper approved", "Live approved", "Live trading"],
        [[_fmt(rd.get("candidate_strategies")), _fmt(rd.get("paper_approved")), _fmt(rd.get("live_approved")),
          _status("critical", rd.get("live_trading", "PROHIBITED"))]]))
    parts.append(f"<h3>Paper {_chip('SIMULATED')}</h3><p class='na'>{E(doc.get('paper_note') or 'No paper data.')}</p>")
    return "".join(parts)


def global_view(docs: dict, now: datetime, errors: dict | None = None) -> str:
    cards = []
    for dep, name in DEPARTMENTS.items():
        doc = docs.get(dep)
        if doc is None:
            why = (errors or {}).get(dep) or "no status document"
            cards.append(f'<section class="card"><h3>{E(name)}</h3>{_status("warning", why)}</section>')
            continue
        res = doc.get("research") or []
        rej = sum(_counts(r)[1] for r in res)
        cand = sum(_counts(r)[2] for r in res)
        books = doc.get("paper") or []
        age = age_hours(doc, now)
        ws = worker_summary(doc)
        cards.append(
            f'<section class="card"><h3>{E(name)}</h3>'
            f'<p>{_estop(doc)}</p>'
            f'<p>{_status("warning", f"status {age:.1f} h old (stale)") if age > STALE_HOURS else _status("good", f"status {age:.1f} h old")}</p>'
            f'<dl><dt>Data</dt><dd>{E(doc["data"]["kind"])}</dd>'
            f'<dt>Health</dt><dd>{_dept_health(doc, now)}</dd>'
            f'<dt>Workers</dt><dd>{ws["total"]} registered · {ws["online"]} online · {ws["failed"]} failed</dd>'
            f'<dt>Tasks</dt><dd>{_queue_line(doc)}</dd>'
            f'<dt>Research verdicts</dt><dd>{rej} rejected · {cand} candidates</dd>'
            f'<dt>Paper {_chip("SIMULATED")}</dt><dd>{len(books)} book(s)'
            + (" · " + ", ".join(f'{E(b["id"])}: {_fmt(b.get("return_since_start"), 2, True)}' for b in books) if books
               else " · " + E(doc.get("paper_note") or "none")) + '</dd>'
            f'<dt>Live trading</dt><dd>{_status("critical", "PROHIBITED")}</dd></dl></section>')
    allw, failed, review = [], [], []
    for dep, doc in docs.items():
        for w in doc.get("workers") or []:
            allw.append([E(DEPARTMENTS[dep]), E(w["name"]), E(w.get("role", "")), _health(w.get("health")),
                         _ts(w.get("last_stopped_utc") or w.get("last_heartbeat_utc"))])
        t = doc.get("tasks") or {}
        failed += [[E(DEPARTMENTS[dep])] + r for r in _task_rows((t.get("failed_assignments") or [])
                                                                 + (t.get("rejected_reviews") or []), "review_reason")]
        review += [[E(DEPARTMENTS[dep])] + r for r in _task_rows(t.get("review_queue") or [], "error")]
    head = ["Department", "Task", "State", "Worker", "Reviewer", "Attempts", "Updated (UTC)", "Reason"]
    return (f'<div class="cards">{"".join(cards)}</div>'
            f'<h3>All registered workers ({len(allw)})</h3>'
            + (_table(["Department", "Worker", "Role", "Health", "Last run ended (UTC)"], allw) if allw
               else "<p class='na'>No workers reported.</p>")
            + f"<h3>Failed assignments and rejected reviews ({len(failed)})</h3>"
            + (_table(head, failed) if failed else "<p class='na'>None.</p>")
            + f"<h3>Review queue ({len(review)})</h3>" + (_table(head, review) if review else "<p class='na'>None.</p>"))


def _z(v: dict) -> str:
    """S2 z-score with the department's stated reason when undefined (older documents: next-decision value)."""
    z = v.get("z_at_last_decision", v.get("z_at_next_decision"))
    if z is not None:
        return _fmt(z)
    return f'<span class="na">n/a ({E(v.get("z_note") or "not computable from the captured funding")})</span>'


def _queue_line(doc: dict) -> str:
    t = doc.get("tasks")
    if not t:
        return E(doc.get("tasks_note") or "no task ledger")
    return (f'{len(t.get("queue") or [])} pending/running · {len(t.get("review_queue") or [])} in review · '
            f'{t.get("completed", 0)} completed · {len(t.get("failed_assignments") or [])} failed/blocked · '
            f'{len(t.get("rejected_reviews") or [])} rejected')


CSS = """
:root{--page:#f9f9f9;--surf:#fff;--ink:#191919;--ink2:#666;--line:#e3e3e3;--s1:#257de0;--s2:#f47230;
--good:#0aac23;--warn:#fbb315;--crit:#dc3c3d;--real:#e6f1fd;--sim:#fdeee6;--res:#efefef}
@media (prefers-color-scheme:dark){:root{--page:#0b0b0b;--surf:#191919;--ink:#efefef;--ink2:#9c9c9c;--line:#333;
--s1:#338ced;--s2:#e76624;--real:#0f2a4a;--sim:#4a240f;--res:#2a2a2a}}
*{box-sizing:border-box}body{margin:0;font:14px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--page);color:var(--ink)}
header{padding:16px 20px;background:var(--surf);border-bottom:1px solid var(--line)}
h1{font-size:18px;margin:0 0 4px}h2{font-size:16px;margin:20px 0 8px}h3{font-size:14px;margin:18px 0 6px}
.banner{font-weight:600;color:var(--ink)}.sub{color:var(--ink2);font-size:12px}
nav{display:flex;gap:6px;padding:10px 20px;flex-wrap:wrap}nav button{font:inherit;padding:6px 12px;border:1px solid var(--line);
background:var(--surf);color:var(--ink);border-radius:6px;cursor:pointer}nav button[aria-selected=true]{border-color:var(--s1);box-shadow:inset 0 -2px 0 var(--s1)}
main{padding:0 20px 40px;max-width:1400px}h4{font-size:13px;margin:12px 0 4px}section.view[hidden]{display:none}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px}
.card{background:var(--surf);border:1px solid var(--line);border-radius:8px;padding:12px 14px}
dl{display:grid;grid-template-columns:max-content 1fr;gap:4px 12px;margin:8px 0 0}dt{color:var(--ink2)}dd{margin:0}
.tw{overflow-x:auto;background:var(--surf);border:1px solid var(--line);border-radius:8px}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}th,td{padding:6px 10px;text-align:left;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--ink2);font-weight:500;font-size:12px}table.kv th{display:none}table.kv td:first-child{color:var(--ink2);width:160px}
.chip{display:inline-block;font-size:11px;font-weight:600;padding:1px 6px;border-radius:4px;color:var(--ink)}
.chip.real{background:var(--real)}.chip.sim{background:var(--sim)}.chip.res{background:var(--res)}
.st{display:inline-flex;align-items:center;gap:5px}.st .ic{display:inline-grid;place-items:center;width:15px;height:15px;border-radius:50%;
font-size:10px;color:#fff}.st.good .ic{background:var(--good)}.st.warning .ic{background:var(--warn);color:#0b0b0b}
.st.critical .ic{background:var(--crit)}.st.neutral .ic{background:var(--ink2)}
.na{color:var(--ink2)}.nw{white-space:nowrap}.note{color:var(--ink2);font-size:12px;margin:2px 0 6px}code{font-size:12px}
.chart{position:relative;max-width:760px;background:var(--surf);border:1px solid var(--line);border-radius:8px;padding:8px;margin-bottom:8px}
.chart svg{width:100%;height:auto;display:block;min-width:520px}.chart .scroll{overflow-x:auto}.grid{stroke:var(--line);stroke-width:1}.ref{stroke:var(--ink2);stroke-dasharray:3 3}
.tick{fill:var(--ink2);font-size:11px}.ln{fill:none;stroke-width:2}.ln.s1{stroke:var(--s1)}.ln.s2{stroke:var(--s2)}
.pt{stroke:var(--surf);stroke-width:2}.pt.s1{fill:var(--s1)}.pt.s2{fill:var(--s2)}.hit{fill:transparent;cursor:crosshair}
.legend{display:flex;flex-wrap:wrap;gap:4px 14px;font-size:12px;color:var(--ink2);margin:0 0 4px 4px}.lg{display:inline-flex;align-items:center;gap:6px}
.sw{width:14px;height:3px;border-radius:2px;display:inline-block}.sw.s1{background:var(--s1)}.sw.s2{background:var(--s2)}
.tip{position:absolute;pointer-events:none;background:var(--ink);color:var(--surf);font-size:12px;padding:4px 8px;border-radius:4px;white-space:normal;max-width:240px}
footer{color:var(--ink2);font-size:12px;padding:0 20px 24px}
@media (max-width:600px){header,main,nav,footer{padding-left:12px;padding-right:12px}table.kv td:first-child{width:110px}}
"""

JS = """
document.querySelectorAll('nav button').forEach(b=>b.addEventListener('click',()=>{
document.querySelectorAll('nav button').forEach(x=>x.setAttribute('aria-selected',x===b));
document.querySelectorAll('section.view').forEach(v=>v.hidden=v.id!==b.dataset.v);}));
document.querySelectorAll('.chart').forEach(c=>{const tip=c.querySelector('.tip');
c.querySelectorAll('.hit').forEach(h=>{h.addEventListener('mouseenter',()=>{tip.textContent=h.dataset.tip;tip.hidden=false;
const r=c.getBoundingClientRect(),p=h.getBoundingClientRect();tip.style.left=Math.max(4,Math.min(p.left-r.left-60,r.width-248))+'px';
tip.style.top=(p.top-r.top-30)+'px';});h.addEventListener('mouseleave',()=>tip.hidden=true);});});
"""


def render(docs: dict, now: datetime | None = None, errors: dict | None = None) -> str:
    """``docs`` maps department -> valid status document; ``errors`` maps department -> why it is missing."""
    now = now or datetime.now(timezone.utc)
    views = [("global", "Global overview", global_view(docs, now, errors))]
    if "nasdaq" in docs:
        views.append(("nasdaq", "AI NASDAQ TRADER", nasdaq_view(docs["nasdaq"], now)))
    if "kraken" in docs:
        views.append(("kraken", "KRAKEN PERPETUALS", kraken_view(docs["kraken"], now)))
    nav = "".join(f'<button data-v="{v}" aria-selected="{str(i == 0).lower()}">{E(t)}</button>'
                  for i, (v, t, _) in enumerate(views))
    body = "".join(f'<section class="view" id="{v}"{"" if i == 0 else " hidden"}><h2>{E(t)}</h2>{c}</section>'
                   for i, (v, t, c) in enumerate(views))
    src = "; ".join(f"{DEPARTMENTS[k]} status {d.get('generated_utc')}" for k, d in docs.items()) or "no status files"
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>JARVIS Trading Command Centre</title><style>{CSS}</style></head><body>'
            f'<header><h1>JARVIS Trading Command Centre</h1>'
            f'<div class="banner">Simulation and research only. No live trading. No exchange or broker account is connected.</div>'
            f'<div class="sub">Page built {now:%Y-%m-%d %H:%M} UTC from: {E(src)}.<br>'
            f'{_chip("REAL")} market data · {_chip("SIMULATED")} fills and equity · {_chip("RESEARCH")} study results</div></header>'
            f'<nav>{nav}</nav><main>{body}</main>'
            f'<footer>Static page. It does not update itself and shows only what the status files contain. '
            f'Department workers run only during scheduled or manual jobs.</footer>'
            f'<script>{JS}</script></body></html>')


# ------------------------------------------------------------------------------------------- Unified Research HQ
HQ_STATUS = {"ONLINE": "good", "IDLE": "good", "BUSY": "good", "OFFLINE": "neutral", "ERROR": "critical",
             "RECOVERING": "warning"}
TASK_LEVEL = {"APPROVED": "good", "COMPLETED": "neutral", "UNDER_REVIEW": "neutral", "RUNNING": "neutral",
              "ASSIGNED": "neutral", "QUEUED": "neutral", "REJECTED": "critical", "FAILED": "critical",
              "BLOCKED": "warning", "CANCELLED": "warning"}


def _hq_tasks_table(rows: list[dict]) -> str:
    if not rows:
        return "<p class='na'>None.</p>"
    return _table(["Task", "Department", "State", "Worker", "Reviewer", "Attempts", "Started (UTC)", "Duration",
                   "Reason / review"],
                  [[E(t["type"]), E(t["department"]), _status(TASK_LEVEL.get(t["state"], "neutral"), t["state"]),
                    _fmt(t["owner"]), _fmt(t["reviewer"]), f'{t["attempts"]}/{t["max_attempts"]}',
                    _ts(t["started_utc"]), _fmt(None) if t["duration_s"] is None else f'{t["duration_s"]:.0f} s',
                    E((t["error"] or "; ".join((t.get("review") or {}).get("reasons") or []) or "")[:220])
                    or _fmt(None)] for t in rows])


def _hq_dept_panel(hq: dict, dep: str) -> str:
    """HQ tasks of one department in the latest daily cycle, and its blockers."""
    cyc = hq.get("last_cycle") or {}
    rows = [t for t in cyc.get("tasks") or [] if t["department"] == dep]
    block = [t for t in rows if t["state"] in ("BLOCKED", "FAILED", "REJECTED", "CANCELLED")]
    ws = [w for w in hq.get("registry") or [] if w["department"] == dep]
    return (f'<h3>Research HQ: latest daily cycle {E(cyc.get("id") or "none")} '
            f'({E(cyc.get("status") or "n/a")})</h3>' + _hq_tasks_table(rows)
            + f"<h4>Blockers ({len(block)})</h4>"
            + (("<ul>" + "".join(f'<li>{E(t["type"])}: {E(t["state"])}: {E((t["error"] or "")[:300])}</li>'
                                 for t in block) + "</ul>") if block else "<p class='na'>None.</p>")
            + f"<h4>Registered in the HQ ({len(ws)})</h4>"
            + _table(["Worker", "Kind", "Status", "Last heartbeat (UTC)", "Last success"],
                     [[E(w["name"]), E(w["kind"]), _status(HQ_STATUS.get(w["status"], "neutral"), w["status"]),
                       _ts(w["last_heartbeat_utc"]), _fmt(w["last_success_utc"])] for w in ws]))


def _sched(v: dict) -> str:
    """One scheduled department job, from its own status file. A status written by code that records no last_job
    says so, with the time the status was generated, instead of showing an exit code it does not have."""
    if "error" in v:
        return _status("critical", v["error"])
    job = v.get("last_job")
    if not job:
        return _status("warning", "no job record in its status file") + f' · status generated {_ts(v.get("generated_utc"))}'
    if job.get("exit_code") == 0:
        return _status("good", "exit 0") + f' · {_ts(job.get("finished_utc"))}'
    return _status("warning", f'exit {job.get("exit_code")}') + f' · {_ts(job.get("finished_utc"))}'


def hq_operations_view(hq: dict, now: datetime) -> str:
    rs, tc = hq["registry_summary"], hq["tasks"]["counts"]
    est = hq.get("emergency_stop") or {}
    sup = hq.get("supervisor") or {}
    lj = hq.get("last_job") or {}
    cyc = hq.get("last_cycle") or {}
    active = sum(tc.get(s, 0) for s in ("QUEUED", "ASSIGNED", "RUNNING"))
    pend = len(hq["approvals"]["pending"])
    integ = hq.get("store_integrity") or {}
    age = (now - datetime.fromisoformat(hq["generated_utc"])).total_seconds() / 3600
    kv = [["Mode", E(hq["mode"])],
          ["Status generated", f'{_ts(hq["generated_utc"])} ({age:.1f} h ago) '
           + (_status("warning", "STALE: older than 26 h") if age > STALE_HOURS else _status("good", "fresh"))],
          ["Emergency stop", _status("critical", "ENGAGED: " + "; ".join(
              k for k in ("hq_stop", "jarvis") if (est.get(k) or {}).get("engaged"))) if est.get("engaged")
           else _status("good", "not engaged (HQ file, department stop files and JARVIS checked)")],
          ["Workers", f'{rs["total"]} registered ({rs["process_workers"]} HQ processes, {rs["mirrored"]} mirrored '
                      f'Kraken workers, {rs["external_agents"]} external AI agents) · {rs["online"]} online · '
                      f'{rs["offline"]} offline · {rs["error"]} error · {rs["recovering"]} recovering'],
          ["Tasks", f'{active} active · {tc.get("APPROVED", 0)} approved · {tc.get("COMPLETED", 0) + tc.get("UNDER_REVIEW", 0)}'
                    f' pending review · {tc.get("FAILED", 0)} failed · {tc.get("BLOCKED", 0)} blocked · '
                    f'{tc.get("REJECTED", 0)} rejected · {tc.get("CANCELLED", 0)} cancelled'],
          ["Approvals pending", _status("warning", f"{pend} waiting for the owner") if pend else _status("good", "none")],
          ["Supervisor", (_status(HQ_STATUS.get(sup.get("status"), "neutral"), sup.get("status") or "n/a")
                          + f' · last heartbeat {_ts(sup.get("last_heartbeat_utc"))}') if sup else _fmt(None)],
          ["Last daily cycle", (f'{E(cyc.get("id"))}: ' + _status("good" if cyc.get("status") == "COMPLETED" else
                                                                  "warning", cyc.get("status") or "n/a")
                                + f' · finished {_ts(cyc.get("finished_utc"))}') if cyc else _fmt(None)],
          ["Last HQ job", (_status("good", "exit 0") if lj.get("exit_code") == 0 else
                           _status("warning", f"exit {lj.get('exit_code')}")) + f' · {_ts(lj.get("finished_utc"))}'
           + (f' · {E(lj["error"])}' if lj.get("error") else "") if lj else _fmt(None)],
          ["Scheduled department jobs", "<br>".join(
              f'{E(k)}: ' + _sched(v) for k, v in (hq.get("scheduled_runs") or {}).items()) or _fmt(None)],
          ["Task store", _status("good", "append-only audit intact") if integ.get("ok") else
           _status("critical", "integrity problem")],
          ["Live trading", _status("critical", "PROHIBITED")]]
    reg = _table(["Worker", "Department", "Kind", "Status", "Last heartbeat (UTC)", "Current task", "Task running",
                  "Last success", "Last error", "Checks", "Restarts / recovery"],
                 [[E(w["name"]), E(w["department"]), E(w["kind"]),
                   _status(HQ_STATUS.get(w["status"], "neutral"), w["status"]), _ts(w["last_heartbeat_utc"]),
                   E(w["current_task"]["type"]) if w["current_task"] else _fmt(None),
                   _fmt(None) if w["task_duration_s"] is None else f'{w["task_duration_s"]:.0f} s',
                   (E(w["last_success_task"] or "")[:12] + " " + _ts(w["last_success_utc"])) if w["last_success_task"]
                   else _fmt(None), E((w["last_error"] or "")[:140]) or _fmt(None),
                   _fmt(w["health_checks_passed"]), f'{w["restarts"] or 0}'
                   + (f' · {E(w["recovery_status"])}' if w["recovery_status"] else "")] for w in hq["registry"]])
    ai = hq.get("ai_collaboration") or {}
    ai_rows = [[E(i["agent"]), _status("good", "connected") if i["connected"] else _status("neutral", "not connected"),
                E(i["mode"]), E(i["note"])] for i in ai.get("integrations") or []]
    appr = hq["approvals"]["pending"]
    esc = hq.get("escalations") or []
    return (_table(["", ""], kv, "kv")
            + f'<h3>Worker registry ({rs["total"]})</h3>' + reg
            + f'<p class="note">{E(hq.get("resident_note") or "")}</p>'
            + f'<h3>Active tasks ({len(hq["tasks"]["active"])})</h3>' + _hq_tasks_table(hq["tasks"]["active"])
            + f'<h3>Pending review ({len(hq["tasks"]["pending_review"])})</h3>'
            + _hq_tasks_table(hq["tasks"]["pending_review"])
            + f'<h3>Latest daily cycle {E(cyc.get("id") or "")}</h3>' + _hq_tasks_table(cyc.get("tasks") or [])
            + f'<h3>Failed, blocked or rejected ({len(hq["tasks"]["failed_or_blocked"])})</h3>'
            + _hq_tasks_table(hq["tasks"]["failed_or_blocked"])
            + f"<h3>Approval inbox ({len(appr)})</h3>"
            + (_table(["ID", "Action", "Summary", "Requested by", "Requested (UTC)", "Confirm with"],
                      [[E(a["id"]), E(a["action"]), E(a["summary"]), E(a["requested_by"]), _ts(a["created_utc"]),
                        f'<code>{E(a["args_sha"][:12])}</code>'] for a in appr])
               if appr else "<p class='na'>Nothing waiting.</p>")
            + f"<h3>Escalations to the owner ({len(esc)})</h3>"
            + (_table(["At (UTC)", "Task", "State", "Reason"],
                      [[_ts(e.get("at_utc")), _fmt(e.get("type")), _fmt(e.get("state")), E(str(e.get("reason") or ""))]
                       for e in esc]) if esc else "<p class='na'>None.</p>")
            + "<h3>ChatGPT and Claude collaboration</h3>" + _table(["Agent", "Integration", "Mode", "Note"], ai_rows)
            + f'<h4>AI tasks ({len(ai.get("tasks") or [])})</h4>' + _hq_tasks_table(ai.get("tasks") or []))


def render_hq(hq: dict, docs: dict, now: datetime | None = None, errors: dict | None = None) -> str:
    """Unified Research HQ page: JARVIS OPERATIONS from ``hq_status/v1`` plus the department views (unchanged) with
    each department's HQ tasks and blockers. ``render()`` (the existing Command Centre) is not modified."""
    now = now or datetime.now(timezone.utc)
    views = [("ops", "JARVIS OPERATIONS", hq_operations_view(hq, now)),
             ("nasdaq", "AI NASDAQ TRADER", (nasdaq_view(docs["nasdaq"], now) if "nasdaq" in docs else
                                             _status("warning", (errors or {}).get("nasdaq") or "no status document"))
              + _hq_dept_panel(hq, "nasdaq")),
             ("kraken", "KRAKEN PERPETUALS", (kraken_view(docs["kraken"], now) if "kraken" in docs else
                                              _status("warning", (errors or {}).get("kraken") or "no status document"))
              + _hq_dept_panel(hq, "kraken")),
             ("global", "Department overview", global_view(docs, now, errors))]
    nav = "".join(f'<button data-v="{v}" aria-selected="{str(i == 0).lower()}">{E(t)}</button>'
                  for i, (v, t, _) in enumerate(views))
    body = "".join(f'<section class="view" id="{v}"{"" if i == 0 else " hidden"}><h2>{E(t)}</h2>{c}</section>'
                   for i, (v, t, c) in enumerate(views))
    src = f"HQ status {hq.get('generated_utc')}; " + ("; ".join(f"{DEPARTMENTS[k]} status {d.get('generated_utc')}"
                                                              for k, d in docs.items()) or "no department status")
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>JARVIS Research HQ</title><style>{CSS}</style></head><body>'
            f'<header><h1>JARVIS Research HQ</h1>'
            f'<div class="banner">Research and paper simulation only. No live trading. No exchange or broker account is connected.</div>'
            f'<div class="sub">Page built {now:%Y-%m-%d %H:%M} UTC from: {E(src)}.<br>'
            f'{_chip("REAL")} market data · {_chip("SIMULATED")} fills and equity · {_chip("RESEARCH")} study results</div></header>'
            f'<nav>{nav}</nav><main>{body}</main>'
            f'<footer>Static page built from the HQ task store and the department status files; it does not update '
            f'itself. HQ and department workers run only during a daily cycle or a manual run.</footer>'
            f'<script>{JS}</script></body></html>')
