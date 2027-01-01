"""The seven Kraken department workers. Each is deterministic code with a fixed role and a fixed set of task types.

Workers exchange data only through the ledger (task payloads, results and JSON messages). A worker can run only
tasks of its role that the supervisor assigned to it. Reviews are done by a different role (see ``REVIEWER``).
No worker places orders anywhere: the only execution is the local simulator.
"""
from __future__ import annotations

import json
import math
import os
import statistics
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from ..market_data import INTERVAL_MS
from ..research import s2
from ..research.stats import block_bootstrap_p, daily_returns, holm, sharpe
from ..sim import RiskLimits, Simulator
from . import risk as risk_mod
from .data import Dataset, load_dataset
from .estop import EmergencyStop
from .ledger import APPROVED, Ledger, LedgerError, canonical, sha256_of
from .messages import MessageRejected

DAY_MS = 86_400_000
HOUR_MS = 3_600_000
COSTS = {"BASE": {"slippage_ticks": 1, "half_spread_ticks": 1}, "STRESS": {"slippage_ticks": 2, "half_spread_ticks": 2}}
EQUITY = 10_000.0
ALPHA = 0.05
MIN_SHARPE = 0.5


class PermanentError(Exception):
    """Do not retry (bad input, guard violation, write-once conflict)."""


class Blocked(Exception):
    """Needs an owner decision (for example: data-quality problem, emergency stop)."""


@dataclass
class DeptContext:
    data_root: Path
    state_dir: Path
    ledger: Ledger
    estop: EmergencyStop
    clock: Callable[[], float]
    _cache: dict = field(default_factory=dict)

    @property
    def registry_dir(self) -> Path:
        return self.state_dir / "preregistrations"

    @property
    def reports_dir(self) -> Path:
        return self.state_dir / "reports"

    def dataset(self, symbol: str, interval: str = "1h") -> Dataset:
        key = (symbol, interval)
        if key not in self._cache:
            self._cache[key] = load_dataset(self.data_root, symbol, interval)
        return self._cache[key]

    def approved_result(self, tid: str) -> dict:
        t = self.ledger.task(tid)
        if t["state"] != APPROVED:
            raise PermanentError(f"input task {tid} ({t['task_type']}) is {t['state']}, not APPROVED")
        return t["result"]


def write_once(path: Path, obj: dict) -> str:
    """Write JSON to a new file; refuse to overwrite. Returns the SHA-256 of the bytes written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(obj, indent=1, sort_keys=True).encode()
    try:
        with open(path, "xb") as fh:
            fh.write(data)
    except FileExistsError as e:
        raise PermanentError(f"{path.name} already exists and is never overwritten") from e
    import hashlib
    return hashlib.sha256(data).hexdigest()


def file_sha(path: Path) -> str:
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _utc(ms: int | None) -> str | None:
    return None if ms is None else datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="minutes")


class NotOnline(LedgerError):
    """The worker has not passed its health checks in this run, so it accepts no work."""


class Worker:
    """Lifecycle: registered -> ``start`` (STARTING, health checks) -> IDLE/BUSY while online -> ``stop`` (STOPPED).

    A worker is online only after ``start`` ran every health check and all of them passed; a failed check leaves it
    UNHEALTHY and it refuses tasks. ``stop`` records a graceful shutdown. Each transition is a ledger event."""
    role = ""
    task_types: tuple[str, ...] = ()

    def __init__(self, name: str, ctx: DeptContext):
        self.name, self.ctx = name, ctx
        self.run_id: str | None = None
        self.current_task: str | None = None
        self.online = False
        self.last_health: dict | None = None
        ctx.ledger.register_worker(name, self.role, list(self.task_types))

    # ----------------------------------------------------------------------------------------- lifecycle
    def health_checks(self) -> dict:
        """Every value must be ``True`` for the worker to go online. Subclasses add role-specific checks."""
        rows = {w["name"]: w for w in self.ctx.ledger.workers()}
        est = self.ctx.estop.status()
        checks = {"registered_with_role": rows.get(self.name, {}).get("role") == self.role,
                  "emergency_stop_readable": isinstance(est.get("engaged"), bool)}
        checks.update(self.role_checks())
        return checks

    def role_checks(self) -> dict:
        return {}

    def start(self, run_id: str) -> bool:
        led = self.ctx.ledger
        self.run_id, self.online = run_id, False
        led.heartbeat(self.name, "STARTING")
        try:
            checks = self.health_checks()
        except Exception as e:  # noqa: BLE001 - a crashing check is a failed check, never a pass
            checks = {"health_check_raised": f"{type(e).__name__}: {e}"}
        self.last_health = checks
        if checks and all(v is True for v in checks.values()):
            led.mark_started(self.name, run_id, checks)
            self.online = True
        else:
            led.mark_unhealthy(self.name, run_id, checks)
        return self.online

    def stop(self, reason: str = "graceful shutdown") -> None:
        if self.run_id is not None:
            self.ctx.ledger.mark_stopped(self.name, self.run_id, reason)
        self.online = False

    def _probe_dir(self, d: Path) -> bool:
        d.mkdir(parents=True, exist_ok=True)
        probe = d / f".health_probe_{self.name}"
        probe.write_text("ok")
        ok = probe.read_text() == "ok"
        probe.unlink()
        return ok

    # -------------------------------------------------------------------------------------------- work
    def run_task(self, tid: str) -> str:
        """Run one assigned task to COMPLETED / QUEUED (retry) / FAILED / BLOCKED. Returns the new state."""
        if not self.online:
            raise NotOnline(f"{self.name} is not online (health checks not passed in this run)")
        led = self.ctx.ledger
        led.heartbeat(self.name, "BUSY")
        task = led.start(tid, self.name)
        self.current_task = tid
        try:
            if self.ctx.estop.is_engaged() and task["task_type"] not in ("validate_data", "publish"):
                raise Blocked("emergency stop engaged")
            result = self.handle(task["task_type"], task["payload"])
            led.complete(tid, self.name, result)
            state = "COMPLETED"
        except Blocked as e:
            state = led.fail(tid, self.name, f"BLOCKED: {e}", block=True)
        except (PermanentError, LedgerError, MessageRejected) as e:   # contract violations are never retried
            state = led.fail(tid, self.name, f"{type(e).__name__}: {e}", retryable=False)
        except Exception as e:  # noqa: BLE001 - transient: bounded retry by the ledger
            state = led.fail(tid, self.name, f"{type(e).__name__}: {e}", retryable=True)
        led.heartbeat(self.name, "IDLE")
        return state

    def handle(self, task_type: str, payload: dict) -> dict:  # pragma: no cover - abstract
        raise NotImplementedError


# ----------------------------------------------------------------------------------------- 1. market data
class MarketDataWorker(Worker):
    role, task_types = "market_data", ("validate_data",)

    def role_checks(self):
        d = self.ctx.data_root
        return {"capture_root_readable": d.is_dir() and os.access(d, os.R_OK)}

    def handle(self, task_type, p):
        out, issues, blocking = {}, [], []
        window = p.get("window_ms")
        for sym in p["symbols"]:
            try:
                d = self.ctx.dataset(sym, p.get("interval", "1h"))
            except Exception as e:  # noqa: BLE001
                blocking.append(f"{sym}: dataset failed verification: {type(e).__name__}: {e}")
                continue
            step = INTERVAL_MS[d.interval]
            in_window = [g for g in d.gaps if window and g[1] > window[0] and g[0] < window[1]]
            if in_window:
                blocking.append(f"{sym}: {len(in_window)} candle gaps inside the study window")
            if d.gaps:
                issues.append(f"{sym}: {len(d.gaps)} candle gaps in the capture (not filled)")
            ft = [f.time_ms for f in d.funding]
            fgaps = [(a, b) for a, b in zip(ft, ft[1:]) if b - a != HOUR_MS]
            if fgaps:
                issues.append(f"{sym}: {len(fgaps)} breaks in the hourly funding series")
            wgaps = [g for g in fgaps if window and g[1] > window[0] and g[0] < window[1]]
            if wgaps:
                issues.append(f"{sym}: {len(wgaps)} funding breaks inside the study window (reported, not filled)")
            div = None
            if d.mark:
                trade = {c.time_ms: c.close for c in d.candles}
                rel = [abs(m.close - trade[m.time_ms]) / trade[m.time_ms] for m in d.mark if m.time_ms in trade]
                div = max(rel) if rel else None
                if div is not None and div > 0.02:
                    issues.append(f"{sym}: mark/trade close divergence up to {div:.2%}")
            if not d.spec.tradeable or d.spec.suspended:
                blocking.append(f"{sym}: contract not tradeable or suspended in the captured instruments")
            last = d.candles[-1].time_ms + step
            out[sym] = {
                "candles": len(d.candles), "first_utc": _utc(d.candles[0].time_ms), "last_close_utc": _utc(last),
                "candle_gaps": len(d.gaps), "missing_bars": sum((b - a) // step - 1 for a, b in d.gaps),
                "funding_records": len(d.funding), "funding_first_utc": _utc(ft[0]), "funding_last_utc": _utc(ft[-1]),
                "funding_breaks": len(fgaps), "mark_candles": len(d.mark), "max_mark_trade_divergence": div,
                "spec": {"tick": d.spec.tick_size, "contract_size": d.spec.contract_size,
                         "tradeable": d.spec.tradeable, "suspended": d.spec.suspended,
                         "max_position": d.spec.max_position, "max_leverage_platform": d.spec.max_leverage()},
                "fee_schedule": d.fees.name, "fingerprint": d.fingerprint, "runs": d.runs,
                "data_age_hours": round((self.ctx.clock() * 1000 - last) / HOUR_MS, 1),
            }
        max_age = p.get("max_age_hours")
        if max_age is not None:                 # forward monitoring only; historical research windows have no limit
            for sym, v in out.items():
                if v["data_age_hours"] > max_age:
                    blocking.append(f"{sym}: feed stale - last candle {v['data_age_hours']} h old (limit {max_age} h)")
        result = {"symbols": out, "issues": issues, "blocking": blocking,
                  "fingerprints": {s: v["fingerprint"] for s, v in out.items()}}
        if blocking:
            self.ctx.ledger.send(self.name, "kraken-supervisor", "error_report",
                                 {"task_id": self.current_task, "error": "data quality blocking",
                                  "blocking": blocking}, self.current_task)
            raise Blocked("; ".join(blocking))
        return result


# --------------------------------------------------------------------------------------------- 2. funding
class FundingWorker(Worker):
    def role_checks(self):
        d = self.ctx.data_root
        return {"capture_root_readable": d.is_dir() and os.access(d, os.R_OK)}

    role, task_types = "funding", ("analyse_funding", "monitor_funding")

    def handle(self, task_type, p):
        if task_type == "monitor_funding":
            return self._monitor(p)
        start, end = s2.guard(p["period"])
        out, conditions = {}, []
        for sym in p["symbols"]:
            fund = [f for f in self.ctx.dataset(sym).funding if f.time_ms < end]   # never past the period end
            used = [f for f in fund if f.time_ms >= start]
            vals = sorted(f.relative for f in used)
            if len(vals) < 100:
                raise PermanentError(f"{sym}: only {len(vals)} funding records in {p['period']}")
            q = lambda x: vals[min(len(vals) - 1, int(x * len(vals)))]  # noqa: E731
            fi = s2.FundingIndex(fund)
            z = {t: s2.zscore(fi, t) for t in range(start, end, DAY_MS)}
            zv = [v for v in z.values() if v is not None]
            months = {}
            for f in used:
                m = _utc(f.time_ms)[:7]
                months.setdefault(m, []).append(f.relative)
            extreme = sum(abs(v) >= 2 for v in zv)
            out[sym] = {
                "records": len(vals), "max_record_utc": _utc(max(f.time_ms for f in fund)),
                "mean": statistics.fmean(vals), "stdev": statistics.pstdev(vals), "median": q(0.5),
                "p01": q(0.01), "p05": q(0.05), "p95": q(0.95), "p99": q(0.99),
                "share_positive": sum(v > 0 for v in vals) / len(vals),
                "annualised_mean": statistics.fmean(vals) * 24 * 365,
                "decision_days": len(z), "z_defined_days": len(zv), "z_extreme_days": extreme,
                "monthly_mean": {m: statistics.fmean(v) for m, v in sorted(months.items())},
                "regime_sign_changes": sum(1 for a, b in zip(list(months.values()), list(months.values())[1:])
                                           if (statistics.fmean(a) > 0) != (statistics.fmean(b) > 0)),
            }
            if extreme >= s2.MIN_ACTIVE_DAYS:
                conditions.append({"condition": "funding_extreme", "symbol": sym, "z_extreme_days": extreme})
        return {"period": p["period"], "period_end_utc": _utc(end), "symbols": out, "conditions": conditions,
                "uses_data_before": _utc(end)}

    def _monitor(self, p):
        out = {}
        for sym in p["symbols"]:
            fund = self.ctx.dataset(sym).funding
            fi = s2.FundingIndex(fund)
            last = fund[-1]
            # The frozen S2 rule decides at 00:00 UTC and needs funding within 2 h before that time. Evaluating the
            # NEXT midnight with data captured now is almost always undefined (that funding does not exist yet), so
            # report the most recent decision time the captured data can support, and say why when z is undefined.
            t_dec = last.time_ms // DAY_MS * DAY_MS
            z = s2.zscore(fi, t_dec)
            day = [f.relative for f in fund if f.time_ms > last.time_ms - DAY_MS]
            out[sym] = {"latest_utc": _utc(last.time_ms), "latest_relative": last.relative,
                        "latest_annualised": last.relative * 24 * 365, "mean_24h": statistics.fmean(day),
                        "z_decision_utc": _utc(t_dec), "z_at_last_decision": z,
                        "z_note": None if z is not None else self._z_note(fi, t_dec)}
        return {"monitoring_only": True, "note": "forward data; never used to generate or tune hypotheses",
                "symbols": out}

    @staticmethod
    def _z_note(fi, t_ms) -> str:
        """Why s2.zscore is undefined at t_ms (mirrors its guards; s2 itself is frozen and not changed)."""
        k = fi.before(t_ms)
        if k < 24:
            return "fewer than 24 funding records before the decision time"
        if fi.t[k - 1] < t_ms - 2 * 3600_000 or fi.t[k - 24] < t_ms - 30 * 3600_000:
            return "no funding in the 2 h before the decision time, or the last 24 records span more than 30 h"
        return "30-day baseline has a day with fewer than 20 funding records (gaps), or zero spread"


# ------------------------------------------------------------------------------------ 3. strategy research
class StrategyResearchWorker(Worker):
    def role_checks(self):
        digest = file_sha(Path(s2.__file__))
        return {"state_dir_writable": self._probe_dir(self.ctx.state_dir),
                "rules_module_hashable": len(digest) == 64}

    role, task_types = "strategy", ("propose_hypotheses", "preregister")

    def handle(self, task_type, p):
        if task_type == "propose_hypotheses":
            fr = self.ctx.approved_result(p["funding_task"])
            hyps = []
            for c in fr["conditions"]:
                for rule, tpl in s2.TEMPLATES.items():
                    if tpl["condition"] == c["condition"]:
                        hyps.append({"id": f"{rule}:{c['symbol']}", "rule": rule, "symbol": c["symbol"],
                                     "template": tpl})
            if not hyps:
                raise Blocked("no funding condition met the template threshold; nothing to pre-register")
            return {"hypotheses": hyps, "source": "fixed templates in research/s2.py (no free parameters)"}
        hyps = self.ctx.approved_result(p["proposal_task"])["hypotheses"]
        doc = {
            "study_id": p["study_id"], "created_utc": datetime.fromtimestamp(self.ctx.clock(), timezone.utc).isoformat(),
            "author_worker": self.name, "period": p["period"], "period_ms": list(s2.guard(p["period"])),
            "hypotheses": hyps, "rules_module": "kraken_perps/research/s2.py",
            "rules_module_sha256": file_sha(Path(s2.__file__)),
            "execution": {"interval": "1h", "equity": EQUITY, "costs": COSTS, "fee_schedule": "from capture (Pro)",
                          "leverage_policy": risk_mod.POLICY.max_leverage, "size_fraction": s2.SIZE_FRACTION,
                          "kill_switch": "disabled in research backtests; the risk review applies the policy limits"},
            "criteria": {"min_active_days": s2.MIN_ACTIVE_DAYS, "net_return_positive": ["BASE", "STRESS"],
                         "holm_adjusted_bootstrap_p_below": ALPHA, "min_sharpe": MIN_SHARPE,
                         "pass_means": "advance to CONFIRMATION 2026-08-01..2026-12-01; never 'profitable'"},
            "multiple_testing": f"Holm over all {len(hyps)} tests of this study",
        }
        path = self.ctx.registry_dir / f"{p['study_id']}.json"
        digest = write_once(path, doc)
        return {"path": str(path.relative_to(self.ctx.state_dir)), "sha256": digest, "tests": len(hyps)}


# ------------------------------------------------------------------------------------------- 4. backtest
def run_test(d: Dataset, rule: str, start: int, end: int, costs: dict, limits: RiskLimits,
             stop_check=None) -> dict:
    log: list = []
    strat = s2.make_strategy(rule, d.spec, d.funding, start, log)
    candles = [c for c in d.candles if start - 40 * DAY_MS <= c.time_ms < end]
    res = Simulator(d.spec, candles, d.interval, d.fees, d.funding, limits, EQUITY, costs["slippage_ticks"],
                    costs["half_spread_ticks"], stop_check=stop_check).run(strat)
    from ..research.s1 import closing_cost
    adj = closing_cost(res.metrics["open_qty"], candles[-1].close, d.spec, d.fees.tier_for(0).taker)
    rets = daily_returns(res.equity_curve, start, end, adj)
    total = math.prod(1 + r for r in rets) - 1
    active = sum(1 for _, dd in log if dd != 0)
    return {"daily_returns": rets, "total_return": total, "sharpe": sharpe(rets), "active_days": active,
            "decisions": log, "metrics": res.metrics,
            "fills": [[f.time_ms, f.qty, f.price, f.fee, f.reason] for f in res.fills],
            "equity_curve_sha256": sha256_of(res.equity_curve)}


class BacktestWorker(Worker):
    def role_checks(self):
        got = holm({"a": 0.01, "b": 0.04, "c": 0.03})
        exp = {"a": 0.03, "c": 0.06, "b": 0.06}
        return {"holm_selftest": all(abs(got[k] - exp[k]) < 1e-12 for k in exp)}

    role, task_types = "backtest", ("backtest", "paper_update")

    def handle(self, task_type, p):
        if task_type == "paper_update":
            from .paper import paper_update
            return paper_update(self.ctx, p)
        pre = self.ctx.approved_result(p["prereg_task"])
        path = self.ctx.state_dir / pre["path"]
        if file_sha(path) != pre["sha256"]:
            raise PermanentError("pre-registration file changed after registration")
        doc = json.loads(path.read_text())
        if doc["rules_module_sha256"] != file_sha(Path(s2.__file__)):
            raise PermanentError("rules module changed after pre-registration")
        start, end = s2.guard(doc["period"])
        limits = RiskLimits(max_leverage=risk_mod.POLICY.max_leverage, daily_loss_limit=1.0, max_drawdown_limit=1.0)
        tests, pvals = {}, {}
        for h in doc["hypotheses"]:
            d = self.ctx.dataset(h["symbol"])
            r = {k: run_test(d, h["rule"], start, end, c, limits) for k, c in COSTS.items()}
            base = r["BASE"]
            pvals[h["id"]] = block_bootstrap_p(base["daily_returns"])
            tests[h["id"]] = {"symbol": h["symbol"], "rule": h["rule"], "fingerprint": d.fingerprint,
                              "p_raw": pvals[h["id"]], **{k: v for k, v in r.items()}}
        adj = holm(pvals)
        crit = doc["criteria"]
        for tid, t in tests.items():
            t["p_holm"] = adj[tid]
            b, s = t["BASE"], t["STRESS"]
            checks = {"active_days": b["active_days"] >= crit["min_active_days"],
                      "net_positive_base": b["total_return"] > 0, "net_positive_stress": s["total_return"] > 0,
                      "holm_p": adj[tid] < crit["holm_adjusted_bootstrap_p_below"],
                      "sharpe": (b["sharpe"] if not math.isnan(b["sharpe"]) else -1) >= crit["min_sharpe"]}
            t["checks"] = checks
            t["verdict"] = ("INSUFFICIENT_DATA" if not checks["active_days"] else
                            "ADVANCE_TO_CONFIRMATION" if all(checks.values()) else "REJECTED")
        return {"study_id": doc["study_id"], "period": doc["period"], "prereg_sha256": pre["sha256"],
                "tests": tests, "advanced": [k for k, t in tests.items() if t["verdict"] == "ADVANCE_TO_CONFIRMATION"]}


# ------------------------------------------------------------------------------------------------ 5. risk
class RiskWorker(Worker):
    def role_checks(self):
        try:
            risk_mod.KrakenRiskPolicy(max_leverage=2.0)
            refused = False
        except ValueError:
            refused = True
        return {"policy_leverage_at_most_1x": risk_mod.POLICY.max_leverage <= 1.0,
                "policy_refuses_leverage_above_ceiling": refused, "policy_hash": len(risk_mod.POLICY.sha256) == 64}

    role, task_types = "risk", ("risk_review",)

    def handle(self, task_type, p):
        bt = self.ctx.approved_result(p["backtest_task"])
        out = {}
        for tid, t in bt["tests"].items():
            m = dict(t["BASE"]["metrics"])
            dec = risk_mod.review_backtest(m)
            rets = t["BASE"]["daily_returns"]
            worst_day = min(rets) if rets else 0.0
            out[tid] = {"approved": dec.approved, "reasons": list(dec.reasons),
                        "worst_day": worst_day,
                        "would_trip_daily_loss": worst_day <= -risk_mod.POLICY.daily_loss_limit,
                        "would_trip_drawdown": m["max_drawdown"] >= risk_mod.POLICY.max_drawdown_limit}
        eligible = [k for k in bt["advanced"] if out[k]["approved"]]
        return {"policy": risk_mod.POLICY.__dict__ | {"allowed_symbols": list(risk_mod.POLICY.allowed_symbols)},
                "policy_sha256": risk_mod.POLICY.sha256, "tests": out, "eligible_for_paper": eligible}


# ----------------------------------------------------------------------------------------------- 6. audit
class AuditWorker(Worker):
    def role_checks(self):
        return {"ledger_append_only": self.ctx.ledger.integrity()["ok"]}

    """Independent methodology audit, and the designated reviewer of every other worker's output."""
    role, task_types = "audit", ("audit",)

    def handle(self, task_type, p):
        led = self.ctx.ledger
        pre_t, bt_t = led.task(p["prereg_task"]), led.task(p["backtest_task"])
        data = self.ctx.approved_result(p["data_task"])
        pre = self.ctx.approved_result(p["prereg_task"])
        bt = self.ctx.approved_result(p["backtest_task"])
        risk = self.ctx.approved_result(p["risk_task"])
        checks = {}
        # ordering by the ledger's append-only event sequence (strict, independent of clock resolution)
        done_pre = [e["seq"] for e in led.events(p["prereg_task"]) if e["detail"].get("to") == "APPROVED"]
        start_bt = [e["seq"] for e in led.events(p["backtest_task"]) if e["detail"].get("to") == "RUNNING"]
        checks["prereg_before_backtest"] = bool(done_pre and start_bt and max(done_pre) < min(start_bt))
        path = self.ctx.state_dir / pre["path"]
        checks["prereg_file_unchanged"] = file_sha(path) == pre["sha256"] == bt["prereg_sha256"]
        doc = json.loads(path.read_text())
        checks["period_matches"] = bt["period"] == doc["period"] and list(s2.guard(doc["period"])) == doc["period_ms"]
        checks["templates_unmodified"] = all(h["template"] == s2.TEMPLATES[h["rule"]] for h in doc["hypotheses"])
        checks["data_fingerprints_match"] = all(t["fingerprint"] == data["fingerprints"][t["symbol"]]
                                                for t in bt["tests"].values())
        recompute, lookahead, verdicts = True, True, True
        pv = {}
        for tid, t in bt["tests"].items():
            b = t["BASE"]
            tot = math.prod(1 + r for r in b["daily_returns"]) - 1
            recompute &= math.isclose(tot, b["total_return"], rel_tol=1e-9, abs_tol=1e-12)
            pv[tid] = block_bootstrap_p(b["daily_returns"])
            recompute &= math.isclose(pv[tid], t["p_raw"], abs_tol=1e-12)
            recompute &= math.isclose(sum(f[3] for f in b["fills"]), b["metrics"]["fees"], rel_tol=1e-9, abs_tol=1e-9)
            d = self.ctx.dataset(t["symbol"])
            for when, got in b["decisions"][:: max(1, len(b["decisions"]) // 25)]:
                trunc = s2.FundingIndex([f for f in d.funding if f.time_ms < when])   # prefix only
                lookahead &= s2.signal(t["rule"], trunc, when) == got
            active_ok = b["active_days"] >= doc["criteria"]["min_active_days"]
            expect = ("INSUFFICIENT_DATA" if not active_ok else
                      "ADVANCE_TO_CONFIRMATION" if all(t["checks"].values()) else "REJECTED")
            verdicts &= expect == t["verdict"]
            verdicts &= (t["verdict"] != "ADVANCE_TO_CONFIRMATION") or t["p_holm"] < ALPHA
        adj = holm(pv)
        recompute &= all(math.isclose(adj[k], bt["tests"][k]["p_holm"], abs_tol=1e-12) for k in adj)
        checks["independent_recomputation"] = bool(recompute)
        checks["no_lookahead_in_decisions"] = bool(lookahead)
        checks["verdicts_follow_preregistered_criteria"] = bool(verdicts)
        checks["risk_policy_hash_current"] = risk["policy_sha256"] == risk_mod.POLICY.sha256
        checks["no_profitability_claim"] = "profitable" not in canonical(bt).lower()
        return {"checks": checks, "passed": all(checks.values()),
                "verdicts": {k: t["verdict"] for k, t in bt["tests"].items()},
                "eligible_for_paper": risk["eligible_for_paper"]}

    # ---- reviews of other workers' tasks -------------------------------------------------------------------
    def review_task(self, task: dict) -> tuple[bool, dict]:
        tt, r, p = task["task_type"], task["result"], task["payload"]
        if r is None:
            return False, {"reason": "no result"}
        if tt == "validate_data":
            ok = all(self.ctx.dataset(s).fingerprint == fp for s, fp in r["fingerprints"].items()) and not r["blocking"]
            return ok, {"check": "fingerprints re-derived from verified captures", "ok": ok}
        if tt == "analyse_funding":
            _, end = s2.guard(p["period"])
            ok = all(datetime.fromisoformat(v["max_record_utc"]).timestamp() * 1000 < end
                     for v in r["symbols"].values())
            return ok, {"check": "no funding record at or after the period end was used", "ok": ok}
        if tt == "propose_hypotheses":
            ok = all(h["rule"] in s2.TEMPLATES and h["template"] == s2.TEMPLATES[h["rule"]] for h in r["hypotheses"])
            return ok, {"check": "every hypothesis is an unmodified fixed template", "ok": ok}
        if tt == "preregister":
            path = self.ctx.state_dir / r["path"]
            doc = json.loads(path.read_text())
            ok = (file_sha(path) == r["sha256"] and bool(doc["criteria"]) and
                  all(h["template"] == s2.TEMPLATES[h["rule"]] for h in doc["hypotheses"]))
            return ok, {"check": "file hash, fixed templates and success criteria present", "ok": ok}
        if tt == "backtest":
            ok = set(r["tests"]) == {h["id"] for h in json.loads(
                (self.ctx.state_dir / self.ctx.approved_result(p["prereg_task"])["path"]).read_text())["hypotheses"]}
            return ok, {"check": "exactly the pre-registered tests were run (full audit follows)", "ok": ok}
        if tt == "risk_review":
            bt = self.ctx.approved_result(p["backtest_task"])
            ok = all(risk_mod.review_backtest(bt["tests"][k]["BASE"]["metrics"]).approved == v["approved"]
                     for k, v in r["tests"].items())
            return ok, {"check": "risk decisions re-derived from the deterministic engine", "ok": ok}
        if tt == "publish":
            ok = Path(self.ctx.state_dir / r["report_json"]).exists() and file_sha(
                self.ctx.state_dir / r["report_json"]) == r["report_sha256"]
            return ok, {"check": "published report exists and matches its hash", "ok": ok}
        if tt == "monitor_funding":
            ok = r.get("monitoring_only") is True
            return ok, {"check": "marked monitoring-only (never feeds hypothesis generation)", "ok": ok}
        if tt == "paper_update":
            ok = r["max_leverage_used"] <= risk_mod.POLICY.max_leverage + 1e-9 and r["liquidations"] == 0
            return ok, {"check": "paper books within the leverage policy and never liquidated", "ok": ok}
        return False, {"reason": f"no review procedure for {tt}"}


# ------------------------------------------------------------------------------------------ 7. supervisor
class SupervisorWorker(Worker):
    """Coordinates the pipeline. It publishes reports and reviews only the audit task's completeness."""
    role, task_types = "supervisor", ("publish",)

    REQUIRED_AUDIT_CHECKS = ("prereg_before_backtest", "prereg_file_unchanged", "period_matches",
                             "templates_unmodified", "data_fingerprints_match", "independent_recomputation",
                             "no_lookahead_in_decisions", "verdicts_follow_preregistered_criteria",
                             "risk_policy_hash_current", "no_profitability_claim")

    def role_checks(self):
        owner = {tt: cls.role for cls in WORKER_CLASSES for tt in cls.task_types}
        return {"ledger_append_only": self.ctx.ledger.integrity()["ok"],
                "no_self_review_route": all(owner[tt] != rv for tt, rv in REVIEWER.items()),
                "supervisor_never_reviews_research": all(rv != "supervisor" for tt, rv in REVIEWER.items()
                                                         if tt != "audit")}

    def review_task(self, task: dict) -> tuple[bool, dict]:
        if task["task_type"] != "audit":
            return False, {"reason": "the supervisor reviews only audit completeness"}
        r = task["result"] or {}
        missing = [c for c in self.REQUIRED_AUDIT_CHECKS if c not in r.get("checks", {})]
        ok = not missing and r.get("passed") is True
        return ok, {"check": "all required audit checks present and passed", "missing": missing, "ok": ok}

    def handle(self, task_type, p):
        led = self.ctx.ledger
        audit = self.ctx.approved_result(p["audit_task"])
        bt = self.ctx.approved_result(p["backtest_task"])
        fund = self.ctx.approved_result(p["funding_task"])
        risk = self.ctx.approved_result(p["risk_task"])
        stages = {k: {"task_id": v, "state": led.task(v)["state"], "result_sha256": led.task(v)["result_sha256"],
                      "reviewer": led.task(v)["reviewer"]} for k, v in p["stages"].items()}
        summary = {tid: {"verdict": t["verdict"], "active_days": t["BASE"]["active_days"],
                         "net_return_base": t["BASE"]["total_return"], "net_return_stress": t["STRESS"]["total_return"],
                         "sharpe_base": t["BASE"]["sharpe"], "p_raw": t["p_raw"], "p_holm": t["p_holm"],
                         "max_drawdown": t["BASE"]["metrics"]["max_drawdown"],
                         "fees": t["BASE"]["metrics"]["fees"], "funding": t["BASE"]["metrics"]["funding"],
                         "max_leverage_used": t["BASE"]["metrics"]["max_leverage_used"],
                         "risk_approved": risk["tests"][tid]["approved"]} for tid, t in bt["tests"].items()}
        report = {"study_id": bt["study_id"], "period": bt["period"], "prereg_sha256": bt["prereg_sha256"],
                  "published_utc": datetime.fromtimestamp(self.ctx.clock(), timezone.utc).isoformat(),
                  "funding_conditions": fund["conditions"], "tests": summary, "audit": audit["checks"],
                  "advanced_to_confirmation": bt["advanced"], "eligible_for_paper": risk["eligible_for_paper"],
                  "stages": stages,
                  "statement": ("Research result only. A test that advances needs the unused CONFIRMATION window "
                                "and a forward paper period; nothing here is evidence of profitability.")}
        path = self.ctx.reports_dir / f"{bt['study_id']}_report.json"
        digest = write_once(path, report)
        return {"report_json": str(path.relative_to(self.ctx.state_dir)), "report_sha256": digest,
                "advanced": bt["advanced"]}


WORKER_CLASSES = (MarketDataWorker, FundingWorker, StrategyResearchWorker, BacktestWorker, RiskWorker,
                  AuditWorker, SupervisorWorker)
WORKER_NAMES = {MarketDataWorker: "kraken-market-data", FundingWorker: "kraken-funding",
                StrategyResearchWorker: "kraken-strategy", BacktestWorker: "kraken-backtest",
                RiskWorker: "kraken-risk", AuditWorker: "kraken-audit", SupervisorWorker: "kraken-supervisor"}
REVIEWER = {"validate_data": "audit", "analyse_funding": "audit", "monitor_funding": "audit",
            "propose_hypotheses": "audit", "preregister": "audit", "backtest": "audit", "risk_review": "audit",
            "audit": "supervisor", "publish": "audit", "paper_update": "audit"}
