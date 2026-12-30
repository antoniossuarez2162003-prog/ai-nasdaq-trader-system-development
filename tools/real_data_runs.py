"""Real-data research orchestration (run on the machine holding the data).

Usage:  python tools/real_data_runs.py STAGE [--confirm-holdout]
Stages: validate, parity, frozen, impact, dev, val, ml, exploratory, holdout, integrity, all-pre-holdout
Outputs: unified_trader/reports/real/*.json|csv|html. Original project files are only READ.
"""
from __future__ import annotations

import ast
import contextlib
import dataclasses
import csv
import hashlib
import importlib.util
import io
import json
import os
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent          # unified_trader/
ROOT = HERE.parent                                      # original project root (read-only)
sys.path.insert(0, str(HERE / "src"))
sys.path.insert(0, str(HERE / "tests"))
OUT = HERE / "reports" / "real"
OUT.mkdir(parents=True, exist_ok=True)

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from nasdaq_trader.backtest.engine import run_backtest  # noqa: E402
from nasdaq_trader.contracts import MNQ  # noqa: E402
from nasdaq_trader.data.loader import load_ninjatrader, portable_path, restore_tick_precision  # noqa: E402
from nasdaq_trader.data.registry import DATASETS, split  # noqa: E402
from nasdaq_trader.data.validation import validate  # noqa: E402
from nasdaq_trader.execution.sim_broker import CostModel, FillModel  # noqa: E402
from nasdaq_trader.risk.profiles import PROFILES  # noqa: E402
from nasdaq_trader.stats.metrics import compute_metrics  # noqa: E402
from nasdaq_trader.strategies.ema_v5 import EmaV5  # noqa: E402
from nasdaq_trader.strategies.ict_mtf import IctMtf  # noqa: E402

FROZEN_DOC = {  # PROJECT_STATE.md (zero commission, 1-tick slippage)
    ("V5", 2.0): (235, 1636.50, 1.36), ("V5", 3.0): (219, 2480.00, 1.52),
    ("V5B", 2.0): (215, 1796.00, 1.43), ("V5B", 3.0): (201, 2656.50, 1.62),
    ("V5C", 2.0): (59, 1323.50, 2.66), ("V5C", 3.0): (57, 2091.00, 3.48),
}
LEGACY_MODULE = {"V5": "ema_experimental_v5", "V5B": "ema_experimental_v5b", "V5C": "ema_experimental_v5c"}
_CACHE: dict = {}
PRECISION_REPAIRS: dict = {}


def log(*a):
    msg = " ".join(str(x) for x in a)
    print(msg, flush=True)
    with open(OUT / "run_log.txt", "a", encoding="utf-8") as fh:
        fh.write(f"{pd.Timestamp.now(tz='UTC'):%Y-%m-%d %H:%M:%S} {msg}\n")


def dump(name, obj):
    (OUT / name).write_text(json.dumps(obj, indent=1, default=str), encoding="utf-8")
    log(f"wrote {name}")


def load(key):
    if key not in _CACHE:
        spec = DATASETS[key]
        inst = "NQ" if spec.kind == "NQ_PROXY" else "MNQ"
        df, prov = load_ninjatrader(ROOT / spec.path, instrument=inst, kind=spec.kind, notes=spec.notes)
        if spec.kind == "NQ_PROXY":
            # source printed quarter-tick prices with 1 decimal (25625.25 -> 25625.2); restore exactly or fail
            raw_rep = validate(df, MNQ)
            df, rep = restore_tick_precision(df, tick=MNQ.tick_size, decimals=1)
            rep["raw_validation_errors"] = raw_rep.errors
            PRECISION_REPAIRS[key] = rep
            prov = dataclasses.replace(prov, notes=tuple(prov.notes) + (
                f"PRICE PRECISION RESTORED: {rep['corrected']} of {rep['prices']} prices snapped to the "
                f"{MNQ.tick_size} grid (max correction {rep['max_correction_points']:.2f} pt); raw file unchanged",))
        _CACHE[key] = (df, prov)
    return _CACHE[key]


def window(df, split_name, warmup_days=0):
    s = split(split_name)
    a, b = pd.Timestamp(s.start_utc), pd.Timestamp(s.end_utc)
    return df[(df.index >= a - pd.Timedelta(days=warmup_days)) & (df.index < b)], a, b


# ------------------------------------------------------------------ validate
def stage_validate():
    out = {}
    for key in DATASETS:
        try:
            df, prov = load(key)
            rep = validate(df, MNQ)
            out[key] = {"provenance": prov.to_dict(), "passed": rep.passed, "errors": rep.errors, "warnings": rep.warnings,
                        "gaps_by_category": rep.gaps_by_category, "stats": rep.stats,
                        "gap_details_non_scheduled": [g for g in rep.gap_details if g.get("category") not in ("MAINTENANCE", "WEEKEND")][:60],
                        "outliers": rep.outliers[:60]}
            log(key, "rows", len(df), "passed", rep.passed, rep.errors[:3])
        except Exception as e:
            out[key] = {"error": repr(e), "trace": traceback.format_exc()[-1500:]}
            log(key, "ERROR", repr(e))
    # overlap comparison frozen-main vs extended file
    try:
        a, _ = load("MNQZ26_MAIN_FROZEN")
        b, _ = load("MNQZ26_EXT")
        common = a.index.intersection(b.index)
        cols = ["open", "high", "low", "close", "volume"]
        diff = (a.loc[common, cols] != b.loc[common, cols]).any(axis=1)
        out["OVERLAP_MAIN_vs_EXT"] = {"common_rows": len(common), "rows_differing": int(diff.sum()),
                                      "examples": [str(t) for t in common[diff.to_numpy()][:25]],
                                      "main_only": len(a.index.difference(b.index)), "ext_only": len(b.index.difference(a.index))}
    except Exception as e:
        out["OVERLAP_MAIN_vs_EXT"] = {"error": repr(e)}
    # NQ proxy: look for roll discontinuities (large bar-to-bar open/close jumps)
    try:
        q, _ = load("NQ_PROXY_DEC26")
        jump = (q["open"] - q["close"].shift(1)).abs()
        top = jump.sort_values(ascending=False).head(10)
        out["NQ_PROXY_LARGEST_OPEN_GAPS"] = [{"time": str(t), "gap_points": float(v)} for t, v in top.items()]
    except Exception as e:
        out["NQ_PROXY_LARGEST_OPEN_GAPS"] = {"error": repr(e)}
    out["PRECISION_REPAIRS"] = PRECISION_REPAIRS
    dump("data_validation.json", out)


# ------------------------------------------------------------------ originals (read-only, import-safety checked)
SAFE_NODES = (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.ClassDef, ast.Assign, ast.AnnAssign, ast.Expr)


def import_safe(path: Path) -> tuple[bool, str]:
    tree = ast.parse(path.read_text(encoding="utf-8-sig", errors="replace"))  # originals may carry a UTF-8 BOM
    for node in tree.body:
        if isinstance(node, ast.If) and "__name__" in ast.dump(node.test):
            continue
        if isinstance(node, ast.Expr) and not isinstance(node.value, ast.Constant):
            return False, f"module-level call at line {node.lineno}"
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and any(isinstance(n, ast.Call) for n in ast.walk(node)):
            # allow simple constant constructors only
            calls = [n.func for n in ast.walk(node) if isinstance(n, ast.Call)]
            if any(not (isinstance(f, ast.Attribute) and f.attr in ("Timedelta",)) for f in calls):
                return False, f"module-level call in assignment at line {node.lineno}"
        if not isinstance(node, SAFE_NODES):
            return False, f"module-level {type(node).__name__} at line {node.lineno}"
    return True, "only definitions at module level"


def import_original(relpath: str, modname: str):
    p = ROOT / relpath
    ok, why = import_safe(p)
    if not ok:
        raise RuntimeError(f"NOT_IMPORT_SAFE {relpath}: {why}")
    if str(ROOT) not in sys.path:
        sys.path.append(str(ROOT))   # appended: our own packages keep priority
    spec = importlib.util.spec_from_file_location(modname, p)
    mod = importlib.util.module_from_spec(spec)
    cwd = os.getcwd()
    work = HERE / "work" / "orig_cwd"
    work.mkdir(parents=True, exist_ok=True)
    try:
        os.chdir(work)  # any relative write lands in a scratch folder, never in the original tree
        with contextlib.redirect_stdout(io.StringIO()):
            spec.loader.exec_module(mod)
    finally:
        os.chdir(cwd)
    return mod


def orig_signals_df(df):
    """Adapter: originals use the same NinjaTrader bar-close UTC frame (verified in parity stage)."""
    return df.copy()


def stage_parity():
    df, prov = load("MNQZ26_MAIN_FROZEN")
    from legacy_reference import legacy_ema_v5, legacy_ict  # verbatim copies
    res = {"dataset_sha256": prov.sha256}
    # original loader vs ours
    try:
        dl = import_original("data_loader.py", "orig_data_loader")
        with contextlib.redirect_stdout(io.StringIO()):
            odf = dl.load_ninjatrader_data(str(ROOT / DATASETS["MNQZ26_MAIN_FROZEN"].path))
        same_idx = len(odf) == len(df)
        info = {"rows_original_loader": len(odf), "rows_v2_loader": len(df), "same_length": same_idx,
                "original_index_tz": str(getattr(odf.index, "tz", None)), "original_columns": list(map(str, odf.columns))}
        try:
            oi = pd.DatetimeIndex(odf.index)
            oi = oi.tz_localize("UTC") if oi.tz is None else oi.tz_convert("UTC")
            info["index_equal"] = bool((oi == df.index).all()) if same_idx else False
            info["ohlc_equal"] = bool(np.allclose(odf[["open", "high", "low", "close"]].to_numpy(float),
                                                  df[["open", "high", "low", "close"]].to_numpy(float), rtol=0, atol=0)) if same_idx else False
        except Exception as e:
            info["compare_error"] = repr(e)
        res["loader"] = info
    except Exception as e:
        res["loader"] = {"error": repr(e)}
        odf = None
    for v, hf in (("V5", None), ("V5B", "B"), ("V5C", "C")):
        r = {}
        port = [(s.time, s.direction, s.stop) for s in EmaV5(v, mode="faithful").generate(df)]
        ref = [(x["signal_time"], 1 if x["direction"] == "BUY" else -1, x["stop"]) for x in legacy_ema_v5.generate_signals(df, hour_filter=hf)]
        r["port_signals"], r["reference_copy_signals"] = len(port), len(ref)
        r["port_equals_reference_copy"] = port == ref
        try:
            mod = import_original(f"strategies/{LEGACY_MODULE[v]}.py", f"orig_{v}")
            with contextlib.redirect_stdout(io.StringIO()):
                osig = mod.generate_signals(odf if odf is not None else orig_signals_df(df))
            keyset = []
            for x in osig:
                t = pd.Timestamp(x["signal_time"])
                t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
                keyset.append((t, 1 if x["direction"] == "BUY" else -1, float(x["stop"])))
            r["original_signals"] = len(keyset)
            r["port_equals_original"] = keyset == port
            if keyset != port:
                sp, so = set(port), set(keyset)
                r["only_in_port"] = [str(k) for k in sorted(sp - so)[:10]]
                r["only_in_original"] = [str(k) for k in sorted(so - sp)[:10]]
        except Exception as e:
            r["original_error"] = repr(e)[:500]
        res[v] = r
        log("parity", v, {k: r[k] for k in r if not isinstance(r[k], list)})
    # ICT: legacy-timeframe faithful port vs verbatim loop copy (slow loop: first 12 days)
    sub = df[df.index < df.index[0] + pd.Timedelta(days=12)]
    t0 = time.time()
    ref = legacy_ict.signals(sub)
    port = [(s.time, s.direction, s.stop) for s in IctMtf(tf_mode="legacy", mode="faithful").generate(sub)]
    res["ICT_first_12_days"] = {"reference_signals": len(ref), "port_signals": len(port), "equal": ref == port,
                                "seconds": round(time.time() - t0, 1)}
    log("parity ICT", res["ICT_first_12_days"])
    dump("legacy_parity.json", res)


# ------------------------------------------------------------------ frozen reproduction & look-ahead/cost impact
def bt(df, sigs, costs, fills, rr):
    r = run_backtest(df, sigs, PROFILES["RESEARCH_1LOT"], costs=costs, fills=fills, rr_override=rr, journal_decisions=False)
    m = compute_metrics(r.trades)
    return r, m


def stage_frozen():
    df, prov = load("MNQZ26_MAIN_FROZEN")
    rows = []
    for (v, rr), (n_doc, pnl_doc, pf_doc) in FROZEN_DOC.items():
        sigs = EmaV5(v, mode="faithful").generate(df)
        r, m = bt(df, sigs, CostModel.legacy(), FillModel.legacy(), rr)
        row = {"variant": v, "rr": rr, "doc_trades": n_doc, "doc_net": pnl_doc, "doc_pf": pf_doc,
               "v2_trades": m["trades"], "v2_net": round(m["net_pnl"], 2), "v2_pf": round(m["profit_factor"], 2),
               "reproduced": m["trades"] == n_doc and abs(m["net_pnl"] - pnl_doc) < 0.01}
        # also through the verbatim legacy executor
        try:
            from legacy_reference import legacy_ema_exec, legacy_ema_v5
            ls = legacy_ema_v5.generate_signals(df, hour_filter={"V5": None, "V5B": "B", "V5C": "C"}[v])
            pos = {t: k for k, t in enumerate(df.index)}
            ls = [{**x, "entry_candle": pos[x["signal_time"]] + 1} for x in ls]
            lt = legacy_ema_exec.run_one_rr(df, ls, rr)
            row["legacy_copy_trades"], row["legacy_copy_net"] = len(lt), round(sum(t["net_pnl"] for t in lt), 2)
        except Exception as e:
            row["legacy_copy_error"] = repr(e)[:300]
        try:
            ob = import_original(f"ema_{'v5' if v == 'V5' else v.lower()}_backtester.py", f"orig_bt_{v}")
            om = import_original(f"strategies/{LEGACY_MODULE[v]}.py", f"orig_s_{v}")
            with contextlib.redirect_stdout(io.StringIO()):
                ot = ob.run_one_rr(df.copy(), om.generate_signals(df.copy()), rr)
            row["original_trades"] = len(ot)
            row["original_net"] = round(float(sum(t["net_pnl"] for t in ot)), 2)
        except Exception as e:
            row["original_error"] = repr(e)[:300]
        rows.append(row)
        log("frozen", row)
    dump("frozen_reproduction.json", {"dataset_sha256": prov.sha256, "rows": rows})


def stage_impact():
    """Effect of (a) removing the V5 look-ahead and (b) realistic costs/fills, on the frozen dataset."""
    df, prov = load("MNQZ26_MAIN_FROZEN")
    base = CostModel()
    rows = []
    for v in ("V5", "V5B", "V5C"):
        for rr in (2.0, 3.0):
            for label, mode, costs, fills in (("faithful_legacy_costs", "faithful", CostModel.legacy(), FillModel.legacy()),
                                              ("causal_legacy_costs", "causal", CostModel.legacy(), FillModel.legacy()),
                                              ("causal_base_costs", "causal", base, FillModel()),
                                              ("causal_stress_costs", "causal", CostModel(1.5, 2, 2, 1), FillModel())):
                sigs = EmaV5(v, mode=mode).generate(df)
                _, m = bt(df, sigs, costs, fills, rr)
                rows.append({"variant": v, "rr": rr, "config": label, "trades": m["trades"], "net": round(m["net_pnl"], 2),
                             "pf": round(m["profit_factor"], 3), "exp_r": round(m["expectancy_r"], 3),
                             "max_dd": round(m["max_drawdown_usd"], 2)})
                log("impact", rows[-1])
    dump("lookahead_cost_impact.json", {"dataset_sha256": prov.sha256, "rows": rows})


# ------------------------------------------------------------------ research suites
def _suite(split_name, dataset, label, warmup_days=21):
    from nasdaq_trader.dashboard.report import render
    from nasdaq_trader.research.runner import research_suite
    from nasdaq_trader.strategies.registry import research_strategies
    df_all, prov = load(dataset)
    df, a, b = window(df_all, split_name, warmup_days)
    res = research_suite(research_strategies(), df, a, b, label, mc_runs=10_000, wf_folds=6 if label != "VAL" else 2, log=log)
    t = res["table"]
    t.to_csv(OUT / f"research_{label}.csv", index=False)
    detail = {}
    for name, ev in res["evals"].items():
        base = ev["base"]
        detail[name] = {"metrics": base.metrics, "tests": base.tests, "stress_metrics": ev["stress"].metrics, "walk_forward": ev["wf"],
                        "monte_carlo": ev["mc"], "blocked": base.blocked}
        if len(base.trades):
            base.trades.assign(dataset_sha256=prov.sha256).to_csv(OUT / f"trades_{label}_{name}.csv", index=False)
    dump(f"research_{label}.json", {"dataset": portable_path(dataset), "sha256": prov.sha256, "window": [str(a), str(b)], "detail": detail})
    trades = pd.concat([ev["base"].trades for ev in res["evals"].values() if len(ev["base"].trades)], ignore_index=True)
    m = compute_metrics(trades) if len(trades) else {"trades": 0}
    (OUT / f"dashboard_{label}.html").write_text(render(
        f"Research {label}: all hypotheses (pooled trades shown; not a portfolio)", m, trades, None,
        {"dataset": portable_path(dataset), "sha256": prov.sha256, "kind": prov.kind, "window": f"{a} → {b}"}, research_table=t), encoding="utf-8")
    return res


def stage_dev():
    res = _suite("DEV_2026", "MNQZ26_EXT", "DEV")
    from nasdaq_trader.research.runner import walk_forward_rr_selection
    df_all, _ = load("MNQZ26_EXT")
    df, a, b = window(df_all, "DEV_2026", 21)
    rr_sel = {}
    for v in ("V5B", "V5C"):
        rr_sel[f"EMA_{v}"] = walk_forward_rr_selection(lambda rr, v=v: EmaV5(v, mode="causal", reward_risk=rr), df, a, b, n_folds=4)
    dump("walk_forward_rr_selection_DEV.json", rr_sel)
    return res


def stage_val():
    return _suite("VAL_2026", "MNQZ26_EXT", "VAL")


def stage_exploratory():
    return _suite("EXPLORATORY_2025", "MNQU25", "EXPLORATORY_2025")


def screening():
    dev = json.loads((OUT / "research_DEV.json").read_text())["detail"]
    val = json.loads((OUT / "research_VAL.json").read_text())["detail"]
    out = []
    for name, d in dev.items():
        m, s, wf = d["metrics"], d["stress_metrics"], d["walk_forward"]
        folds = [f for f in wf["folds"] if f["trades"] > 0]
        pos = sum(f["net_pnl"] > 0 for f in folds)
        v = val.get(name, {}).get("metrics", {"net_pnl": 0, "trades": 0})
        checks = {"dev_trades>=30": m["trades"] >= 30, "dev_net>0": m.get("net_pnl", 0) > 0,
                  "dev_pf>=1.10": (m.get("profit_factor") or 0) >= 1.10, "dev_stress_net>0": s.get("net_pnl", 0) > 0,
                  "dev_wf>=4_positive": pos >= 4, "val_net>=0": v.get("net_pnl", 0) >= 0}
        prior = name in ("EMA_V5B", "EMA_V5C")
        out.append({"strategy": name, **checks, "passes": all(checks.values()), "prior_hypothesis": prior,
                    "holdout_candidate": all(checks.values()) or prior})
    dump("screening.json", out)
    return out


def stage_ml():
    from nasdaq_trader.engines.bias import DirectionalBias
    from nasdaq_trader.ml.compare import compare_models
    from nasdaq_trader.research.features import signal_features
    from nasdaq_trader.research.scoring import SetupScorer
    from nasdaq_trader.strategies.context import FeatureContext
    from nasdaq_trader.strategies.registry import research_strategies
    from nasdaq_trader.data.timeframes import resample
    df_all, prov = load("MNQZ26_EXT")
    dev_s, val_s = split("DEV_2026"), split("VAL_2026")
    df = df_all[df_all.index < pd.Timestamp(val_s.end_utc)]
    ctx = FeatureContext.build(df)
    out = {"scorer": {}, "model_comparison": {}}
    for s in research_strategies():
        sigs = s.generate(df, ctx=ctx) if hasattr(s, "_run") else s.generate(df)
        r = run_backtest(df, [x for x in sigs if x.time >= pd.Timestamp(dev_s.start_utc)], PROFILES["RESEARCH_1LOT"],
                         costs=CostModel(), fills=FillModel(), journal_decisions=False)
        t = r.trades
        if len(t) < 40:
            out["scorer"][s.name] = {"status": "TOO_FEW_TRADES", "trades": len(t)}
            continue
        smap = {x.time: x for x in sigs}
        X = signal_features(ctx, [smap[st] for st in t["signal_time"]])
        is_dev = (t["signal_time"] < pd.Timestamp(dev_s.end_utc)).to_numpy()
        sc = SetupScorer().fit(X[is_dev], t["r_multiple"][is_dev])
        out["scorer"][s.name] = {"status": sc.status, "train_n": int(is_dev.sum()), "weights": sc.weights(),
                                 "val_eval": sc.evaluate(X[~is_dev], t["r_multiple"][~is_dev]) if (~is_dev).sum() else None,
                                 "dev_in_sample": sc.evaluate(X[is_dev], t["r_multiple"][is_dev])}
        y = (t["r_multiple"][is_dev].to_numpy() > 0).astype(float)
        if is_dev.sum() >= 150:
            out["model_comparison"][s.name] = compare_models(np.nan_to_num(X[is_dev].to_numpy(float)), y, n_folds=4, embargo=3)
        log("ml", s.name, out["scorer"][s.name]["status"], out["model_comparison"].get(s.name, {}).get("verdict"))
    h1, h4 = resample(df, "1h"), resample(df, "4h")
    try:
        out["directional_bias_1h"] = DirectionalBias().fit_evaluate(h1, h4, train_end=pd.Timestamp(dev_s.end_utc),
                                                                     test_end=pd.Timestamp(val_s.end_utc))
    except Exception as e:
        out["directional_bias_1h"] = {"error": repr(e)}
    dump("ml_scoring.json", out)


# ------------------------------------------------------------------ holdout (once)
def _evaluate_candidates(df, a, b, cands):
    """Pre-registered holdout evaluation (PREREGISTRATION.md section 5) of the candidates on [a, b)."""
    from nasdaq_trader.research.runner import STRESS_COSTS, evaluate_window, walk_forward
    from nasdaq_trader.stats import inference as inf
    from nasdaq_trader.strategies.context import FeatureContext
    from nasdaq_trader.strategies.registry import research_strategies
    ctx = FeatureContext.build(df)
    rows, trades = [], {}
    for s in research_strategies():
        if s.name not in cands:
            continue
        sigs = s.generate(df, ctx=ctx) if hasattr(s, "_run") else s.generate(df)
        e = evaluate_window(s, df, a, b, signals=sigs)
        st = evaluate_window(s, df, a, b, signals=sigs, costs=STRESS_COSTS)
        wf = walk_forward(s, df, a, b, 4, signals=sigs)
        trades[s.name] = e.trades
        rows.append({"strategy": s.name, "trades": e.metrics["trades"], "net_pnl": e.metrics["net_pnl"],
                     "expectancy_usd": e.metrics.get("expectancy_usd", 0), "pf": e.metrics.get("profit_factor", 0),
                     "stress_net": st.metrics["net_pnl"], "wf_pos_share": wf["positive_share"],
                     "p_raw": e.tests.get("p_boot_mean_pnl", 1.0), "ci_expectancy": e.tests.get("ci_expectancy_usd")})
    t = pd.DataFrame(rows)
    if len(t):
        t["p_holm"] = inf.holm(t["p_raw"].fillna(1.0).tolist())
        t["ACCEPTED"] = ((t["trades"] >= 30) & (t["expectancy_usd"] > 0) & (t["stress_net"] > 0) & (t["pf"] > 1.2)
                         & (t["p_holm"] < 0.05) & (t["wf_pos_share"] >= 0.6))
    return t, trades


HOLDOUT_WARMUP_DAYS = 21          # same warm-up as the DEV/VAL suites (PREREGISTRATION.md amendment A3)


def _warm_window(eval_key, split_name):
    """Evaluation frame for a pre-registered window: indicator warm-up from the in-sample MNQ Dec-26 bars
    before the window, then the window's own bars. Only [a, b) is evaluated (evaluate_window/walk_forward)."""
    from nasdaq_trader.research.holdout import warmup_frame
    warm_src, warm_prov = load("MNQZ26_EXT")
    eval_src, eval_prov = load(eval_key)
    s = split(split_name)
    a, b = pd.Timestamp(s.start_utc), pd.Timestamp(s.end_utc)
    df, info = warmup_frame(warm_src, eval_src, a, b, HOLDOUT_WARMUP_DAYS)
    info.update({"warmup_days": HOLDOUT_WARMUP_DAYS, "warm_dataset": "MNQZ26_EXT", "warm_sha256": warm_prov.sha256,
                 "eval_dataset": eval_key, "eval_sha256": eval_prov.sha256})
    return df, a, b, info


def stage_holdout_dryrun():
    """Exercise the exact holdout code path on the VAL window (no holdout prices or results are read) so that
    the one-shot holdout cannot fail on a code error after its lock is written."""
    cands = [r["strategy"] for r in screening() if r["holdout_candidate"]]
    df, a, b, info = _warm_window("MNQZ26_EXT", "VAL_2026")
    t, _ = _evaluate_candidates(df, a, b, cands)
    ext, _ = load("MNQZ26_EXT")                       # structural preflight only: columns, dtypes, timezone
    proxy, _ = load("NQ_PROXY_DEC26")
    preflight = {"columns_equal": list(ext.columns) == list(proxy.columns),
                 "dtypes_equal": [str(d) for d in ext.dtypes] == [str(d) for d in proxy.dtypes],
                 "tz_equal": str(ext.index.tz) == str(proxy.index.tz)}
    dump("holdout_dryrun_on_VAL.json", {"note": "code-path check only; VAL data, not the holdout",
                                        "window": [str(a), str(b)], "warmup": info, "candidates": cands,
                                        "holdout_structural_preflight": preflight,
                                        "rows": t.to_dict(orient="records")})
    if not all(preflight.values()):
        raise SystemExit(f"holdout preflight failed: {preflight}")


def stage_holdout(confirm: bool):
    flag = OUT / "HOLDOUT_EVALUATED.lock"
    if flag.exists():
        raise SystemExit("Holdout already evaluated once; refusing to look again (see PREREGISTRATION.md).")
    if not confirm:
        raise SystemExit("Pass --confirm-holdout to evaluate the holdout (one time only).")
    cands = [r["strategy"] for r in screening() if r["holdout_candidate"]]
    df, a, b, info = _warm_window("NQ_PROXY_DEC26", "HOLDOUT_NQ_PROXY")   # data/frame errors stop before the lock
    flag.write_text(json.dumps({"time": str(pd.Timestamp.now(tz="UTC")), "candidates": cands}))
    try:
        t, trades = _evaluate_candidates(df, a, b, cands)
    except Exception:
        with flag.open("a", encoding="utf-8") as fh:     # a failure after the lock stays on record
            fh.write("\nFAILED:\n" + traceback.format_exc())
        raise
    for name, tr in trades.items():
        if len(tr):
            tr.to_csv(OUT / f"trades_HOLDOUT_{name}.csv", index=False)
    t.to_csv(OUT / "holdout_results.csv", index=False)
    dump("holdout_results.json", {"window": [str(a), str(b)], "warmup": info, "candidates": cands,
                                  "rows": t.to_dict(orient="records")})


# ------------------------------------------------------------------ funnel (diagnostic, DEV only)
def stage_funnel():
    """Why do candidate setups not become signals? Counts per strategy on DEV (no holdout data)."""
    from nasdaq_trader.strategies.context import FeatureContext
    from nasdaq_trader.strategies.registry import research_strategies
    df, _ = load("MNQZ26_EXT")
    w, a, b = window(df, "DEV_2026", warmup_days=21)
    ctx = FeatureContext.build(w)
    out = {}
    for strat in research_strategies():
        if not hasattr(strat, "_run"):
            continue
        sigs = strat.generate(w, ctx=ctx)
        in_window = [x for x in sigs if a <= x.time < b]
        st = {why: ctx.emit_stats[(strat.name, why)]
              for why in ("EMITTED", "STOP_TOO_TIGHT", "STOP_TOO_WIDE", "TARGET_BELOW_1R", "BEYOND_DATA")}
        wide = ctx.rejected_risk_points[(strat.name, "STOP_TOO_WIDE")]
        st["signals_after_dedup_incl_warmup"] = len(sigs)
        st["signals_in_dev_window"] = len(in_window)
        st["rejected_wide_risk_points_q25_50_75"] = (
            [round(float(q), 2) for q in np.quantile(wide, [0.25, 0.5, 0.75])] if wide else [])
        out[strat.name] = st
        log("[FUNNEL]", strat.name, st)
    dump("strategy_funnel_dev.json", {"window": [str(a), str(b)], "note": "counts include the 21-day warm-up",
                                      "strategies": out})


# ------------------------------------------------------------------ integrity
def stage_integrity():
    man = HERE / "audit" / "ORIGINAL_FILE_MANIFEST_SHA256.csv"
    changed, missing, n = [], [], 0
    with open(man, encoding="utf-8-sig") as fh:
        rd = csv.DictReader(fh)
        for row in rd:
            n += 1
            keys = {k.lower(): v for k, v in row.items()}
            rel = keys.get("relative_path") or keys.get("relativepath") or keys.get("path") or keys.get("file")
            want = (keys.get("sha256") or keys.get("hash") or "").lower()
            p = ROOT / rel if rel and not os.path.isabs(rel) else Path(rel)
            if not p.exists():
                missing.append(rel)
                continue
            h = hashlib.sha256(p.read_bytes()).hexdigest()
            if h != want:
                changed.append(rel)
    dump("original_integrity.json", {"files_in_manifest": n, "changed": changed, "missing": missing,
                                     "verdict": "UNCHANGED" if not changed and not missing else "CHANGED_OR_MISSING"})


# ------------------------------------------------------------------ paper vs backtest (VAL, no holdout data)
def stage_paper_parity():
    """Feed the VAL week bar by bar through the paper trader (21-day warm-up, decisions from the VAL start)
    and compare its closed trades with the backtest of the same window. Checks that paper trading trades
    the strategy that was backtested."""
    import shutil

    from nasdaq_trader.live.paper import PaperConfig, PaperTrader
    from nasdaq_trader.research.runner import evaluate_window
    from nasdaq_trader.risk.profiles import PROFILES
    from nasdaq_trader.strategies.registry import research_strategies
    df, a, b, info = _warm_window("MNQZ26_EXT", "VAL_2026")
    out = {"window": [str(a), str(b)], "warmup": info, "strategies": {}}
    for s in research_strategies():
        if s.name not in ("EMA_V5B", "EMA_V5C", "ICT_MTF"):
            continue
        run_dir = OUT / f"paper_VAL_{s.name}"
        shutil.rmtree(run_dir, ignore_errors=True)
        t0 = time.time()
        eng = PaperTrader(s, PROFILES["RESEARCH_1LOT"], PaperConfig(str(run_dir), trade_from=a))
        for t, r in df.iterrows():
            eng.on_bar(t, r.open, r.high, r.low, r.close, r.volume)
        pt = pd.DataFrame([vars(x) for x in eng.trades])
        bt = evaluate_window(s, df, a, b).trades
        cols = ["signal_time", "entry_time", "entry_price", "exit_time", "exit_price", "net_pnl"]
        n = min(len(pt), len(bt))
        same = n > 0 and all((pt[c].iloc[:n].to_numpy() == bt[c].iloc[:n].to_numpy()).all() for c in cols)
        out["strategies"][s.name] = {
            "paper_trades": len(pt), "backtest_trades": len(bt),
            "paper_net": float(pt["net_pnl"].sum()) if len(pt) else 0.0,
            "backtest_net": float(bt["net_pnl"].sum()) if len(bt) else 0.0,
            "first_n_identical": bool(same), "compared": n,
            "backtest_exit_reasons": bt["exit_reason"].value_counts().to_dict() if len(bt) else {},
            "paper_open_position_at_end": eng.broker.net_position(), "health": eng.health(),
            "seconds": round(time.time() - t0, 1)}
        log(f"paper-parity {s.name}: paper {len(pt)} vs backtest {len(bt)} identical={same}")
    dump("paper_parity_VAL.json", out)


STAGES = {"validate": stage_validate, "parity": stage_parity, "frozen": stage_frozen, "impact": stage_impact,
          "dev": stage_dev, "val": stage_val, "ml": stage_ml, "exploratory": stage_exploratory,
          "screening": screening, "integrity": stage_integrity,
          "funnel": stage_funnel, "holdout-dryrun": stage_holdout_dryrun,
          "paper-parity": stage_paper_parity}

if __name__ == "__main__":
    stage = sys.argv[1]
    t0 = time.time()
    log(f"=== stage {stage} start")
    try:
        if stage == "holdout":
            stage_holdout("--confirm-holdout" in sys.argv)
        elif stage == "all-pre-holdout":
            for k in ("integrity", "validate", "parity", "frozen", "impact", "dev", "val", "screening", "ml", "exploratory", "integrity"):
                try:
                    log(f"--- {k}")
                    STAGES[k]()
                except Exception as e:
                    log(f"STAGE {k} FAILED: {e!r}\n{traceback.format_exc()}")
        else:
            STAGES[stage]()
    finally:
        log(f"=== stage {stage} end ({time.time() - t0:.0f}s)")
