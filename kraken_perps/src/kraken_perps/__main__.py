"""Command line: capture public data and run engine checks. No keys, no account, no orders."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .capture import capture_candles, capture_endpoint, load_candles, load_endpoint
from .contracts import spec_from_instruments
from .fees import APP_SCHEDULE, PRO_SCHEDULE, fee_schedule_from_payload
from .market_data import parse_funding
from .public_client import PublicClient
from .sim import RiskLimits, Simulator, flat, hold


def _epoch(s: str) -> int:
    d = datetime.fromisoformat(s)
    return int((d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="kraken_perps", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("capture-specs", help="snapshot /instruments, /instruments/status and /feeschedules")
    a.add_argument("--out", required=True, type=Path)
    a = sub.add_parser("capture-funding", help="snapshot historical funding rates")
    a.add_argument("--symbol", required=True)
    a.add_argument("--out", required=True, type=Path)
    a = sub.add_parser("capture-candles", help="capture candles for a UTC date range")
    a.add_argument("--symbol", required=True)
    a.add_argument("--interval", default="1h")
    a.add_argument("--tick-type", default="trade", choices=["trade", "mark", "spot"])
    a.add_argument("--start", required=True, help="ISO date/time, UTC")
    a.add_argument("--end", required=True, help="ISO date/time, UTC")
    a.add_argument("--out", required=True, type=Path)
    a = sub.add_parser("verify", help="re-hash a candle capture and report bars, forming bars and gaps")
    a.add_argument("run", type=Path)
    a = sub.add_parser("engine-check", help="run the simulator with a flat or fixed-hold position (not a strategy)")
    a.add_argument("--specs", required=True, type=Path, help="capture-specs run folder (the /instruments part)")
    a.add_argument("--candles", required=True, type=Path)
    a.add_argument("--funding", type=Path)
    a.add_argument("--fees", required=True, type=Path, help="capture-specs run folder (the /feeschedules part)")
    a.add_argument("--fee-schedule", default=PRO_SCHEDULE, help=f"default {PRO_SCHEDULE!r}; app: {APP_SCHEDULE!r}")
    a.add_argument("--prior-volume", type=float, default=0.0, help="30-day USD volume before the run")
    a.add_argument("--platform", default="europa")
    a.add_argument("--hold", type=float, default=0.0, help="fixed position in contracts; 0 = flat")
    a.add_argument("--equity", type=float, default=1000.0)
    a.add_argument("--max-leverage", type=float, default=5.0)
    args = ap.parse_args(argv)

    if args.cmd == "capture-specs":
        c = PublicClient()
        for path, name in (("/derivatives/api/v3/instruments", "instruments"),
                           ("/derivatives/api/v3/instruments/status", "instruments_status"),
                           ("/derivatives/api/v3/feeschedules", "feeschedules")):
            print(capture_endpoint(c, path, None, args.out, name))
    elif args.cmd == "capture-funding":
        print(capture_endpoint(PublicClient(), "/derivatives/api/v3/historical-funding-rates",
                               {"symbol": args.symbol}, args.out, f"funding_{args.symbol}"))
    elif args.cmd == "capture-candles":
        print(capture_candles(PublicClient(), args.symbol, args.interval, _epoch(args.start), _epoch(args.end),
                              args.out, args.tick_type))
    elif args.cmd == "verify":
        print(json.dumps(load_candles(args.run)[1], indent=1))
    elif args.cmd == "engine-check":
        candles, rep = load_candles(args.candles)
        spec = spec_from_instruments(load_endpoint(args.specs), rep["symbol"], platform=args.platform)
        funding = parse_funding(load_endpoint(args.funding)) if args.funding else []
        fees = fee_schedule_from_payload(load_endpoint(args.fees), args.fee_schedule, args.prior_volume)
        sim = Simulator(spec, candles, rep["interval"], fees, funding,
                        limits=RiskLimits(max_leverage=args.max_leverage), initial_equity=args.equity)
        res = sim.run(hold(args.hold) if args.hold else flat)
        print(json.dumps({"data": rep, "metrics": res.metrics,
                          "events": [e.__dict__ for e in res.events][:20]}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
