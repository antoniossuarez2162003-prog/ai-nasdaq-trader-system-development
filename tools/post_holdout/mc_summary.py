"""Compact Monte Carlo summary from the research JSONs, plus a 10,000-run bootstrap MC of the holdout trades
(descriptive only; the holdout verdict is the pre-registered rule)."""
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, "src")
from nasdaq_trader.stats.montecarlo import simulate  # noqa: E402

R = Path("reports/real")
keep = ["EMA_V5B", "EMA_V5C", "ICT_MTF", "LIQ_SWEEP_REVERSAL", "ICT_MTF_NYAM", "FVG_RETRACEMENT",
        "VOLATILITY_EXPANSION", "ORB"]
out = {}
for label in ["DEV", "VAL", "EXPLORATORY_2025"]:
    d = json.loads((R / f"research_{label}.json").read_text(encoding="utf-8"))
    ev = d.get("detail", d)
    if label == "DEV":
        first = next(iter(ev.values())) if isinstance(ev, dict) else ev
        out["detail_shape"] = (list(first.keys()) if isinstance(first, dict) else str(type(ev)))
    res = {}
    for name in keep:
        e = ev.get(name) if isinstance(ev, dict) else None
        mc = (e or {}).get("monte_carlo") if isinstance(e, dict) else None
        if mc:
            res[name] = {k: mc[k] for k in ("runs", "n_trades", "prob_loss", "prob_ruin", "ruin_threshold_usd",
                                             "expected_final")}
            res[name]["final_p5_p50_p95"] = [mc["final_pnl_pct"]["5"], mc["final_pnl_pct"]["50"], mc["final_pnl_pct"]["95"]]
            res[name]["maxdd_p50_p95_p99"] = [mc["max_dd_pct"]["50"], mc["max_dd_pct"]["95"], mc["max_dd_pct"]["99"]]
    out[label] = res
    if not res:
        out[label + "_keys"] = list(d.keys())[:20]
hold = {}
for f in sorted(R.glob("trades_HOLDOUT_*.csv")):
    t = pd.read_csv(f)
    m = simulate(t["net_pnl"].to_numpy(), runs=10_000, method="bootstrap", ruin_threshold_usd=1000).to_dict()
    hold[f.stem.replace("trades_HOLDOUT_", "")] = {
        "runs": m["runs"], "n_trades": m["n_trades"], "prob_loss": m["prob_loss"], "prob_ruin": m["prob_ruin"],
        "expected_final": m["expected_final"],
        "final_p5_p50_p95": [m["final_pnl_pct"]["5"], m["final_pnl_pct"]["50"], m["final_pnl_pct"]["95"]],
        "maxdd_p50_p95_p99": [m["max_dd_pct"]["50"], m["max_dd_pct"]["95"], m["max_dd_pct"]["99"]]}
out["HOLDOUT"] = hold
(R / "monte_carlo_summary.json").write_text(json.dumps(out, indent=1))
print(json.dumps(out, indent=1))
