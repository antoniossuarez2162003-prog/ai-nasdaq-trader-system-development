"""Phase N - quantitative edge discovery: real-data stages (run on the machine holding the data).

Usage:  python tools/phase_n_runs.py STAGE
Stages: data05, integrity, failure, ict, screen, confirm, power
Outputs go to unified_trader/reports/phase_n/ only. Original files and reports/real/ are only READ.
The final holdout window is quarantined (data/registry.guard); only the data05 stage reads it, under
the DATA_INTEGRITY exemption, and it computes no strategy result.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent          # unified_trader/
ROOT = Path(os.environ.get("PHASE_N_ROOT", HERE.parent))   # original project root (read-only)
sys.path.insert(0, str(HERE / "src"))
OUT = Path(os.environ.get("PHASE_N_OUT", HERE / "reports" / "phase_n"))
OUT.mkdir(parents=True, exist_ok=True)
REAL = Path(os.environ.get("PHASE_N_REAL", HERE / "reports" / "real"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from nasdaq_trader.contracts import MNQ  # noqa: E402
from nasdaq_trader.data.loader import load_ninjatrader, portable_path, sha256_file  # noqa: E402
from nasdaq_trader.data.registry import DATASETS, guard, phase_n_split, quarantine_mask  # noqa: E402
from nasdaq_trader.data.rollover import parse_contract  # noqa: E402
from nasdaq_trader.data.sessions import (ET, classify_gaps, et_minute_of_day, is_market_open_minute,  # noqa: E402
                                         trading_date)
from nasdaq_trader.data.validation import validate  # noqa: E402

_CACHE: dict = {}
EXEMPT_LOG: list[dict] = []


def log(*a):
    msg = " ".join(str(x) for x in a)
    print(msg, flush=True)
    with open(OUT / "run_log.txt", "a", encoding="utf-8") as fh:
        fh.write(f"{pd.Timestamp.now(tz='UTC'):%Y-%m-%d %H:%M:%S} {msg}\n")


def _clean(o):
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return None if not np.isfinite(o) else round(float(o), 6)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def dump(name, obj):
    (OUT / name).write_text(json.dumps(_clean(obj), indent=1, default=str), encoding="utf-8")
    log(f"wrote {name}")


def load(key, purpose="RESEARCH"):
    """Registered dataset, guarded against the quarantine unless purpose is DATA_INTEGRITY."""
    if key not in _CACHE:
        spec = DATASETS[key]
        df, prov = load_ninjatrader(ROOT / spec.path, instrument="MNQ", kind=spec.kind, notes=spec.notes)
        _CACHE[key] = (df, prov)
    df, prov = _CACHE[key]
    if purpose == "RESEARCH":
        df = df[~quarantine_mask(df.index)]   # registered MNQ files end before the window; belt and braces
    return guard(df, purpose), prov


def split_frame(name, warmup_days=0):
    s = phase_n_split(name)
    df, prov = load(s.dataset)
    a, b = pd.Timestamp(s.start_utc), pd.Timestamp(s.end_utc)
    w = df[(df.index >= a - pd.Timedelta(days=warmup_days)) & (df.index < b)]
    return w, a, b, prov


# ------------------------------------------------------------------------------------------ data05
def _read_nq1(path: Path) -> pd.DataFrame:
    raw = pd.read_csv(path)
    idx = pd.to_datetime(raw["time"].astype("int64"), unit="s", utc=True) + pd.Timedelta(minutes=1)
    out = raw[["open", "high", "low", "close", "volume"]].astype(float)
    out.index = pd.DatetimeIndex(idx, name="timestamp")
    return out[~out.index.duplicated()].sort_index()


def _read_yahoo_json(path: Path) -> pd.DataFrame:
    res = json.loads(path.read_text(encoding="utf-8"))["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    idx = pd.to_datetime(pd.Series(res["timestamp"], dtype="int64"), unit="s", utc=True) + pd.Timedelta(minutes=1)
    out = pd.DataFrame({k: pd.to_numeric(pd.Series(q[k]), errors="coerce") for k in ("open", "high", "low", "close", "volume")})
    out.index = pd.DatetimeIndex(idx, name="timestamp")
    out = out.dropna(subset=["close"])
    return out[~out.index.duplicated()].sort_index()


def _read_yahoo_csv(path: Path) -> pd.DataFrame:
    raw = pd.read_csv(path, dtype={"timestamp": str})
    idx = pd.to_datetime(raw["timestamp"], format="%Y%m%d %H%M%S", utc=True).dt.floor("min")
    out = raw[["open", "high", "low", "close", "volume"]].astype(float)
    out.index = pd.DatetimeIndex(idx, name="timestamp")
    return out[~out.index.duplicated()].sort_index()


def _diff_report(a: pd.DataFrame, b: pd.DataFrame, label: str) -> dict:
    common = a.index.intersection(b.index)
    d = (a.loc[common, "close"] - b.loc[common, "close"])
    if d.empty:
        return {"label": label, "common_minutes": 0}
    by_day = d.groupby(d.index.tz_convert(ET).date)
    per_day = {str(k): {"n": int(v.size), "median": float(v.median()), "p05": float(v.quantile(.05)),
                        "p95": float(v.quantile(.95))} for k, v in by_day}
    # switch detection: rolling 30-minute median steps by > 50 points
    rm = d.rolling(30, min_periods=20).median()
    jump = (rm - rm.shift(30)).abs()
    steps = []
    if jump.notna().any() and jump.max() > 50:
        t = jump.idxmax()
        win = d[(d.index > t - pd.Timedelta(hours=12)) & (d.index <= t + pd.Timedelta(hours=1))]
        steps.append({"approx_switch_close_utc": str(t), "median_before": float(d[:t].tail(120).median()),
                      "median_after": float(d[t:].head(120).median()),
                      "first_minute_of_new_level": str(win.index[(win - d[:t].tail(120).median()).abs() > 50][0])
                      if ((win - d[:t].tail(120).median()).abs() > 50).any() else None})
    return {"label": label, "common_minutes": int(d.size), "first": str(d.index[0]), "last": str(d.index[-1]),
            "median": float(d.median()), "mad": float((d - d.median()).abs().median()),
            "abs_le_2pt_share": float((d.abs() <= 2).mean()), "per_et_date": per_day, "steps": steps}


def stage_data05():
    """DATA-05: does the NQ1 continuous proxy contain an unadjusted Z26->H27 roll, when, how big, impact?"""
    od = ROOT / "OOS_DATA"
    files = {"nq1_holdout": od / "NQ_PROXY" / "NQ1_1M_20261121_TO_20261218.csv",
             "nq1_pre": od / "NQ_PROXY" / "NQ1_1M_20261114_TO_20261118.csv",
             "yahoo_mnqz26": od / "YAHOO_CONTRACT" / "MNQZ26_chunk_20261207_TO_20261214.json",
             "yahoo_mnq_cont": od / "MNQ_YAHOO_1M_20261121_TO_20261221.csv",
             "proxy_used": ROOT / DATASETS["NQ_PROXY_DEC26"].path}
    rep: dict = {"purpose": "DATA_INTEGRITY (exempt from quarantine; prices compared between sources only, "
                            "no strategy evaluated)",
                 "files": {k: {"path": str(p.relative_to(ROOT)), "sha256": sha256_file(p), "bytes": p.stat().st_size}
                           for k, p in files.items()}}
    nq1 = _read_nq1(files["nq1_holdout"])
    nq1_pre = _read_nq1(files["nq1_pre"])
    yz = _read_yahoo_json(files["yahoo_mnqz26"])
    yc = _read_yahoo_csv(files["yahoo_mnq_cont"])
    proxy, _ = load("NQ_PROXY_DEC26", purpose="DATA_INTEGRITY")
    mnq, _ = load("MNQZ26_EXT", purpose="DATA_INTEGRITY")
    EXEMPT_LOG.append({"stage": "data05", "datasets": ["NQ_PROXY_DEC26", "NQ1 raw", "Yahoo MNQZ26", "Yahoo MNQ=F"]})
    z = parse_contract("MNQZ26")
    rep["calendar"] = {"Z26_expiry": str(z.expiry), "project_roll_rule_date (expiry-8d)": str(z.roll_date)}
    rep["proxy_equals_nq1_raw"] = _diff_report(proxy, nq1, "proxy file - NQ1 raw (should be ~0)")
    rep["pre_roll_baseline"] = _diff_report(nq1_pre, mnq, "NQ1 - genuine MNQZ26 (Nov 14-18, before any roll)")
    rep["nq1_vs_yahoo_contract"] = _diff_report(nq1, yz, "NQ1 continuous - Yahoo MNQZ26 contract (Dec 7-14)")
    rep["nq1_vs_yahoo_continuous"] = _diff_report(nq1, yc, "NQ1 continuous - Yahoo MNQ=F continuous")
    rep["yahoo_cont_vs_contract"] = _diff_report(yc, yz, "Yahoo MNQ=F - Yahoo MNQZ26")
    # NQ1's own largest bar-to-bar discontinuities (open vs previous close, contiguous minutes only)
    prev_t = nq1.index.to_series().shift(1)
    contig = (nq1.index.to_series() - prev_t) == pd.Timedelta(minutes=1)
    jumps = (nq1["open"] - nq1["close"].shift(1))[contig.to_numpy()]
    top = jumps.abs().sort_values(ascending=False).head(8)
    rep["nq1_largest_open_vs_prev_close"] = [{"close_utc": str(t), "jump": float(jumps[t])} for t in top.index]
    # session-boundary jumps (first bar after a gap): where a continuous series usually switches contract
    gap_jumps = (nq1["open"] - nq1["close"].shift(1))[~contig.to_numpy()].dropna()
    rep["nq1_session_open_gaps"] = [{"first_bar_close_utc": str(t), "gap": float(v)}
                                    for t, v in gap_jumps.items()]
    # Roll detection without relying on one source's coverage: a contract switch in NQ1 is a session-open
    # gap across which NQ1's offset to Yahoo MNQ=F changes by > 100 points (MNQ=F rolls on its own date).
    common = nq1.index.intersection(yc.index)
    dcy = (nq1.loc[common, "close"] - yc.loc[common, "close"])
    rolls = []
    for t, g in gap_jumps.items():
        before = dcy[(dcy.index < t) & (dcy.index >= t - pd.Timedelta(hours=3))]
        after = dcy[(dcy.index >= t) & (dcy.index < t + pd.Timedelta(hours=3))]
        if len(before) >= 30 and len(after) >= 30 and abs(after.median() - before.median()) > 100:
            rolls.append({"first_bar_close_utc": str(t), "nq1_gap_pts": float(g),
                          "offset_to_mnqF_before": float(before.median()), "offset_to_mnqF_after": float(after.median())})
    rep["nq1_contract_switches"] = rolls
    # calendar spread = how far NQ1 moved relative to MNQ=F across its own switch (independent of which rolled first)
    spread = (rolls[0]["offset_to_mnqF_after"] - rolls[0]["offset_to_mnqF_before"]) if rolls else float("nan")
    rep["estimated_calendar_spread_pts"] = spread
    impact = {}
    if rolls:
        t_roll = pd.Timestamp(rolls[0]["first_bar_close_utc"])
        rep["roll_minute_close_utc"] = str(t_roll)
        rep["roll_inside_holdout_window"] = bool(quarantine_mask(pd.DatetimeIndex([t_roll]))[0])
        for f in sorted(REAL.glob("trades_HOLDOUT_*.csv")):
            tr = pd.read_csv(f)
            if tr.empty:
                impact[f.name] = {"trades": 0}
                continue
            en = pd.to_datetime(tr["entry_time"], utc=True)
            ex = pd.to_datetime(tr["exit_time"], utc=True)
            span = (en < t_roll) & (ex >= t_roll)
            after = (en >= t_roll)
            # back-adjusted P&L of a trade held across the switch: remove the spread the series jumped by
            adj = tr.loc[span, "net_pnl"] - tr.loc[span, "direction"] * spread * MNQ.point_value * tr.loc[span, "contracts"]
            impact[f.name] = {"trades": int(len(tr)), "open_across_roll": int(span.sum()),
                              "net_of_trades_open_across_roll": float(tr.loc[span, "net_pnl"].sum()),
                              "spread_adjusted_net_of_those_trades": float(adj.sum()),
                              "across_roll_detail": tr.loc[span, ["entry_time", "exit_time", "direction", "entry_price",
                                                                  "exit_price", "exit_reason", "net_pnl"]].to_dict("records"),
                              "entered_after_roll": int(after.sum()),
                              "entered_within_24h_after_roll": int((after & (en < t_roll + pd.Timedelta(hours=24))).sum()),
                              "net_entered_within_24h_after_roll":
                                  float(tr.loc[after & (en < t_roll + pd.Timedelta(hours=24)), "net_pnl"].sum()),
                              "net_total": float(tr["net_pnl"].sum())}
    rep["holdout_trade_impact"] = impact
    dump("data05_roll_investigation.json", rep)


# --------------------------------------------------------------------------------------- integrity
def _daily_table(df: pd.DataFrame) -> pd.DataFrame:
    td = trading_date(df.index)
    mod = et_minute_of_day(df.index)
    rth = (mod >= 570) & (mod < 960)
    r = df[rth]
    g = r.groupby(td[rth])
    lr = np.log(r["close"]).diff()
    first_of_day = pd.Series(td[rth], index=r.index) != pd.Series(td[rth], index=r.index).shift(1)
    lr[first_of_day.to_numpy()] = np.nan
    out = pd.DataFrame({"rth_open": g["open"].first(), "rth_close": g["close"].last(), "rth_high": g["high"].max(),
                        "rth_low": g["low"].min(), "rth_bars": g["close"].size(),
                        "rv_pct": np.sqrt((lr ** 2).groupby(td[rth]).sum()) * 100})
    out["ret_pct"] = (out["rth_close"] / out["rth_open"] - 1) * 100
    out["range_pct"] = (out["rth_high"] / out["rth_low"] - 1) * 100
    out["trend_day"] = ((out["rth_close"] - out["rth_open"]).abs() / (out["rth_high"] - out["rth_low"])) >= 0.6
    return out[out["rth_bars"] >= 300]


def _integrity_one(key: str) -> dict:
    df, prov = load(key)
    rep: dict = {"key": key, "sha256": prov.sha256, "rows": len(df), "first": str(df.index[0]), "last": str(df.index[-1])}
    v = validate(df, MNQ)
    rep["validation"] = {"errors": v.errors[:20], "n_errors": len(v.errors), "warnings": v.warnings[:20]}
    gaps = classify_gaps(df.index)
    cats: dict = {}
    for gp in gaps:
        cats.setdefault(gp.category, []).append(gp)
    rep["gaps"] = {c: {"count": len(lst), "examples": [f"{g.prev_close} -> {g.next_close} ({g.gap_minutes} min)" for g in lst[:6]]}
                   for c, lst in cats.items()}
    mod = et_minute_of_day(df.index)
    td = trading_date(df.index)
    # session boundaries in ET: first and last bar-open minute of every trading date
    s = pd.DataFrame({"td": td, "mod": mod})
    firsts = s.groupby("td")["mod"].first().value_counts().head(5)
    lasts = s.groupby("td")["mod"].last().value_counts().head(5)
    rep["session_first_bar_open_et_minute"] = {f"{m // 60:02d}:{m % 60:02d}": int(n) for m, n in firsts.items()}
    rep["session_last_bar_open_et_minute"] = {f"{m // 60:02d}:{m % 60:02d}": int(n) for m, n in lasts.items()}
    rep["bars_inside_17_18_et_break"] = int(((mod >= 1020) & (mod < 1080)).sum())
    opens = (df.index - pd.Timedelta(minutes=1)).tz_convert(ET)
    closed = np.array([not is_market_open_minute(t) for t in opens])
    rep["bars_while_globex_closed"] = {"count": int(closed.sum()),
                                       "bars": [f"{t} vol={v:.0f}" for t, v in zip(df.index[closed][:40], df["volume"].to_numpy()[closed][:40])]}
    # volume fingerprint: the 09:30 ET cash open must be the largest volume minute in 09:00-10:00 ET, every week,
    # including both sides of a DST change (a wrong UTC conversion would move it by 60 minutes)
    vol = pd.DataFrame({"v": df["volume"].to_numpy(float), "mod": mod,
                        "week": pd.DatetimeIndex(df.index).tz_convert(ET).tz_localize(None).to_period("W").astype(str)})
    win = vol[(vol["mod"] >= 540) & (vol["mod"] < 600)]
    wk = {}
    for w, g in win.groupby("week"):
        med = g.groupby("mod")["v"].median()
        if len(med) < 30:
            continue
        am = int(med.idxmax())
        wk[w] = {"argmax_minute": f"{am // 60:02d}:{am % 60:02d}",
                 "ratio_0930_to_0929": float(med.get(570, np.nan) / max(med.get(569, np.nan), 1))}
    rep["weekly_open_volume_fingerprint"] = wk
    rep["weeks_with_0930_peak"] = f"{sum(1 for x in wk.values() if x['argmax_minute'] == '09:30')}/{len(wk)}"
    dst = pd.DatetimeIndex(df.index).tz_convert(ET).map(lambda t: bool(t.dst())).to_numpy()
    rep["dst_bars"] = {"DST": int(dst.sum()), "STANDARD": int((~dst).sum())}
    # intra-session discontinuities (contiguous minutes): a hidden contract switch would show as a big jump
    contig = (df.index.to_series().diff() == pd.Timedelta(minutes=1)).to_numpy()
    j = (df["open"] - df["close"].shift(1))[contig]
    top = j.abs().sort_values(ascending=False).head(8)
    rep["largest_contiguous_jumps"] = [{"close_utc": str(t), "jump_pts": float(j[t])} for t in top.index]
    rng = (df["high"] - df["low"])
    rep["one_minute_range_pts"] = {"median": float(rng.median()), "p99": float(rng.quantile(.99)), "max": float(rng.max()),
                                   "max_at": str(rng.idxmax())}
    # contract identity: label vs calendar
    c = parse_contract(DATASETS[key].contract)
    rep["contract"] = {"label": c.code, "expiry": str(c.expiry), "roll_rule_date": str(c.roll_date),
                       "last_bar_et_date": str(df.index[-1].tz_convert(ET).date()),
                       "ends_on_or_before_roll": bool(df.index[-1].tz_convert(ET).date() <= c.roll_date)}
    # regimes
    d = _daily_table(df)
    rep["daily"] = {"days": len(d), "first_close": float(d["rth_close"].iloc[0]), "last_close": float(d["rth_close"].iloc[-1]),
                    "price_min": float(df["low"].min()), "price_max": float(df["high"].max()),
                    "mean_rth_ret_pct": float(d["ret_pct"].mean()), "sd_rth_ret_pct": float(d["ret_pct"].std()),
                    "median_range_pct": float(d["range_pct"].median()), "median_rv_pct": float(d["rv_pct"].median()),
                    "trend_day_share": float(d["trend_day"].mean()), "up_day_share": float((d["ret_pct"] > 0).mean())}
    mon = d.groupby(pd.to_datetime(pd.Series(d.index.astype(str))).dt.to_period("M").to_numpy())
    rep["monthly"] = {str(k): {"days": len(g), "sum_rth_ret_pct": float(g["ret_pct"].sum()),
                               "median_range_pct": float(g["range_pct"].median()), "median_rv_pct": float(g["rv_pct"].median()),
                               "trend_day_share": float(g["trend_day"].mean())} for k, g in mon}
    d.to_csv(OUT / f"daily_regimes_{key}.csv")
    return rep


def stage_integrity():
    rep = {k: _integrity_one(k) for k in ("MNQZ26_EXT", "MNQU25")}
    a, _ = load("MNQZ26_EXT")
    b, _ = load("MNQZ26_MAIN_FROZEN")
    common = a.index.intersection(b.index)
    cols = ["open", "high", "low", "close", "volume"]
    neq = (a.loc[common, cols] != b.loc[common, cols]).any(axis=1)
    rep["ext_vs_frozen"] = {"common": int(len(common)), "differing_bars": int(neq.sum()),
                            "examples": [{"t": str(t), "ext": a.loc[t, cols].tolist(), "frozen": b.loc[t, cols].tolist()}
                                         for t in common[neq.to_numpy()][:19]]}
    # pooled volatility terciles (thresholds from both samples) -> regime comparison
    d1 = pd.read_csv(OUT / "daily_regimes_MNQZ26_EXT.csv", index_col=0)
    d2 = pd.read_csv(OUT / "daily_regimes_MNQU25.csv", index_col=0)
    q = pd.concat([d1["rv_pct"], d2["rv_pct"]]).quantile([1 / 3, 2 / 3]).to_numpy()
    rep["pooled_rv_terciles_pct"] = q.tolist()
    for k, d in (("MNQZ26_EXT", d1), ("MNQU25", d2)):
        lab = np.where(d["rv_pct"] <= q[0], "LOW", np.where(d["rv_pct"] <= q[1], "MID", "HIGH"))
        rep[k]["vol_regime_days"] = pd.Series(lab).value_counts().to_dict()
    dump("integrity_phase_n.json", rep)


# --------------------------------------------------------------------------------------- replicate
def _code_hashes() -> dict:
    files = ["src/nasdaq_trader/research/hypotheses.py", "src/nasdaq_trader/research/eventstudy.py",
             "docs/phase_n/HYPOTHESIS_REGISTRY.md", "tools/phase_n_runs.py"]
    return {f: (sha256_file(HERE / f) if (HERE / f).exists() else None) for f in files}


PASS_RULE = {"min_trades": 20, "alpha_boot": 0.05, "alpha_null": 0.05}


def _passes(sb: dict, ss: dict, nl: dict) -> tuple[bool, list[str]]:
    why = []
    if sb.get("n", 0) < PASS_RULE["min_trades"]:
        why.append(f"n={sb.get('n', 0)} < {PASS_RULE['min_trades']}")
    if not sb.get("mean_pts", -1) > 0:
        why.append("mean net (base) <= 0")
    if not ss.get("mean_pts", -1) > 0:
        why.append("mean net (stress) <= 0")
    if not sb.get("p_boot_one_sided", 1) < PASS_RULE["alpha_boot"]:
        why.append(f"bootstrap p={sb.get('p_boot_one_sided')} >= {PASS_RULE['alpha_boot']}")
    if not nl.get("p_null_one_sided", 1) < PASS_RULE["alpha_null"]:
        why.append(f"random-time null p={nl.get('p_null_one_sided')} >= {PASS_RULE['alpha_null']}")
    return (not why), why


def _scaled_hold(ev: pd.DataFrame, f: float) -> pd.DataFrame:
    e = ev.copy()
    e["exit_time"] = e["time"] + (e["exit_time"] - e["time"]) * f
    return e


def stage_replicate():
    from nasdaq_trader.research.eventstudy import (BASE, STRESS, ZERO, BarArrays, evaluate_events,
                                                   random_time_null, summarize)
    from nasdaq_trader.research.hypotheses import REGISTRY, Ctx
    from nasdaq_trader.stats.inference import holm
    res: dict = {"code_sha256": _code_hashes(), "pass_rule": PASS_RULE, "samples": {}, "hypotheses": {}}
    for sname in ("N_SAMPLE_2025", "N_SAMPLE_2026"):
        df, a, b, prov = split_frame(sname, warmup_days=40)
        x, ba = Ctx(df), BarArrays(df)
        res["samples"][sname] = {"dataset": portable_path(prov.path), "sha256": prov.sha256, "start": str(a), "end": str(b),
                                 "bars_in_frame": len(df), "first_bar": str(df.index[0])}
        for h in REGISTRY:
            t0 = time.time()
            ev = h.detector(x)
            ev = ev[(ev["time"] >= a) & (ev["time"] < b)] if len(ev) else ev
            out: dict = {"events": int(len(ev))}
            tr = evaluate_events(df, ev, BASE, h.allow_cross_day, b=ba)
            tr_s = evaluate_events(df, ev, STRESS, h.allow_cross_day, b=ba)
            tr_0 = evaluate_events(df, ev, ZERO, h.allow_cross_day, b=ba)
            out["base"], out["stress"], out["zero_cost"] = summarize(tr), summarize(tr_s), summarize(tr_0)
            out["null"] = random_time_null(df, tr, BASE, runs=2000, allow_cross_day=h.allow_cross_day,
                                           window=(a, b), b=ba)
            if len(tr):
                flip = tr.copy()
                flip["net_pts"] = -flip["gross_pts"] - BASE.points
                flip["direction"] = -flip["direction"]
                out["flipped_direction"] = {k: v for k, v in summarize(flip, n_boot=2000).items()
                                            if k in ("n", "mean_pts", "p_boot_one_sided", "profit_factor")}
            out["hold_x0.5"] = {k: v for k, v in summarize(evaluate_events(df, _scaled_hold(ev, .5), BASE, h.allow_cross_day, b=ba), n_boot=2000).items()
                                if k in ("n", "mean_pts", "p_boot_one_sided")} if len(ev) else {}
            out["hold_x2"] = {k: v for k, v in summarize(evaluate_events(df, _scaled_hold(ev, 2.), BASE, h.allow_cross_day, b=ba), n_boot=2000).items()
                              if k in ("n", "mean_pts", "p_boot_one_sided")} if len(ev) else {}
            ok, why = _passes(out["base"], out["stress"], out["null"])
            out["passes"], out["fail_reasons"] = ok, why
            out["seconds"] = round(time.time() - t0, 1)
            res["hypotheses"].setdefault(h.hid, {"name": h.name, "benchmark": h.benchmark})[sname] = out
            tr.to_csv(OUT / f"trades_{sname}_{h.hid}.csv", index=False)
            log(f"{sname} {h.hid} n={out['base'].get('n')} mean={out['base'].get('mean_pts')} "
                f"p={out['base'].get('p_boot_one_sided')} pnull={out['null'].get('p_null_one_sided')} pass={ok}")
    # verdicts, family-wise view and pooled descriptive numbers
    hyps = [k for k, v in res["hypotheses"].items() if not v["benchmark"]]
    for sname in ("N_SAMPLE_2025", "N_SAMPLE_2026"):
        ps = [res["hypotheses"][k][sname]["base"].get("p_boot_one_sided", 1.0) or 1.0 for k in hyps]
        for k, ph in zip(hyps, holm(ps)):
            res["hypotheses"][k][sname]["p_boot_holm_within_sample"] = ph
    for k, v in res["hypotheses"].items():
        both = v["N_SAMPLE_2025"]["passes"] and v["N_SAMPLE_2026"]["passes"]
        v["verdict"] = ("PROMISING - replicated in both samples; needs a prospective forward test" if both else
                        "REJECTED - did not pass in both samples")
        if v["benchmark"]:
            v["verdict"] = "BENCHMARK (reference only)"
        frames = [pd.read_csv(OUT / f"trades_{s}_{k}.csv") for s in ("N_SAMPLE_2025", "N_SAMPLE_2026")]
        pooled = pd.concat([f for f in frames if len(f)], ignore_index=True) if any(len(f) for f in frames) else pd.DataFrame()
        v["pooled_descriptive"] = {kk: vv for kk, vv in summarize(pooled).items()
                                   if kk in ("n", "mean_pts", "mean_usd", "profit_factor", "p_boot_one_sided",
                                             "mde_pts_80pct_power", "sd_pts")} if len(pooled) else {"n": 0}
    dump("replication_results.json", res)


# ----------------------------------------------------------------------------------------- failure
TRADE_SPLITS = {"DEV": "MNQZ26_EXT", "VAL": "MNQZ26_EXT", "EXPLORATORY_2025": "MNQU25"}
SPLIT_WINDOWS = {"DEV": ("2026-09-10 22:00:00+00:00", "2026-11-14 00:00:00+00:00"),
                 "VAL": ("2026-11-14 00:00:00+00:00", "2026-11-21 00:00:00+00:00"),
                 "EXPLORATORY_2025": ("2025-06-12 22:00:00+00:00", "2025-09-11 00:00:00+00:00")}


def _sim_trades(df, b, rows, end_pos, costs, entry_shift=0, stop_extra_ticks=0, rng=None, bucket_pool=None,
                flip=False):
    from nasdaq_trader.research.bracket import TICK, round_target, simulate
    o, h, l, c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    nets, reasons = [], []
    for r in rows:
        d = -r["d"] if flip else r["d"]
        e = r["e"] + entry_shift
        if bucket_pool is not None:
            pool = bucket_pool.get(r["bucket"], bucket_pool["_all"])
            e = int(rng.choice(pool))
        if e > end_pos:
            continue
        ep = o[e] + d * costs.entry_slip_ticks * TICK
        dist = r["dist"] + stop_extra_ticks * TICK
        stop = ep - d * dist
        tgt = round_target(ep, stop, r["rr"], d) if np.isfinite(r["rr"]) else None
        _, _, why, net, _ = simulate(o, h, l, c, e, d, stop, tgt, end_pos, costs, entry_price=ep)
        nets.append(net)
        reasons.append(why)
    return np.array(nets), reasons


def stage_failure():
    from nasdaq_trader.data.sessions import session_labels
    from nasdaq_trader.research.bracket import BracketCosts, simulate
    rep: dict = {"note": "existing trade lists from reports/real (DEV, VAL, EXPLORATORY_2025); the evaluated "
                         "holdout trades are deliberately NOT used, so they cannot shape new hypotheses"}
    costs = BracketCosts()
    rng = np.random.default_rng(7)
    for split_name, key in TRADE_SPLITS.items():
        df, _ = load(key)
        a, bnd = (pd.Timestamp(t) for t in SPLIT_WINDOWS[split_name])
        b_ix = df.index
        end_pos = int(np.searchsorted(b_ix, bnd) - 1)
        mod = et_minute_of_day(b_ix)
        bucket = mod // 30
        inwin = np.nonzero((b_ix >= a) & (b_ix < bnd))[0]
        pools = {k: inwin[bucket[inwin] == k] for k in np.unique(bucket[inwin])}
        pools["_all"] = inwin
        o, h, l, c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
        for strat in ("EMA_V5B", "EMA_V5C", "ICT_MTF"):
            f = REAL / f"trades_{split_name}_{strat}.csv"
            if not f.exists():
                continue
            tr = pd.read_csv(f)
            if tr.empty:
                continue
            en = pd.to_datetime(tr["entry_time"], utc=True)
            e_pos = np.searchsorted(b_ix, en)
            dist = (tr["entry_price"] - tr["stop_price"]).abs().to_numpy(float)
            rr = ((tr["target_price"] - tr["entry_price"]).abs() / (tr["entry_price"] - tr["stop_price"]).abs()).to_numpy(float)
            d = tr["direction"].to_numpy(int)
            slip_usd = 0.5 * (1 + (tr["exit_reason"] == "STOP").astype(int))
            r: dict = {"trades": len(tr), "net": float(tr["net_pnl"].sum()), "gross": float(tr["gross_pnl"].sum()),
                       "commission": float(tr["commission"].sum()), "slippage_est_usd": float(slip_usd.sum())}
            r["net_before_all_costs"] = r["gross"] + r["slippage_est_usd"]
            wins, losses = tr.loc[tr["net_pnl"] > 0, "net_pnl"], -tr.loc[tr["net_pnl"] <= 0, "net_pnl"]
            r["win_rate"] = float((tr["net_pnl"] > 0).mean())
            r["avg_win"], r["avg_loss"] = float(wins.mean()) if len(wins) else 0.0, float(losses.mean()) if len(losses) else 0.0
            r["breakeven_win_rate"] = r["avg_loss"] / (r["avg_win"] + r["avg_loss"]) if (r["avg_win"] + r["avg_loss"]) else None
            r["exit_reasons"] = tr.groupby("exit_reason")["net_pnl"].agg(["count", "sum"]).to_dict("index")
            r["stop_distance_pts"] = {"p10": float(np.quantile(dist, .1)), "median": float(np.median(dist)),
                                      "p90": float(np.quantile(dist, .9))}
            r["cost_share_of_risk_median"] = float(np.median(1.5 / np.maximum(dist, .25)))
            losers = tr["net_pnl"] <= 0
            r["losers_reaching_1R_in_favour"] = float((tr.loc[losers, "mfe_points"] >= dist[losers.to_numpy()]).mean()) if losers.any() else None
            r["by_session"] = tr.groupby(session_labels(pd.DatetimeIndex(en)))["net_pnl"].agg(["count", "sum"]).to_dict("index")
            r["by_direction"] = tr.groupby("direction")["net_pnl"].agg(["count", "sum"]).to_dict("index")
            rows = [{"k": k, "e": int(e_pos[k]), "d": int(d[k]), "dist": float(dist[k]), "rr": float(rr[k]),
                     "bucket": int(bucket[min(e_pos[k], len(bucket) - 1)])} for k in range(len(tr)) if e_pos[k] <= end_pos]
            # simulator check against the engine's recorded exits
            agree, sim_net = 0, []
            for row in rows:
                k = row["k"]
                pos, px, why, net, _ = simulate(o, h, l, c, row["e"], row["d"], float(tr["stop_price"].iat[k]),
                                                float(tr["target_price"].iat[k]) if np.isfinite(rr[k]) else None, end_pos,
                                                costs, entry_price=float(tr["entry_price"].iat[k]))
                agree += int(why == tr["exit_reason"].iat[k])
                sim_net.append(net)
            r["simulator_check"] = {"exit_reason_agreement": agree / max(len(rows), 1), "sim_net": float(np.sum(sim_net)),
                                    "engine_net": r["net"]}
            # counterfactuals
            mean_actual = float(tr["net_pnl"].mean())
            rand = [float(np.mean(_sim_trades(df, None, rows, end_pos, costs, rng=rng, bucket_pool=pools)[0])) for _ in range(200)]
            r["random_entry_same_exits"] = {"runs": 200, "mean_net_per_trade": float(np.mean(rand)),
                                            "p95": float(np.quantile(rand, .95)), "actual_mean_net_per_trade": mean_actual,
                                            "percentile_of_actual": float((np.array(rand) < mean_actual).mean())}
            r["same_entries_flipped_direction_mean"] = float(np.mean(_sim_trades(df, None, rows, end_pos, costs, flip=True)[0]))
            r["entry_delay_mean_net"] = {str(s): float(np.mean(_sim_trades(df, None, rows, end_pos, costs, entry_shift=s)[0]))
                                         for s in (0, 1, 3, 5)}
            r["stop_buffer_mean_net"] = {str(t): float(np.mean(_sim_trades(df, None, rows, end_pos, costs, stop_extra_ticks=t)[0]))
                                         for t in (0, 2, 4, 8)}
            # stop-hunt rate: stopped trades whose original target was reached within 4 h after the stop
            hunts = 0
            stopped = tr.index[tr["exit_reason"] == "STOP"]
            for k in stopped:
                xp = int(np.searchsorted(b_ix, pd.Timestamp(tr["exit_time"].iat[k])))
                seg = slice(xp + 1, min(xp + 241, end_pos + 1))
                tgt = float(tr["target_price"].iat[k])
                hit = (h[seg] >= tgt).any() if d[k] > 0 else (l[seg] <= tgt).any()
                hunts += int(hit)
            r["stopped_then_target_within_4h_share"] = hunts / max(len(stopped), 1)
            rep[f"{split_name}/{strat}"] = r
            log(f"failure {split_name} {strat} done")
    dump("failure_analysis.json", rep)


# --------------------------------------------------------------------------------------------- ict
def stage_ict():
    """ICT_MTF component diagnostics: does each building block carry information on its own?"""
    from nasdaq_trader.data.timeframes import resample
    from nasdaq_trader.engines.structure import structure_events, swings
    from nasdaq_trader.research.eventstudy import BASE, BarArrays, evaluate_events, random_time_null, summarize
    from nasdaq_trader.strategies.ict_mtf import latest_event_dir_by_bar, legacy_sweeps
    rep: dict = {}
    for sname in ("N_SAMPLE_2025", "N_SAMPLE_2026"):
        df, a, b, _ = split_frame(sname, warmup_days=40)
        ba = BarArrays(df)
        frames = {"1M": df}
        for nm, tf in (("5M", "5min"), ("1H", "1h"), ("4H", "4h")):
            frames[nm] = resample(df, tf, mode="session", complete_only=True)
        sw = {nm: swings(fr, 2) for nm, fr in frames.items()}
        r: dict = {}
        # (a) confirmation lag: how far price has already moved when a swing becomes known
        for nm in ("5M", "1H", "4H"):
            fr, s = frames[nm], sw[nm]
            cc = fr["close"].to_numpy(float)
            moved = np.abs(cc[s["confirm_idx"].to_numpy()] - s["price"].to_numpy(float))
            med_rng = float((fr["high"] - fr["low"]).median())
            r[f"swing_lag_{nm}"] = {"swings": len(s), "confirm_delay_bars": 2,
                                    "median_move_by_confirmation_pts": float(np.median(moved)),
                                    "p90_move_pts": float(np.quantile(moved, .9)), "median_bar_range_pts": med_rng}
        # (b) 5M liquidity sweep (ICT definition) -> reversal over 30 minutes
        m5 = frames["5M"]
        sweeps = legacy_sweeps(m5, sw["5M"], 2)
        t = m5.index[sweeps["candle"].to_numpy()]
        ev = pd.DataFrame({"time": t, "direction": sweeps["direction"].to_numpy(int), "exit_time": t + pd.Timedelta(minutes=30)})
        ev = ev[(ev["time"] >= a) & (ev["time"] < b) & ev["time"].isin(df.index)]
        tr = evaluate_events(df, ev, BASE, b=ba)
        r["sweep_5m_reversal_30m"] = {"events": len(ev), **{k: v for k, v in summarize(tr).items() if k in (
            "n", "mean_pts", "p_boot_one_sided", "profit_factor", "mde_pts_80pct_power")},
            "null": random_time_null(df, tr, BASE, runs=1000, window=(a, b), b=ba)}
        # (c) 4H/1H bias agreement -> next 60 minutes (decisions on each completed 1H bar inside RTH)
        h1, h4 = frames["1H"], frames["4H"]
        d1 = latest_event_dir_by_bar(structure_events(h1, sw["1H"]), len(h1))
        d4 = latest_event_dir_by_bar(structure_events(h4, sw["4H"]), len(h4))
        k4 = h4.index.searchsorted(h1.index, side="right") - 1
        bias = np.where((k4 >= 0) & (d1 == d4[np.clip(k4, 0, None)]), d1, 0)
        mod_h = et_minute_of_day(h1.index)
        sel = (bias != 0) & (mod_h >= 600) & (mod_h < 900) & h1.index.isin(df.index)
        ev = pd.DataFrame({"time": h1.index[sel], "direction": bias[sel], "exit_time": h1.index[sel] + pd.Timedelta(minutes=60)})
        ev = ev[(ev["time"] >= a) & (ev["time"] < b)]
        tr = evaluate_events(df, ev, BASE, b=ba)
        r["bias_4h_1h_next_60m"] = {"events": len(ev), "share_of_rth_hours_with_bias": float(sel.sum() / max(((mod_h >= 600) & (mod_h < 900)).sum(), 1)),
                                    **{k: v for k, v in summarize(tr).items() if k in ("n", "mean_pts", "p_boot_one_sided", "hit_rate")},
                                    "null": random_time_null(df, tr, BASE, runs=1000, window=(a, b), b=ba)}
        # (d) 1M structure event in the bias direction -> next 30 minutes
        ev1 = structure_events(df, sw["1M"])
        kk = h1.index.searchsorted(df.index[ev1["idx"].to_numpy()], side="right") - 1
        bb = np.where(kk >= 0, bias[np.clip(kk, 0, None)], 0)
        m = (ev1["direction"].to_numpy() == bb) & (bb != 0)
        tt = df.index[ev1["idx"].to_numpy()[m]]
        ev = pd.DataFrame({"time": tt, "direction": bb[m], "exit_time": tt + pd.Timedelta(minutes=30)})
        mm = et_minute_of_day(pd.DatetimeIndex(ev["time"])) if len(ev) else np.array([])
        ev = ev[(ev["time"] >= a) & (ev["time"] < b) & (mm >= 570) & (mm < 930)]
        tr = evaluate_events(df, ev, BASE, b=ba)
        r["structure_1m_with_bias_next_30m"] = {"events": len(ev), **{k: v for k, v in summarize(tr).items() if k in (
            "n", "mean_pts", "p_boot_one_sided", "profit_factor")}, "null": random_time_null(df, tr, BASE, runs=1000, window=(a, b), b=ba)}
        rep[sname] = r
        log(f"ict diagnostics {sname} done")
    dump("ict_component_diagnostics.json", rep)


STAGES = {"data05": stage_data05, "integrity": stage_integrity, "replicate": stage_replicate,
          "failure": stage_failure, "ict": stage_ict}


def main():
    stage = sys.argv[1]
    t0 = time.time()
    log(f"=== phase_n stage {stage} start")
    try:
        STAGES[stage]()
    except Exception:
        log(traceback.format_exc())
        raise
    finally:
        if EXEMPT_LOG:
            with open(OUT / "quarantine_exemptions.jsonl", "a", encoding="utf-8") as fh:
                for e in EXEMPT_LOG:
                    fh.write(json.dumps({"utc": str(pd.Timestamp.now(tz="UTC")), **e}) + "\n")
        log(f"=== phase_n stage {stage} end ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
