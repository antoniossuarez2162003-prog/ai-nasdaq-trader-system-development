import json

import pandas as pd

from nasdaq_trader.cli import main
from nasdaq_trader.dashboard.report import render
from nasdaq_trader.data.loader import write_ninjatrader
from nasdaq_trader.data.synthetic import make_bars


def test_cli_end_to_end(tmp_path, capsys):
    df = make_bars("2026-10-04 22:00", "2026-10-17 00:00", seed=8, vol_points=3.5)
    f = tmp_path / "syn.txt"
    write_ninjatrader(df, f)
    assert main(["validate", str(f), "--kind", "SYNTHETIC"]) == 0
    assert json.loads(capsys.readouterr().out)["passed"]
    out = tmp_path / "bt"
    assert main(["backtest", str(f), "--kind", "SYNTHETIC", "--strategy", "ORB", "--out", str(out)]) == 0
    capsys.readouterr()
    html = (out / "dashboard.html").read_text()
    assert "SIMULATION ONLY" in html and "authorization_id" in html and "<script" in html
    assert "http://" not in html.replace("http://127.0.0.1", "") and "https://" not in html
    assert main(["verify-journal", str(out / "journal.jsonl")]) == 0
    assert json.loads(capsys.readouterr().out)["ok"]
    assert main(["strategies"]) == 0


def test_render_handles_empty():
    h = render("empty", {"trades": 0}, pd.DataFrame(), None, {})
    assert "<!DOCTYPE html>" in h
