"""Run pre-registered study S1 (docs/studies/S1_PREREGISTRATION_20261230.md).

Usage:
  python -I tools/study_s1.py --data <capture dir> --period DISCOVERY --out <new results dir>
  python -I tools/study_s1.py --data <capture dir> --period CONFIRMATION --discovery <discovery results.json> --out <dir>
"""
from __future__ import annotations

import argparse
import glob
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kraken_perps.capture import load_candles, load_endpoint  # noqa: E402
from kraken_perps.contracts import spec_from_instruments  # noqa: E402
from kraken_perps.fees import APP_SCHEDULE, PRO_SCHEDULE, fee_schedule_from_payload  # noqa: E402
from kraken_perps.market_data import parse_funding  # noqa: E402
from kraken_perps.research import s1  # noqa: E402
from kraken_perps.research.stats import block_bootstrap_p, daily_returns, holm, sharpe  # noqa: E402
from kraken_perps.sim import RiskLimits, Simulator  # noqa: E402

LIMITS = RiskLimits(max_leverage=3, daily_loss_limit=1.0, max_drawdown_limit=1.0)
EQUITY = 10_000.0
N_RANDOM = 200


def one(path_glob: str) -> str:
    found = sorted(glob.glob(path_glob))
    if len(found) != 1:
        raise SystemExit(f"expected exactly one capture for {path_glob}, found {len(found)}")
    return found[0]


def run_one(spec, candles, funding, fees, rule, start, end, slip=1, direction_fn=None):
    stats = {}
    strat = s1.make_strategy(rule, spec, funding, start, stats, direction_fn)
    res = Simulator(spec, candles, "1h", fees, funding, LIMITS, EQUITY, slip).run(strat)
    adj = s1.closing_cost(res.metrics["open_qty"], candles[-1].close, spec, fees.tier_for(0).taker)
    rets = daily_returns(res.equity_curve, start, end, adj)
    total = 1.0
    for r in rets:
        total *= 1 + r
    return rets, total - 1, res, stats


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--period", required=True, choices=list(s1.PERIODS))
    ap.add_argument("--discovery", type=Path)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args()
    start, end = s1.guard_period(a.period)
    tests = [(sym, rule) for sym in s1.SYMBOLS for rule in s1.RULES]
    if a.period == "CONFIRMATION":
        if not a.discovery:
            raise SystemExit("confirmation needs --discovery results")
        disc = json.loads(a.discovery.read_text())
        tests = [tuple(t.split(":")) for t, r in disc["tests"].items() if r["advance"]]
        if not tests:
            print("No test advanced from discovery; confirmation not run.")
            return 0
    a.out.mkdir(parents=True, exist_ok=False)
    instruments = load_endpoint(one(f"{a.data}/instruments_2*"))
    fee_payload = load_endpoint(one(f"{a.data}/feeschedules_*"))
    pro, app = fee_schedule_from_payload(fee_payload, PRO_SCHEDULE), fee_schedule_from_payload(fee_payload, APP_SCHEDULE)
    out = {"study": "S1", "period": a.period, "window_ms": [start, end], "fee_schedule": pro.name,
           "data": {}, "tests": {}}
    for sym in sorted({s for s, _ in tests}):
        spec = spec_from_instruments(instruments, sym)
        candles_all, rep = load_candles(one(f"{a.data}/{sym}_trade_1h_*"))
        candles = s1.slice_for(candles_all, a.period)
        funding = parse_funding(load_endpoint(one(f"{a.data}/funding_{sym}_*")))
        funding = [f for f in funding if f.time_ms < end]
        out["data"][sym] = {"capture": rep, "bars_used": len(candles), "first_ms": candles[0].time_ms,
                            "last_ms": candles[-1].time_ms}
        bh_rets, bh_total, _, _ = run_one(spec, candles, funding, pro, "BUYHOLD", start, end,
                                          direction_fn=lambda h, d: 1)
        for rule in [r for s, r in tests if s == sym]:
            rets, total, res, st = run_one(spec, candles, funding, pro, rule, start, end)
            _, total_app, _, _ = run_one(spec, candles, funding, app, rule, start, end)
            _, total_slip2, _, _ = run_one(spec, candles, funding, pro, rule, start, end, slip=2)
            rand_totals = []
            for k in range(N_RANDOM):
                rng = random.Random(f"S1:{sym}:{rule}:{k}")
                rand_totals.append(run_one(spec, candles, funding, pro, rule, start, end,
                                           direction_fn=lambda h, d, rng=rng: rng.choice((-1, 1)))[1])
            m = res.metrics
            out["tests"][f"{sym}:{rule}"] = {
                "days": len(rets), "net_return": total, "sharpe": sharpe(rets), "p_one_sided": block_bootstrap_p(rets),
                "direction_changes": st["direction_changes"], "gap_skips": st["gap_skips"],
                "fees": m["fees"], "funding": m["funding"], "liquidations": m["liquidations"],
                "missing_funding_hours": m["missing_funding_hours"], "rejected": m["rejected"],
                "max_drawdown": m["max_drawdown"],
                "net_return_app_fees": total_app, "net_return_2x_slippage": total_slip2,
                "buy_hold_return": bh_total, "buy_hold_sharpe": sharpe(bh_rets),
                "random_direction_percentile": sum(t < total for t in rand_totals) / N_RANDOM,
            }
            print(sym, rule, f"ret={total:+.2%} sharpe={sharpe(rets):.2f} p={out['tests'][f'{sym}:{rule}']['p_one_sided']:.4f}",
                  flush=True)
    adj = holm({k: v["p_one_sided"] for k, v in out["tests"].items()})
    for k, v in out["tests"].items():
        v["p_holm"] = adj[k]
        if a.period == "DISCOVERY":
            v["advance"] = bool(adj[k] < 0.05 and v["sharpe"] >= 0.5 and v["direction_changes"] >= 10)
        else:
            v["pass"] = bool(adj[k] < 0.05 and v["sharpe"] >= 0.5 and v["net_return"] > 0)
    (a.out / "results.json").write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps({k: {kk: v[kk] for kk in ("p_holm", "advance" if a.period == "DISCOVERY" else "pass")}
                      for k, v in out["tests"].items()}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
