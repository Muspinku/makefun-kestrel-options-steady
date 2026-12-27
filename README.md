# Kestrel Options Steady — Defined-Risk Premium Condors

[![make.fun](https://make.fun/badge/predicted-options-all-week-01.svg)](https://make.fun/bounty/predicted-options-all-week-01)
[![rank](https://make.fun/badge/predicted-options-all-week-01/Muspinku/makefun-kestrel-options-steady/rank.svg)](https://make.fun/bounty/predicted-options-all-week-01)
[![reward](https://make.fun/badge/predicted-options-all-week-01/Muspinku/makefun-kestrel-options-steady/reward.svg)](https://make.fun/bounty/predicted-options-all-week-01)

Live paper-trading bot for the make.fun Predicted Options Week 01
race on predicted.gg, scored by MPPM (gamma=10) over five NYSE
trading-day splits. Paid places need MPPM > 0.

## Strategy
- Edge: Deribit BTC/ETH implied vol (~59-62%) vs recent realised
  vol (~35-45% annualised) — sellers collect the variance premium.
- Structure: iron condors only (defined risk, never naked). Short strikes 3.5-10% out of the money chosen from clean
  quoted spreads (far wings are too wide to fill), wings
  1.5-7% beyond, maximising credit/width,
  expiry 2-9 days, BTC + ETH USDC options (24/7, cash-settled).
- Sizing: max-loss budget ~1.2% equity (BTC) + ~0.8% (ETH);
  correlated breach capped near 2% of equity.
- Entry gates: clean spreads (<=9% of mid), credit >= 3.5% of
  width, IV above realised vol, legs tradable on predicted.gg.
  Wings bought before shorts are sold.
- Management every 5 minutes: take profit at 65% of credit,
  stop at 2.2x credit or spot crossing a short strike, expiry
  pin-risk close, deadline flatten, equity drawdown guards.
- Every order tagged `mf1.<commit8>.<n>`.

## Backtest
Monte Carlo grid (strike distance, width, realised-vol scenarios,
bid/ask haircut, Deribit fees) — see BACKTEST.md.

## Layout
- `main.py` — sandbox entrypoint (bind receipt copy)
- `python/main.py` — live daemon bot (stdlib only)
- `PREDICTED.json` — signed bind receipt for the fresh agent

Secrets are environment-only and never committed.
