# Strategy

The score is the final BTC multiplied by one minus the worst drawdown, so
this bot treats drawdown as a cost paid twice: once in the BTC it finishes
with, and once again in the multiplier. It therefore trades for sustained
trends, sizes positions by trend strength, and exits quickly when a trend
breaks.

## Bookkeeping

The bot keeps its own ledger — cash, positions, and orders waiting to fill.
An order fills at its asset's next candle open, so the bot applies fills
when that asset's next line arrives, at that line's open: the exact price
the market uses. Equity is cash plus every position at its latest close,
and position weights come from that equity. Because every trade must be at
least 20% of total holdings, the bot only rebalances when a position is at
least 20 points away from its target weight.

## Entries (slow)

Entry decisions happen every 48 steps (12 hours), after a 48-step warmup.
An asset qualifies when its 48-step momentum is positive and its close is
above its 96-step EMA. Qualifying assets are ranked by a
volatility-normalised momentum: the 48-step return divided by the realised
volatility of the last 48 log returns, scaled by the square root of the
lookback — a t-statistic-like measure of how real the trend is.

Total exposure is capped at 80% of holdings and scaled by the average
strength of the qualifying assets (full size only when the average strength
reaches 1.5), then split across them in proportion to their strength. Weak
or noisy trends therefore get small positions or none at all; the bot would
rather hold BTC than pay fees and drawdown for a trend it cannot confirm.
No new buys are placed after step 282 of the 288-step window, because a
late buy pays two fees for almost no remaining trend.

## Exits (fast)

Exits are checked on every candle line, not just at rebalance steps:

- **Trailing stop.** A position is closed when its asset closes 6% below
  the highest close since the position was opened. The asset is then
  benched for 32 steps so a falling knife is not caught twice.
- **Trend break.** A position is closed when its asset closes below its
  96-step EMA with negative 48-step momentum.
- **Drawdown guard.** If portfolio equity falls 6% below its peak, every
  position is closed and the bot stays flat for 32 steps. Since the score
  multiplies by one minus the worst drawdown, capping the drawdown early
  protects both factors of the score at once.

Assets that stop qualifying are sold down to zero at the next rebalance
step.

## Fallback

An entry with no filled trade of its own takes no prize. If nothing has
qualified by step 200, the bot buys a minimum 20% position in the asset
with the best total return so far, and the ordinary exit rules then manage
that position like any other.

## Properties

Deterministic (no randomness, no clock reads), offline (no network, no
files), and pure Python standard library. The same candle lines always
produce the same decision lines, and each decision is computed in well
under a millisecond.
