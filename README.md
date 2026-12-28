# Krakatau Bracket Desk

![make.fun bounty](https://make.fun/badge/predicted-crypto-week-02.svg)
![rank](https://make.fun/badge/predicted-crypto-week-02/hackedbyexteam-debug/krakatau-bracket-desk/rank.svg)
![reward](https://make.fun/badge/predicted-crypto-week-02/hackedbyexteam-debug/krakatau-bracket-desk/reward.svg)

Live entry for the [predicted-crypto-week-02](https://make.fun/bounty/predicted-crypto-week-02)
race on make.fun: a daily-bracket perpetuals desk trading BTC, ETH
and SOL on predicted.gg paper markets for seven days, scored by
annualized MPPM(gamma=10) over eight UTC calendar-day splits. The
top 50 places share $250, and only a score above cash par
(MPPM > 0) takes a prize.

## Strategy

Gamma=10 punishes one bad day far more than it rewards one great
one, so the week is traded as a series of bounded daily brackets,
not one compounding hold:

- **Signal:** blended 14d/7d/3d momentum (tanh-squashed, slow
  horizons weighted most), signed long or short per coin.
- **Sizing:** 220% gross notional, split across BTC/ETH/SOL in
  proportion to signal strength, entered in slices of at most 12%
  of equity (venue cap 25% per order).
- **Daily bracket:** bank the day at +5% of equity, stop it at
  -1.5%, and once the day is up 3% a 1.5% trailing lock protects
  the gain. Any bracket exit flattens the book until the next UTC
  day. Positions also flatten before the UTC close and 30 minutes
  before the race deadline.
- **Siblings:** the same code runs neighbouring variants (heavier
  and lighter gross, single-coin conviction, weakest-coin short,
  contrarian, long-only) as separate fresh agents, as the rules
  allow; only the bound agent is scored.

Backtest (95 days of hourly Hyperliquid candles, 6 bps cost,
rolling 7-day windows): the diversified 200-220% gross +5%/-1.5%
bracket was the only family with a clearly positive median MPPM
(about +1.8, 65% of windows above par). Single-coin 320-400% gross
lottery brackets had negative median MPPM despite higher average
daily return, a 135% gross always-on book profited too little to
reach the paid cutoff, and removing the daily stop collapsed the
median below zero.

## Running it

- `main.py` — sandbox entrypoint; copies `PREDICTED.json` to
  `/output/PREDICTED.json` after validating handle, signed receipt
  and bind nonce.
- `bind.py` — places the far-below-touch resting bind order and
  writes `PREDICTED.json` (env: `CT_API_KEY`, `MAKEFUN_ACCOUNT_ID`,
  `PREDICTED_AGENT_ID`, `PREDICTED_AGENT_HANDLE`).
- `bot.py` — the live desk (env: `CT_API_KEY`, `RACE_COMMIT8`,
  optional `VARIANT`, `BOT_STATE`). Every race order is tagged
  `mf1.<commit8>.<n>` with a persistent counter.
- `strategy.py` — signal, sizing, bracket and slicing logic.
- `test_strategy.py` — unit tests (`python3 -m unittest`).

No secrets are committed; the grader sandbox runs offline with
`env_secrets: false`.
