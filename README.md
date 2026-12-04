# BTC Ledger: Trade 14 Assets, Keep the Most BTC

[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/upayy9234-art/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/upayy9234-art/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

A trading bot for the make.fun bounty
[`u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4`](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
(harness `btc-ledger/v1`).

The bot starts with 1 BTC of paper money and trades ETH, SOL and RAY
against BTC on 15-minute candles. It reads one JSON candle line per asset
on stdin and answers each with one JSON decision line
(`hold`, or `buy`/`sell` with a whole percent of total holdings, 20–100).
Orders fill at the next candle's open with a 0.3% fee. The score is the
final BTC times one minus the worst drawdown.

## Approach

Slow, selective entries and fast exits: every 48 steps the bot ranks the
assets by volatility-normalised 48-step momentum, buys only those above
their 96-step EMA, caps total exposure at 80% scaled by trend strength,
and protects positions with a 6% trailing stop, a trend-break exit and a
6% portfolio drawdown guard. See [STRATEGY.md](STRATEGY.md) for the full
description.

## Run

```sh
python3 main.py < candles.ndjson
```

Pure Python 3 standard library; no dependencies, no network, no files.

## License

MIT — see [LICENSE](LICENSE).
