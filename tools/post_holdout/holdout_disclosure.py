"""Post-holdout disclosure diagnostics (do not change the pre-registered verdict).
1. Largest bar-to-bar jumps in the NQ proxy (continuous-series roll?).
2. Holdout trades open across the largest jump.
3. Per-week and per-strategy breakdown; result without the first session after the seam (sensitivity only)."""
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, "tools")
sys.path.insert(0, "src")
import real_data_runs as R  # noqa: E402

proxy, _ = R.load("NQ_PROXY_DEC26")
a, b = pd.Timestamp("2026-11-22", tz="UTC"), pd.Timestamp("2026-12-18", tz="UTC")
p = proxy[(proxy.index >= a) & (proxy.index < b)]
gap = (p["open"] - p["close"].shift(1))
dt = p.index.to_series().diff().dt.total_seconds() / 60
j = pd.DataFrame({"jump_open_vs_prev_close": gap, "minutes_since_prev": dt})
top = j.reindex(j["jump_open_vs_prev_close"].abs().sort_values(ascending=False).index).head(8)
out = {"largest_jumps": [{"time": str(t), **{k: float(v) for k, v in r.items()}} for t, r in top.iterrows()]}
daily = p["close"].resample("1D").last().dropna()
out["daily_close"] = {str(k.date()): float(v) for k, v in daily.items()}

rows = []
for f in sorted(Path("reports/real").glob("trades_HOLDOUT_*.csv")):
    t = pd.read_csv(f, parse_dates=["entry_time", "exit_time"])
    name = f.stem.replace("trades_HOLDOUT_", "")
    t["week"] = t["entry_time"].dt.tz_convert("UTC").dt.to_period("W").astype(str)
    wk = t.groupby("week")["net_pnl"].agg(["count", "sum"]).reset_index().to_dict(orient="records")
    first_sess_end = pd.Timestamp("2026-11-23 22:00", tz="UTC")
    rest = t[t["entry_time"] >= first_sess_end]
    big = top.index[0]
    across = t[(t["entry_time"] < big) & (t["exit_time"] >= big)]
    rows.append({"strategy": name, "trades": len(t), "net": float(t["net_pnl"].sum()),
                 "win_rate": float((t["net_pnl"] > 0).mean()), "by_week": wk,
                 "exit_reasons": t["exit_reason"].value_counts().to_dict(),
                 "longs": int((t["direction"] > 0).sum()), "shorts": int((t["direction"] < 0).sum()),
                 "net_longs": float(t.loc[t["direction"] > 0, "net_pnl"].sum()),
                 "net_shorts": float(t.loc[t["direction"] < 0, "net_pnl"].sum()),
                 "excluding_first_session": {"trades": len(rest), "net": float(rest["net_pnl"].sum())},
                 "open_across_largest_jump": across[["entry_time", "exit_time", "net_pnl"]].astype(str).to_dict(orient="records")})
out["trades"] = rows
Path("reports/real/holdout_disclosure_diagnostics.json").write_text(json.dumps(out, indent=1, default=str))
print(json.dumps(out, indent=1, default=str))
