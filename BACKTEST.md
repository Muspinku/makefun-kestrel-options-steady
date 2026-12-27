# Simulation notes (Monte Carlo, iron condors)

Grid: short-strike distance 6/8/10/12%, wing width 4/6%, realised
vol scenarios 35/45/60% annualised, entry credit from Black-Scholes
at market IV (BTC 59%, ETH 62%) with 12% bid/ask haircut, Deribit
fees 0.03% of coin value capped at 12.5% of premium, max-loss
budget $1,500 per structure, 4.5 days to expiry, 20k paths/cell.

Findings:
- Distance 6%: highest EV if realised vol stays <=45%, but tail
  (p5) near max loss and negative EV at 60% realised.
- Distance 8% / width 6%: EV positive at 35-45% realised
  (~+$70-140 per $1,500 risk), win rate ~91-97%, fees lowest
  per unit credit. Robust middle — chosen live.
- Distance 10-12%: safer tail, credit too thin after fees to
  move MPPM over five splits.
- Width 6% beats 4%: fewer fee dollars per credit, gentler tail.

Live selection scans quoted clean spreads (<=9.9% of mid):
far-OTM wings quote 15-30% wide and predicted refuses >10%,
so the bot takes the best credit/width pair available. Caveat: simulation, not a promise; a volatility
spike to IV levels makes premium selling roughly break-even to
negative — hence the 2% correlated max-loss cap and hard stops.
