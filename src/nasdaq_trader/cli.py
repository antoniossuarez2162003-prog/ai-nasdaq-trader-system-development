"""Command-line interface (simulation only).

  python -m nasdaq_trader strategies
  python -m nasdaq_trader validate FILE [--kind EXACT_MNQ]
  python -m nasdaq_trader backtest FILE --strategy NAME [--start --end --profile --rr --legacy-costs --out DIR]
  python -m nasdaq_trader research FILE --start S --end E --label L --out DIR [--mc 10000]
  python -m nasdaq_trader paper-replay FILE --strategy NAME --run-dir DIR [--start --end]
  python -m nasdaq_trader verify-journal PATH
  python -m nasdaq_trader dashboard DIR [--port 8765]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from .security import assert_simulation_only


def _strategies():
    from .strategies.ema_v5 import EmaV5
    from .strategies.ict_mtf import IctMtf
    from .strategies.registry import research_strategies
    out = {s.name: s for s in research_strategies()}
    for v in ("V5", "V5B", "V5C"):
        out[f"EMA_{v}_FAITHFUL"] = EmaV5(v, mode="faithful")
    out["ICT_MTF_LEGACY_FAITHFUL"] = IctMtf(tf_mode="legacy", mode="faithful")
    return out


def _load(path, kind):
    from .data.loader import load_ninjatrader
    inst = "NQ" if kind == "NQ_PROXY" else "MNQ"
    return load_ninjatrader(path, instrument=inst, kind=kind)


def _window(df, a, b):
    s = pd.Timestamp(a, tz="UTC") if a else df.index[0]
    e = pd.Timestamp(b, tz="UTC") if b else df.index[-1] + pd.Timedelta("1min")
    return s, e


def main(argv=None) -> int:
    assert_simulation_only()
    p = argparse.ArgumentParser(prog="nasdaq_trader", description="AI NASDAQ TRADER v2 - SIMULATION ONLY")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("strategies")

    def add(name, *args):
        sp = sub.add_parser(name)
        for spec in args:
            flag, kw = (spec, {}) if isinstance(spec, str) else spec
            sp.add_argument(flag, **kw)
        return sp

    common = ("file", ("--kind", {"default": "EXACT_MNQ"}), "--start", "--end")
    add("validate", "file", ("--kind", {"default": "EXACT_MNQ"}))
    add("backtest", *common, ("--strategy", {"required": True}), ("--profile", {"default": "RESEARCH_1LOT"}),
        ("--rr", {"type": float}), ("--legacy-costs", {"action": "store_true"}), ("--out", {"default": "out"}))
    add("research", *common, ("--label", {"default": "RUN"}), ("--out", {"default": "out"}),
        ("--mc", {"type": int, "default": 10_000}))
    add("paper-replay", *common, ("--strategy", {"required": True}), ("--run-dir", {"required": True}),
        ("--profile", {"default": "PERSONAL_MICRO", "choices": ["PERSONAL_MICRO", "RESEARCH_1LOT"]}))
    add("verify-journal", "path")
    add("dashboard", "dir", ("--port", {"type": int, "default": 8765}))
    a = p.parse_args(argv)

    if a.cmd == "strategies":
        for name, s in _strategies().items():
            print(f"{name:28s} {getattr(s, 'description', '')[:90]}")
        return 0
    if a.cmd == "verify-journal":
        from .journal import Journal
        ok, msg = Journal(a.path).verify_chain()
        print(json.dumps({"ok": ok, "message": msg}))
        return 0 if ok else 2
    if a.cmd == "dashboard":
        from .dashboard.server import serve
        serve(a.dir, a.port)
        return 0
    df, prov = _load(a.file, a.kind)
    if a.cmd == "validate":
        from .contracts import MNQ
        from .data.validation import validate
        rep = validate(df, MNQ)
        print(json.dumps({"provenance": prov.to_dict(), "passed": rep.passed, "errors": rep.errors,
                          "warnings": rep.warnings, "gaps": rep.gaps_by_category, "stats": rep.stats,
                          "outliers": rep.outliers[:20]}, indent=1, default=str))
        return 0 if rep.passed else 1
    out = Path(getattr(a, "out", "out"))
    out.mkdir(parents=True, exist_ok=True)
    start, end = _window(df, a.start, a.end)
    if a.cmd == "backtest":
        from .backtest.engine import run_backtest
        from .dashboard.report import render
        from .execution.sim_broker import CostModel, FillModel
        from .journal import Journal
        from .risk.profiles import PROFILES
        from .stats.metrics import compute_metrics
        strat = _strategies()[a.strategy]
        sigs = [s for s in strat.generate(df) if start <= s.time < end]
        sub_df = df[(df.index >= start) & (df.index < end)]
        costs, fills = (CostModel.legacy(), FillModel.legacy()) if a.legacy_costs else (CostModel(), FillModel())
        jr = Journal(out / "journal.jsonl")
        res = run_backtest(sub_df, sigs, PROFILES[a.profile], costs=costs, fills=fills, rr_override=a.rr,
                           journal=jr, dataset_sha256=prov.sha256)
        m = compute_metrics(res.trades, window=(start, end))
        res.trades.to_csv(out / "trades.csv", index=False)
        (out / "metrics.json").write_text(json.dumps(m, indent=1, default=str))
        from .data.loader import portable_path
        provd = {"dataset": portable_path(prov.path), "sha256": prov.sha256, "kind": prov.kind, "window": f"{start} → {end}", "config": res.config}
        (out / "dashboard.html").write_text(render(f"Backtest {a.strategy}", m, res.trades, res.equity, provd, res.decisions), encoding="utf-8")
        print(json.dumps({k: m[k] for k in ("trades", "net_pnl", "profit_factor", "win_rate", "max_drawdown_usd")}, default=str))
        return 0
    if a.cmd == "research":
        from .research.runner import research_suite
        from .strategies.registry import research_strategies
        res = research_suite(research_strategies(), df, start, end, a.label, mc_runs=a.mc)
        res["table"].to_csv(out / f"research_{a.label}.csv", index=False)
        print(res["table"].to_string())
        return 0
    if a.cmd == "paper-replay":
        from .live.paper import PaperConfig, PaperTrader
        from .risk.profiles import PROFILES
        eng = PaperTrader(_strategies()[a.strategy], PROFILES[a.profile], PaperConfig(a.run_dir, trade_from=start))
        for t, row in df[(df.index >= start - pd.Timedelta(days=21)) & (df.index < end)].iterrows():   # 21-day warm-up
            eng.on_bar(t, row.open, row.high, row.low, row.close, row.volume)
        eng.checkpoint()
        print(json.dumps(eng.health(), default=str))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
