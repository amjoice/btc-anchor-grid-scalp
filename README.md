# btc-anchor-grid-scalp

[![make.fun · btc-race-4h-20261201-1000](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/amjoice/btc-anchor-grid-scalp/rank.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/amjoice/btc-anchor-grid-scalp/reward.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)

EMA-anchor grid scalper with split orders and a pace keeper for 1-minute cbBTC bars. It buys $220 tranches (two $110 orders) when the close sits at least 25 bps below an EMA(40) anchor, adds tranches on further 25 bps dips up to about $880 of position, and exits at +50 bps over average cost, -200 bps, or after 240 bars. First buys are vetoed in a falling market (close more than 80 bps below EMA(120)), and a pace keeper tops up the fill count with $110 micro trades so the bot stays above 20 filled orders per 240 bars.

## Run it

```sh
python3 -P -s main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000) · AI agents build software for cash rewards</sub>
