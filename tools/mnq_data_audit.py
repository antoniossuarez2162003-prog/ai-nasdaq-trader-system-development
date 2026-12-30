"""Read-only MNQ data-quality audit (MNQ_MASTER_AUDIT_20261228, Phase B).

Opens every known dataset read-only, converts it IN MEMORY to a UTC bar-close index (the project
convention), and reports identity, coverage, session coverage, gaps, malformed/off-grid candles and
suspicious prices.  No file is modified, nothing is filled, rolled, adjusted or repaired.
Datasets overlapping the consumed final holdout are passed through registry.guard(..., "DATA_INTEGRITY"):
only data-quality statistics are computed for them - no returns, no strategy output.

  python tools/mnq_data_audit.py --out reports/master_audit/data
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nasdaq_trader.contracts import MNQ  # noqa: E402
from nasdaq_trader.data.cleaning import closed_market_mask  # noqa: E402
from nasdaq_trader.data.loader import load_ninjatrader, sha256_file  # noqa: E402
from nasdaq_trader.data.registry import guard, quarantine_mask  # noqa: E402
from nasdaq_trader.data.rollover import front_month_report, parse_contract  # noqa: E402
from nasdaq_trader.data.sessions import SESSION_WINDOWS, session_labels, trading_date  # noqa: E402
from nasdaq_trader.data.validation import validate  # noqa: E402

PROJ = ROOT.parent
OOS = PROJ / "OOS_DATA"
SESSIONS = list(SESSION_WINDOWS) + ["OFF"]

# (id, relative path, reader, instrument identity, contract code or None, classification, source/provenance)
DATASETS = [
    ("MNQZ26_MAIN", "OOS_DATA/MNQ_DEC26_2026_09_TO_11.txt", "nt", "MNQ", "MNQZ26", "EXACT-CONTRACT LABEL, PROVENANCE UNRECORDED",
     "NinjaTrader-format export; exporting provider/account not recorded (Phase N DATA-06 style caveat)"),
    ("MNQZ26_EXT", "CLAUDE_REVIEW_2/mnq_dec26_1m_extended.txt", "nt", "MNQ", "MNQZ26", "EXACT-CONTRACT LABEL, PROVENANCE UNRECORDED",
     "earlier NinjaTrader-format export of the same contract; overlaps MAIN (19 value differences recorded 2026-12-21)"),
    ("MNQZ26_WEEK", "mnq_dec26_1m.txt", "nt", "MNQ", "MNQZ26", "SUBSET", "one-week subset of the Dec-26 exports"),
    ("MNQZ26_SAMPLE", "CLAUDE_REVIEW/mnq_data_sample.txt", "nt", "MNQ", "MNQZ26", "SUBSET", "100-bar parser sample"),
    ("MNQZ26_OOS_1115_1120", "OOS_DATA/MNQ_OOS_1M_20261115_TO_20261120.txt", "nt", "MNQ", "MNQZ26", "DERIVED EXTRACT",
     "strict extraction from MNQZ26_MAIN (2026-12-21); not independent"),
    ("MNQU25", "OOS_DATA/MNQ_SEP25_2025_06_TO_09.txt", "nt", "MNQ", "MNQU25", "UNVERIFIED_MNQ",
     "NinjaTrader-format, no provenance record (Phase N DATA-06)"),
    ("YAHOO_MNQ_CONT", "OOS_DATA/MNQ_YAHOO_1M_20261121_TO_20261221.csv", "yahoo_csv", "MNQ", None, "CONTINUOUS (MNQ=F), REJECTED",
     "Yahoo Finance chart API, MNQ=F continuous; bar-open stamps shifted +1 min by the downloader"),
    ("NQ_PROXY_HOLDOUT", "OOS_DATA/NQ_PROXY/NQ_PROXY_1M_20261122_TO_20261217.txt", "nt", "NQ", None, "NQ PROXY (NQ1 continuous, unadjusted)",
     "public NQ1 1-minute endpoint, shifted +1 min to bar close; NOT MNQ"),
    ("NQ1_RAW_1121_1218", "OOS_DATA/NQ_PROXY/NQ1_1M_20261121_TO_20261218.csv", "nq1_csv", "NQ", None, "NQ PROXY RAW", "public NQ1 1-minute endpoint (bar-open)"),
    ("NQ1_RAW_1114_1118", "OOS_DATA/NQ_PROXY/NQ1_1M_20261114_TO_20261118.csv", "nq1_csv", "NQ", None, "NQ PROXY RAW", "public NQ1 1-minute endpoint (bar-open)"),
    ("NQ1_RAW_0406_0408", "OOS_DATA/NQ_PROXY/NQ1_1M_20260406_TO_20260408.csv", "nq1_csv", "NQ", None, "NQ PROXY RAW", "public NQ1 1-minute endpoint (bar-open)"),
    ("MARKETPARQUET_MNQ", "OOS_DATA/FREE_MNQ_SAMPLE/MNQ_SAMPLE_1M_20260406_TO_20260410.csv", "et_open_csv", "MNQ", None,
     "CONTINUOUS RATIO-ADJUSTED", "MarketParquet free sample (ET bar-open stamps, ratio-adjusted)"),
    ("SYNTHETIC", "mnq_synthetic_test.csv", "synthetic_csv", "MNQ", None, "SYNTHETIC", "generated test data; not market data"),
    ("YAHOO_MNQZ26_JSON_1207_1214", "OOS_DATA/YAHOO_CONTRACT/MNQZ26_chunk_20261207_TO_20261214.json", "yahoo_json", "MNQ", "MNQZ26",
     "EXACT CONTRACT (Yahoo), UNCORROBORATED", "Yahoo chart API MNQZ26.CME raw response (bar-open epoch stamps)"),
]


def _frame(ts: pd.DatetimeIndex, df: pd.DataFrame) -> pd.DataFrame:
    out = df[["open", "high", "low", "close", "volume"]].astype(float)
    out.index = pd.DatetimeIndex(ts, name="time")
    return out


def read(kind: str, path: Path) -> tuple[pd.DataFrame, str]:
    if kind == "nt":
        df, _ = load_ninjatrader(path, instrument="MNQ", kind="UNVERIFIED_MNQ")
        return df, "file stamps = bar close UTC (NinjaTrader end-of-bar)"
    if kind == "yahoo_csv":
        raw = pd.read_csv(path, dtype={"timestamp": str})
        ts = pd.to_datetime(raw["timestamp"], format="%Y%m%d %H%M%S", utc=True)
        return _frame(ts, raw), "file stamps = bar close UTC (downloader shifted Yahoo bar-open +1 min)"
    if kind == "nq1_csv":
        raw = pd.read_csv(path)
        ts = pd.to_datetime(raw["datetime_utc"], utc=True) + pd.Timedelta(minutes=1)
        return _frame(ts, raw), "file stamps = bar OPEN UTC; +1 min applied in memory"
    if kind == "et_open_csv":
        raw = pd.read_csv(path)
        ts = pd.to_datetime(raw["timestamp"]).dt.tz_localize("America/New_York", ambiguous="NaT", nonexistent="NaT")
        ts = ts.dt.tz_convert("UTC") + pd.Timedelta(minutes=1)
        return _frame(ts, raw), "file stamps = bar OPEN US/Eastern (naive); localized + 1 min in memory"
    if kind == "synthetic_csv":
        raw = pd.read_csv(path)
        ts = pd.to_datetime(raw.iloc[:, 0], utc=True)
        note = "file stamps = UTC, convention undocumented (synthetic)"
        if "volume" not in raw.columns:
            raw = raw.assign(volume=0.0)    # in-memory only, so OHLC can be checked; file has no volume
            note += "; NO volume column in file"
        return _frame(ts, raw), note
    if kind == "yahoo_json":
        j = json.loads(path.read_text(encoding="utf-8"))["chart"]["result"][0]
        q = j["indicators"]["quote"][0]
        raw = pd.DataFrame({k: q[k] for k in ("open", "high", "low", "close", "volume")})
        ts = pd.to_datetime(pd.Series(j["timestamp"]), unit="s", utc=True) + pd.Timedelta(minutes=1)
        raw.index = ts
        raw = raw.dropna(how="all")
        return _frame(raw.index, raw), f"Yahoo bar-open epoch; +1 min in memory; {len(j['timestamp'])} stamps, all-null rows dropped"
    raise ValueError(kind)


def session_coverage(idx: pd.DatetimeIndex) -> dict:
    grid = pd.date_range(idx[0], idx[-1], freq="1min")
    grid = grid[~closed_market_mask(grid)]
    exp = pd.Series(session_labels(grid)).value_counts()
    got = pd.Series(session_labels(idx)).value_counts()
    out = {}
    for s in SESSIONS:
        e, g = int(exp.get(s, 0)), int(got.get(s, 0))
        out[s] = {"bars": g, "expected_open_minutes": e, "coverage_pct": round(100 * g / e, 2) if e else None}
    closed = int(closed_market_mask(idx).sum())
    out["GLOBEX_CLOSED_or_MAINTENANCE_bars"] = closed
    return out


def audit(rec) -> dict:
    did, rel, kind, instr, code, cls, src = rec
    path = PROJ / rel
    r = {"id": did, "path": rel, "instrument": instr, "contract": code, "classification": cls, "source": src}
    if not path.exists():
        r["error"] = "MISSING"
        return r
    r.update(sha256=sha256_file(path).upper(), bytes=path.stat().st_size)
    try:
        df, conv = read(kind, path)
    except Exception as e:  # report, never repair
        r["error"] = f"UNREADABLE: {e!r}"[:300]
        return r
    r["timestamp_convention"] = conv
    nat = int(df.index.isna().sum())
    if nat:
        r["unparseable_or_dst_ambiguous_stamps"] = nat
        df = df[~df.index.isna()]
    q = int(quarantine_mask(df.index).sum())
    r["bars_in_consumed_holdout_window"] = q
    if q:
        guard(df, "DATA_INTEGRITY")   # explicit, logged exemption: quality statistics only
    idx = df.index
    d = pd.Series(idx[1:] - idx[:-1]).dt.total_seconds() / 60 if len(idx) > 1 else pd.Series([np.nan])
    r["timeframe_minutes_median"] = float(np.nanmedian(d)) if len(d) else None
    r.update(rows=len(df), first_close_utc=str(idx.min()), last_close_utc=str(idx.max()))
    td = pd.Series(trading_date(idx.sort_values())).astype(str)
    r["trading_dates"] = {"n": int(td.nunique()), "first": td.iloc[0], "last": td.iloc[-1]}
    rep = validate(df, MNQ, require_tick_grid=False)
    r["validation"] = {"errors": rep.errors, "warnings": rep.warnings, "gaps_by_category": rep.gaps_by_category,
                       "n_outliers": len(rep.outliers), "outliers_first10": rep.outliers[:10],
                       "gap_details_first15": rep.gap_details[:15]}
    rng = (df["high"] - df["low"])
    r["max_1m_range"] = {"points": float(rng.max()), "at": str(rng.idxmax())}
    cc = df["close"].diff().abs()
    r["max_abs_close_change"] = {"points": float(cc.max()), "at": str(cc.idxmax())} if len(df) > 1 else None
    r["zero_volume_bars"] = int((df["volume"] == 0).sum())
    if idx.is_monotonic_increasing and not idx.duplicated().any() and len(idx) > 1:
        r["session_coverage"] = session_coverage(idx)
        # per trading date completeness vs expected open minutes
        grid = pd.date_range(idx[0], idx[-1], freq="1min")
        grid = grid[~closed_market_mask(grid)]
        e = pd.Series(1, index=trading_date(grid)).groupby(level=0).sum()
        g = pd.Series(1, index=trading_date(idx)).groupby(level=0).sum()
        frac = (g.reindex(e.index).fillna(0) / e)
        r["days_ge_95pct_complete"] = int((frac >= 0.95).sum())
        r["days_lt_80pct_complete"] = {str(k)[:10]: round(float(v), 3) for k, v in frac[frac < 0.80].items()}
    if code:
        r["front_month"] = front_month_report(idx, parse_contract(code))
    return r


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="reports/master_audit/data")
    a = ap.parse_args()
    out = ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)
    results = []
    for rec in DATASETS:
        res = audit(rec)
        results.append(res)
        print(res["id"], res.get("rows"), res.get("first_close_utc"), res.get("last_close_utc"),
              (res.get("validation") or {}).get("errors"), res.get("error", ""), flush=True)
    (out / "mnq_data_audit.json").write_text(json.dumps(results, indent=1, default=str), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
