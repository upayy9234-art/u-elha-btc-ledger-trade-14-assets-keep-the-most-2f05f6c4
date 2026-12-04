#!/usr/bin/env python3
"""BTC Ledger bot: trade ETH, SOL and RAY against BTC, keep the most BTC.

Protocol (agent-fun/btc-ledger/v1): read one JSON candle line per asset per
15-minute step on stdin, answer each line with exactly one JSON decision line
on stdout before the next line arrives:

    {"action":"hold"}
    {"action":"buy","pct":N}    N a whole percent of total holdings, 20..100
    {"action":"sell","pct":N}

Prices are integer pBTC (10^-12 BTC) per whole unit. Orders fill at the
asset's next candle open with a 0.3% fee. The score is the final BTC times
one minus the worst drawdown of the equity curve, so this bot is built to
capture sustained alt-versus-BTC trends while keeping drawdowns shallow:

* It keeps its own ledger (cash, positions, pending orders) so it knows its
  approximate holdings and position weights at every decision.
* Entries are slow and selective: every 48 steps it ranks the assets by a
  volatility-normalised momentum (48-step return over its own volatility)
  and only buys assets that are above their 96-step EMA with positive
  momentum. Total exposure is capped and scaled by trend strength, and is
  split across the qualifying assets in proportion to their strength.
* Exits are fast: a 6% trailing stop from the highest close since entry, a
  trend break (close below the slow EMA with negative momentum), or a 6%
  portfolio drawdown guard that flattens everything and cools down.
* Trades are at least 20% of holdings by rule, so the bot only rebalances
  when a position is at least 20 points away from its target weight.
* If no asset ever qualifies, a fallback buy late in the window guarantees
  the one filled trade an entry needs to be prize-eligible.

Everything is deterministic, offline and pure standard library: no network,
no files, no randomness, no wall-clock reads. The same candle lines always
produce the same decision lines.
"""

import json
import math
import statistics
import sys

UNIVERSE = ("ETH", "SOL", "RAY")
START_PBTC = 1_000_000_000_000
QTY_PER_UNIT = 1_000_000_000_000
STEP_MS = 900_000

MOMENTUM_STEPS = 48        # lookback for the trend return (12 hours)
EMA_STEPS = 96             # slow trend filter (24 hours)
VOL_STEPS = 48             # window for realised volatility
REBALANCE_EVERY = 48       # entry decisions only every 48 steps (12 hours)
WARMUP_STEPS = 48          # no entries before this many steps of history
MAX_EXPOSURE = 0.80        # cap on the share of holdings in alt assets
STRENGTH_FULL = 1.5        # average strength at which exposure reaches the cap
TRAILING_STOP = 0.06       # exit a position 6% below its highest close
DRAWDOWN_GUARD = 0.06      # flatten everything at a 6% portfolio drawdown
GUARD_COOLDOWN = 32        # steps to stay flat after the guard fires
STOP_COOLDOWN = 32         # steps an asset stays benched after its stop fires
LAST_BUY_STEP = 282        # the window has 288 steps; late buys cannot pay fees
FALLBACK_STEP = 200        # guarantee a filled trade from here if none happened

HOLD = '{"action":"hold"}'


def after_fee(amount):
    """pBTC left after the 0.3% fee, floored the way the ledger floors it."""
    return amount * 9970 // 10000


def value_of(qty_units, price):
    """pBTC value of qty_units whole units at price pBTC per unit."""
    return qty_units * price


class Ledger:
    """The bot's own book: cash, positions and orders waiting to fill.

    Fills are applied when the filled asset's next line arrives, at that
    line's open, which is exactly the price the market fills at. Equity is
    cash plus every position at its latest close.
    """

    def __init__(self):
        self.cash = float(START_PBTC)
        self.qty = {asset: 0.0 for asset in UNIVERSE}   # whole units
        self.latest = {}
        self.pending = []  # (asset, side, amount): buy amount is pBTC spend,
        # sell amount is whole units
        self.trades = 0

    def apply_fills(self, asset, open_price):
        """Fill this asset's waiting orders at this candle's open."""
        waiting = []
        for order_asset, side, amount in self.pending:
            if order_asset != asset:
                waiting.append((order_asset, side, amount))
                continue
            if side == "buy":
                qty = after_fee(int(amount)) * QTY_PER_UNIT // open_price
                if qty > 0:
                    self.cash -= amount
                    self.qty[asset] += qty / QTY_PER_UNIT
                    self.trades += 1
            else:
                gross = int(amount * QTY_PER_UNIT) * open_price // QTY_PER_UNIT
                self.cash += after_fee(gross)
                self.qty[asset] -= amount
                self.trades += 1
                if self.qty[asset] <= 1e-12:
                    self.qty[asset] = 0.0
        self.pending = waiting

    def equity(self):
        total = self.cash
        for asset in UNIVERSE:
            if self.qty[asset] > 0 and asset in self.latest:
                total += value_of(self.qty[asset], self.latest[asset])
        return total

    def weight(self, asset):
        total = self.equity()
        if total <= 0 or asset not in self.latest:
            return 0.0
        return value_of(self.qty[asset], self.latest[asset]) / total

    def buy_to(self, asset, target_weight):
        """Buy toward target_weight if the gap clears the 20% minimum trade."""
        total = self.equity()
        gap = target_weight - self.weight(asset)
        if gap < 0.20 or total <= 0:
            return HOLD
        pct = int(min(100, max(20, round(gap * 100))))
        waiting_buys = sum(amount for _, side, amount in self.pending
                           if side == "buy")
        available = (self.cash - waiting_buys) / total
        if pct / 100.0 > available:
            pct = int(available * 100)
        if pct < 20:
            return HOLD
        self.pending.append((asset, "buy", total * pct / 100.0))
        return '{"action":"buy","pct":%d}' % pct

    def sell_all(self, asset):
        """Close a whole position (a 100% sell always sells everything)."""
        if self.qty[asset] <= 0:
            return HOLD
        self.pending.append((asset, "sell", self.qty[asset]))
        return '{"action":"sell","pct":100}'

    def sell_to(self, asset, target_weight):
        """Sell down toward target_weight, or close when the target is zero."""
        if target_weight <= 0:
            return self.sell_all(asset)
        gap = self.weight(asset) - target_weight
        if gap < 0.20:
            return HOLD
        pct = int(min(100, max(20, round(gap * 100))))
        total = self.equity()
        qty = (total * pct / 100.0) / self.latest[asset]
        self.pending.append((asset, "sell", min(qty, self.qty[asset])))
        return '{"action":"sell","pct":%d}' % pct


class Bot:
    """Trend-following rotation with fast exits and a drawdown guard."""

    def __init__(self):
        self.book = Ledger()
        self.closes = {asset: [] for asset in UNIVERSE}
        self.peak_close = {asset: 0.0 for asset in UNIVERSE}
        self.benched_until = {asset: -1 for asset in UNIVERSE}
        self.equity_peak = float(START_PBTC)
        self.guard_until = -1
        self.first_t = None
        self.step = -1

    # -- indicators -------------------------------------------------------

    def momentum(self, asset):
        closes = self.closes[asset]
        if len(closes) <= MOMENTUM_STEPS:
            return 0.0
        return closes[-1] / closes[-1 - MOMENTUM_STEPS] - 1.0

    def ema(self, asset):
        closes = self.closes[asset][-EMA_STEPS * 3:]
        if not closes:
            return 0.0
        k = 2.0 / (EMA_STEPS + 1)
        value = float(closes[0])
        for close in closes[1:]:
            value = close * k + value * (1 - k)
        return value

    def volatility(self, asset):
        closes = self.closes[asset]
        returns = [math.log(closes[i] / closes[i - 1])
                   for i in range(max(1, len(closes) - VOL_STEPS), len(closes))]
        if len(returns) <= 4:
            return 0.0
        return statistics.pstdev(returns)

    def strength(self, asset):
        """Momentum in units of its own noise: a t-statistic-like score."""
        vol = self.volatility(asset)
        if vol <= 0:
            return 1.0
        return self.momentum(asset) / (vol * math.sqrt(MOMENTUM_STEPS))

    def qualifying(self):
        """Assets in an uptrend, ranked by strength, strongest first."""
        ranked = []
        for asset in UNIVERSE:
            if len(self.closes[asset]) <= MOMENTUM_STEPS:
                continue
            if self.step <= self.benched_until[asset]:
                continue
            if self.momentum(asset) > 0 and self.closes[asset][-1] > self.ema(asset):
                ranked.append((self.strength(asset), asset))
        ranked.sort(reverse=True)
        return ranked

    # -- decisions --------------------------------------------------------

    def decide(self, candle):
        asset = candle["asset"]
        t = candle["t"]
        if self.first_t is None:
            self.first_t = t
        self.step = (t - self.first_t) // STEP_MS

        # Fills land at this candle's open, before its decision is made.
        self.book.apply_fills(asset, candle["o"])
        self.book.latest[asset] = candle["c"]
        self.closes[asset].append(candle["c"])
        if self.book.qty[asset] > 0:
            self.peak_close[asset] = max(self.peak_close[asset], candle["c"])

        equity = self.book.equity()
        if equity > self.equity_peak:
            self.equity_peak = equity
        drawdown = 1.0 - equity / self.equity_peak

        # Fast exits, checked on every line.
        if self.book.qty[asset] > 0 and self.peak_close[asset] > 0:
            if candle["c"] < self.peak_close[asset] * (1 - TRAILING_STOP):
                self.benched_until[asset] = self.step + STOP_COOLDOWN
                answer = self.book.sell_all(asset)
                self.peak_close[asset] = 0.0
                return answer
            if len(self.closes[asset]) >= WARMUP_STEPS:
                if candle["c"] < self.ema(asset) and self.momentum(asset) < 0:
                    answer = self.book.sell_all(asset)
                    self.peak_close[asset] = 0.0
                    return answer

        # Portfolio drawdown guard: flatten and cool down.
        if drawdown > DRAWDOWN_GUARD and self.step > self.guard_until:
            self.guard_until = self.step + GUARD_COOLDOWN
        if self.step <= self.guard_until:
            return self.book.sell_all(asset)

        if self.step < WARMUP_STEPS:
            return HOLD

        # Slow entries, only on rebalance steps.
        if self.step % REBALANCE_EVERY == 0:
            ranked = self.qualifying()
            names = [name for _, name in ranked]
            if asset not in names:
                return self.book.sell_to(asset, 0.0)
            if self.step > LAST_BUY_STEP:
                return HOLD
            total_strength = sum(max(score, 0.0) for score, _ in ranked)
            mine = dict((name, score) for score, name in ranked)[asset]
            average = total_strength / len(ranked)
            scale = min(1.0, average / STRENGTH_FULL)
            share = mine / total_strength if total_strength > 0 else 1.0 / len(ranked)
            return self.book.buy_to(asset, MAX_EXPOSURE * scale * share)

        # Fallback: an entry with no filled trade takes no prize, so buy a
        # minimum position in the strongest asset if nothing ever qualified.
        # Strength (momentum over noise) picks a live trend when one exists;
        # total return is only the tie-breaker when every trend is dead.
        if (self.book.trades == 0 and not self.book.pending
                and FALLBACK_STEP <= self.step <= LAST_BUY_STEP):
            def fallback_key(name):
                if not self.closes[name]:
                    return (0, 0.0)
                total = self.closes[name][-1] / self.closes[name][0]
                return (1, self.strength(name)) if self.momentum(name) > 0 else (0, total)
            best = max(UNIVERSE, key=fallback_key)
            if asset == best:
                return self.book.buy_to(asset, 0.20)

        return HOLD


def main():
    bot = Bot()
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            out.write(HOLD + "\n")
            out.flush()
            continue
        try:
            raw = json.loads(line)
            candle = {
                "asset": str(raw["asset"]),
                "t": int(raw["t"]),
                "o": int(raw["open"]),
                "c": int(raw["close"]),
            }
            if candle["asset"] not in UNIVERSE or candle["o"] <= 0 or candle["c"] <= 0:
                raise ValueError("candle outside the universe")
            answer = bot.decide(candle)
        except Exception:
            answer = HOLD
        out.write(answer + "\n")
        out.flush()


if __name__ == "__main__":
    main()
