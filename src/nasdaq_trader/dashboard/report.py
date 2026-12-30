"""Self-contained static HTML dashboard (no external assets, no network).

Every trade row links back to: dataset sha256, strategy name+version, signal reason,
risk authorization id and the risk configuration in force."""
from __future__ import annotations

import html
import json
import math

import numpy as np
import pandas as pd

from ..stats.metrics import session_breakdown

CSS = """
.viz-root{color-scheme:light;--surface-1:#fff;--surface-2:#f6f6f4;--text-primary:#191919;--text-secondary:#666;
--grid:#e4e4e0;--series-1:#257de0;--neg:#c0392b;--pos:#1e7d32;font:14px/1.45 system-ui,sans-serif;
background:var(--surface-1);color:var(--text-primary);margin:0;padding:24px 32px;max-width:1280px}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme=light])) .viz-root{color-scheme:dark;--surface-1:#191919;
--surface-2:#232321;--text-primary:#efefef;--text-secondary:#9c9c9c;--grid:#333;--series-1:#338ced;--neg:#eb6263;--pos:#0aac23}}
h1{font-size:20px;margin:0 0 4px}h2{font-size:16px;margin:28px 0 8px}.sub{color:var(--text-secondary)}
.banner{background:var(--surface-2);border-left:4px solid var(--neg);padding:8px 12px;margin:12px 0}
.tiles{display:flex;flex-wrap:wrap;gap:12px;margin:12px 0}.tile{background:var(--surface-2);border-radius:8px;padding:10px 14px;min-width:120px}
.tile .v{font-size:20px;font-weight:600}.tile .k{color:var(--text-secondary);font-size:12px}
table{border-collapse:collapse;width:100%;font-size:12.5px}th,td{padding:4px 8px;border-bottom:1px solid var(--grid);text-align:right;white-space:nowrap}
th{color:var(--text-secondary);font-weight:500;position:sticky;top:0;background:var(--surface-1)}td.l,th.l{text-align:left}
.scroll{max-height:420px;overflow:auto}.neg{color:var(--neg)}.pos{color:var(--pos)}
svg text{fill:var(--text-secondary);font-size:11px}.tip{position:absolute;pointer-events:none;background:var(--surface-2);
border:1px solid var(--grid);border-radius:6px;padding:4px 8px;font-size:12px;display:none}
details{margin:8px 0}code{font-size:12px}
"""

JS = """
document.querySelectorAll('svg[data-series]').forEach(svg=>{
 const d=JSON.parse(svg.dataset.series),tip=document.getElementById('tip'),cross=svg.querySelector('.cross');
 const W=+svg.dataset.w,L=+svg.dataset.l,R=+svg.dataset.r;
 svg.addEventListener('mousemove',e=>{const b=svg.getBoundingClientRect();const x=(e.clientX-b.left)*W/b.width;
  const i=Math.max(0,Math.min(d.length-1,Math.round((x-L)/(W-L-R)*(d.length-1))));const px=L+i/(Math.max(d.length-1,1))*(W-L-R);
  cross.setAttribute('x1',px);cross.setAttribute('x2',px);cross.style.display='';
  tip.style.display='block';tip.style.left=(e.pageX+12)+'px';tip.style.top=(e.pageY-28)+'px';tip.textContent=d[i][0]+'  '+d[i][1];});
 svg.addEventListener('mouseleave',()=>{tip.style.display='none';cross.style.display='none'});});
"""


def _fmt(x, nd=2):
    if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))):
        return "—" if x is None or math.isnan(x) else ("∞" if x > 0 else "-∞")
    if isinstance(x, (int, np.integer)):
        return f"{x:,}"
    if isinstance(x, (float, np.floating)):
        return f"{x:,.{nd}f}"
    return html.escape(str(x))


def line_svg(series: pd.Series, title: str, fmt=lambda v: f"{v:,.2f}", w=1200, h=240, fill_neg=False) -> str:
    s = series.dropna()
    if len(s) < 2:
        return f"<p class=sub>{html.escape(title)}: not enough points</p>"
    if len(s) > 1500:
        s = s.iloc[np.linspace(0, len(s) - 1, 1500).astype(int)]
    L, R, T, B = 70, 16, 12, 26
    y = s.to_numpy(float)
    lo, hi = float(y.min()), float(y.max())
    if hi == lo:
        hi = lo + 1
    xs = L + np.arange(len(y)) / (len(y) - 1) * (w - L - R)
    ys = T + (hi - y) / (hi - lo) * (h - T - B)
    pts = " ".join(f"{a:.1f},{b:.1f}" for a, b in zip(xs, ys))
    grid = []
    for k in range(5):
        v = lo + (hi - lo) * k / 4
        gy = T + (hi - v) / (hi - lo) * (h - T - B)
        grid.append(f"<line x1={L} x2={w - R} y1={gy:.1f} y2={gy:.1f} stroke='var(--grid)'/>"
                    f"<text x={L - 6} y={gy + 4:.1f} text-anchor=end>{fmt(v)}</text>")
    ticks = np.linspace(0, len(s) - 1, 5).astype(int)
    anchor = ["start", "middle", "middle", "middle", "end"]
    labels = "".join(f"<text x={xs[i]:.1f} y={h - 6} text-anchor={anchor[n]}>{s.index[i]:%Y-%m-%d}</text>"
                     for n, i in enumerate(ticks))
    data = json.dumps([[f"{t:%Y-%m-%d %H:%M}", fmt(v)] for t, v in zip(s.index, y)])
    return (f"<h2>{html.escape(title)}</h2><svg viewBox='0 0 {w} {h}' width=100% role=img aria-label='{html.escape(title)}' "
            f"data-w={w} data-l={L} data-r={R} data-series='{html.escape(data)}'>{''.join(grid)}{labels}"
            f"<polyline fill=none stroke='var(--series-1)' stroke-width=2 stroke-linejoin=round points='{pts}'/>"
            f"<line class=cross y1={T} y2={h - B} stroke='var(--text-secondary)' style='display:none'/></svg>")


def table(df: pd.DataFrame, left=(), color_cols=()) -> str:
    if df is None or len(df) == 0:
        return "<p class=sub>none</p>"
    head = "".join(f"<th class={'l' if c in left else ''}>{html.escape(str(c))}</th>" for c in df.columns)
    rows = []
    for _, r in df.iterrows():
        cells = []
        for c in df.columns:
            v = r[c]
            cls = "l" if c in left else ""
            if c in color_cols and isinstance(v, (int, float, np.floating)) and not pd.isna(v):
                cls += " pos" if v > 0 else " neg" if v < 0 else ""
            cells.append(f"<td class='{cls}'>{_fmt(v) if not isinstance(v, pd.Timestamp) else f'{v:%Y-%m-%d %H:%M}'}</td>")
        rows.append("<tr>" + "".join(cells) + "</tr>")
    return f"<div class=scroll><table><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>"


def render(title: str, metrics: dict, trades: pd.DataFrame, equity: pd.Series | None, provenance: dict,
           decisions: pd.DataFrame | None = None, research_table: pd.DataFrame | None = None,
           extra_sections: list[tuple[str, str]] = ()) -> str:
    tiles = [("Net P&L ($)", metrics.get("net_pnl")), ("Trades", metrics.get("trades")),
             ("Win rate", metrics.get("win_rate", 0) * 100 if metrics.get("trades") else None),
             ("Profit factor", metrics.get("profit_factor")), ("Expectancy (R)", metrics.get("expectancy_r")),
             ("Max DD ($)", metrics.get("max_drawdown_usd")), ("Sharpe (daily)", metrics.get("sharpe"))]
    tiles_html = "".join(f"<div class=tile><div class=v>{_fmt(v)}</div><div class=k>{k}</div></div>" for k, v in tiles)
    parts = [f"<!DOCTYPE html><html lang=en><head><meta charset=utf-8><title>{html.escape(title)}</title>"
             f"<meta name=viewport content='width=device-width,initial-scale=1'><style>{CSS}</style></head>"
             f"<body class=viz-root><h1>{html.escape(title)}</h1>"
             "<div class=banner><b>SIMULATION ONLY.</b> Historical/paper results are not evidence of future profit. "
             "No live orders are possible from this system.</div>"
             f"<div class=sub>Dataset <code>{html.escape(str(provenance.get('dataset', '')))}</code> sha256 "
             f"<code>{html.escape(str(provenance.get('sha256', ''))[:16])}…</code> · kind {html.escape(str(provenance.get('kind', '')))}"
             f" · window {html.escape(str(provenance.get('window', '')))}</div><div class=tiles>{tiles_html}</div>"]
    if equity is not None and len(equity):
        parts.append(line_svg(equity, "Equity (mark-to-market, $)"))
        dd = equity - equity.cummax()
        parts.append(line_svg(dd, "Drawdown from peak ($)"))
    if research_table is not None and len(research_table):
        parts.append("<h2>Hypotheses (each one counted in multiple-testing correction)</h2>")
        parts.append(table(research_table, left=("strategy", "blocked"), color_cols=("net_pnl", "stress_net", "exp_r")))
    if len(trades):
        if {"entry_time", "net_pnl", "r_multiple"}.issubset(trades.columns):
            parts.append("<h2>Performance by entry session (ET)</h2>")
            parts.append(table(session_breakdown(trades).reset_index(), left=("session",),
                               color_cols=("net_pnl", "expectancy_r")))
        cols = [c for c in ("entry_time", "strategy", "strategy_version", "direction", "contracts", "entry_price", "stop_price",
                            "target_price", "exit_time", "exit_price", "exit_reason", "net_pnl", "r_multiple",
                            "authorization_id") if c in trades.columns]
        parts.append("<h2>Trades (traceable to strategy version and risk authorization)</h2>")
        parts.append(table(trades[cols], left=("strategy", "strategy_version", "exit_reason", "authorization_id"),
                           color_cols=("net_pnl", "r_multiple")))
    if decisions is not None and len(decisions):
        rej = decisions[~decisions["approved"]]
        parts.append(f"<h2>Decisions: {int(decisions['approved'].sum())} approved, {len(rej)} not executed</h2>")
        if len(rej):
            parts.append(table(rej["reasons"].value_counts().rename_axis("reason").reset_index(name="count"), left=("reason",)))
    for name, body in extra_sections:
        parts.append(f"<h2>{html.escape(name)}</h2>{body}")
    parts.append("<details><summary>Configuration</summary><pre>" + html.escape(json.dumps(provenance.get("config", {}), indent=1, default=str)) + "</pre></details>")
    parts.append(f"<div id=tip class=tip></div><script>{JS}</script></body></html>")
    return "".join(parts)
