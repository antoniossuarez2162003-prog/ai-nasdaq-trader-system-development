# Kraken Perpetuals: Risk Engine

Code: `dept/risk.py`, `dept/estop.py` and the simulator limits in `sim.py`. The engine is deterministic. AI cannot
override it.

## Policy (`KrakenRiskPolicy`, frozen; SHA-256 3619252a…1a9c3c in every status)

| Limit | Value |
|---|---|
| Max leverage | **1.0x** (`LEVERAGE_CEILING`; `__post_init__` refuses higher) |
| Daily loss limit | 2 % of equity (kill switch latches flat) |
| Max drawdown limit | 10 % |
| Max backtest drawdown accepted in review | 35 % |
| Allowed symbols | PF_XBTUSD, PF_ETHUSD |
| Liquidations allowed | no |

## Review functions

* `review_proposal`:
  * rejects unknown fields and any field named override, limit, leverage_cap, bypass, force or approve;
  * rejects anything while the emergency stop is engaged;
  * reductions in exposure are always allowed.
* `review_backtest`: rejects on leverage above the policy, drawdown above the limit, any liquidation, or missing
  funding hours. That is why S2's XBT tests were "not approved" (one funding hour missing).

## Paper simulator (Phase D)

* Partial fills: at most 10 % of bar volume (`max_participation=0.1`).
* Maker and taker fees from the public schedule; hourly funding; half-spread plus slippage in ticks.
* Margin and leverage tracked at each fill (`max_leverage_used`); liquidation check.
* Daily loss and max-drawdown kill switches; exposure capped by policy.
* Emergency stop polled every bar (`stop_check`), which flattens the position.

## Emergency stop

* It is engaged if `state/EMERGENCY_STOP.json` exists, **or** the JARVIS `emergency_stop.engaged` is 1 (read with
  `mode=ro`).
* An unreadable JARVIS database counts as engaged (fail closed).
* There is no reset function. The owner deletes the file.

## Observed (PC, 2026-12-31)

Both benchmark books (0.5x long XBT and ETH) hit the 2 % daily loss limit, latched flat, and stayed flat. Maximum
leverage used was 0.50. There were no liquidations.
