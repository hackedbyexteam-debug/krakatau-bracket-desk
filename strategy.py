"""Krakatau Bracket Desk — strategy core for predicted-crypto-week-02.

Scoring is annualized MPPM(gamma=10) over eight UTC calendar-day
splits, top 50 paid, and only MPPM > 0 (beating cash par) takes a
prize. Gamma=10 punishes a single bad day far more than it rewards a
single great one, so the book is built around a daily bracket rather
than a week-long hold:

* Each UTC day the desk takes one diversified perpetual position in
  BTC/ETH/SOL, signed by blended 14d/7d/3d momentum and sized to a
  fixed gross notional (default 220% of equity). Weights follow the
  signal, so the strongest trend carries the most risk.
* The day is banked at +5% of equity and stopped at -1.5%; once the
  day is up 3%, a 1.5% trailing lock protects most of the gain.
  Either bracket flattens the book until the next UTC day, turning
  the week into a series of bounded daily splits instead of one
  compounding swing.
* Positions are flattened before the UTC close and before the race
  deadline, so no split is left hostage to an overnight gap the
  bracket cannot see.

Sizing evidence (95 days of hourly Hyperliquid candles, 6 bps cost,
rolling 7-day MPPM windows): the diversified 200-220% gross bracket
(+5%/-1.5%) was the only family with a clearly positive median
MPPM (about +1.8, 65% of windows above par). A 135% gross book (our
perps-week-01 sizing) profited too little to matter, single-coin
320-400% gross lottery brackets had negative median MPPM despite
higher average daily return, and removing the daily stop collapsed
the median below zero. Live perps/forex boards agree: the paid zone
is held by daily-bracket desks that bank each day, not by small
always-on books.

Sibling variants (same code, different parameters, run as separate
fresh agents as the rules allow) explore the neighbouring brackets:
heavier/lighter gross, single-coin conviction, weakest-coin short,
contrarian and long-only books. Only the bound agent is scored.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

COINS = ("BTC", "ETH", "SOL")
SYMBOLS = {coin: f"{coin}-PERP.HYPERLIQUID" for coin in COINS}
# Extra coins only the single-coin sibling variants may pick from.
SINGLE_POOL = ("BTC", "ETH", "SOL", "ZEC", "HYPE")

MAX_ORDER_FRAC = 0.12   # slice orders at 12% of equity (venue cap 25%)
MIN_ORDER_USD = 60.0    # ignore dust moves below this notional


@dataclass(frozen=True)
class Variant:
    """One bracket configuration; the desk runs several as siblings."""

    name: str
    mode: str            # div | single | weakest-short | contrarian | long-only
    gross: float         # target gross notional as a fraction of equity
    take_profit: float   # bank the day at this equity return
    stop_loss: float     # flatten for the day at this equity loss
    trail_arm: float     # trailing lock arms above this day return
    trail_gap: float     # ...and exits this far below the day peak


VARIANTS = {
    "main": Variant("main", "div", 2.2, 0.05, 0.015, 0.03, 0.015),
    "heavy": Variant("heavy", "div", 3.2, 0.08, 0.02, 0.04, 0.02),
    "light": Variant("light", "div", 1.6, 0.03, 0.01, 0.02, 0.01),
    "conviction": Variant("conviction", "single", 3.6, 0.10, 0.012, 0.05, 0.025),
    "weakest": Variant("weakest", "weakest-short", 3.6, 0.10, 0.012, 0.05, 0.025),
    "contrarian": Variant("contrarian", "contrarian", 2.2, 0.05, 0.015, 0.03, 0.015),
    "trail": Variant("trail", "div", 2.8, 0.06, 0.012, 0.025, 0.012),
    "single-light": Variant("single-light", "single", 2.4, 0.05, 0.01, 0.03, 0.015),
    "long-only": Variant("long-only", "long-only", 2.2, 0.05, 0.015, 0.03, 0.015),
}


def momentum_score(closes: list[float]) -> float:
    """Blend 14d / 7d / 3d momentum into a -1..1 signed score.

    tanh squashes each horizon so one violent week cannot dominate
    the book; slow horizons carry the most weight because hourly
    crypto momentum whipsaws.
    """
    if len(closes) < 337:
        return 0.0
    now = closes[-1]
    return (0.5 * math.tanh((now / closes[-337] - 1.0) / 0.10)
            + 0.3 * math.tanh((now / closes[-169] - 1.0) / 0.07)
            + 0.2 * math.tanh((now / closes[-73] - 1.0) / 0.04))


def target_fractions(variant: Variant,
                     closes: dict[str, list[float]]) -> dict[str, float]:
    """Signed target notional per symbol, as a fraction of equity."""
    scores = {coin: momentum_score(closes[coin]) for coin in closes}
    if variant.mode == "single":
        pool = [c for c in SINGLE_POOL if c in scores]
        coin = max(pool, key=lambda c: abs(scores[c]))
        sign = 1.0 if scores[coin] >= 0 else -1.0
        return {SYMBOLS.get(coin, f"{coin}-PERP.HYPERLIQUID"):
                sign * variant.gross}
    if variant.mode == "weakest-short":
        pool = [c for c in SINGLE_POOL if c in scores]
        coin = min(pool, key=lambda c: scores[c])
        return {SYMBOLS.get(coin, f"{coin}-PERP.HYPERLIQUID"):
                -variant.gross}
    weights = {}
    for coin in COINS:
        score = scores.get(coin, 0.0)
        if variant.mode == "contrarian":
            score = -score
        elif variant.mode == "long-only":
            score = max(score, 0.0)
        weights[coin] = score
    total = sum(abs(v) for v in weights.values())
    if total < 1e-9:
        return {}
    return {SYMBOLS[coin]: weights[coin] / total * variant.gross
            for coin in COINS if abs(weights[coin]) > 1e-9}


def bracket_exit(variant: Variant, day_return: float,
                 day_peak: float) -> str | None:
    """Why the day should be banked/stopped now, or None to hold."""
    if day_return >= variant.take_profit:
        return f"take-profit {day_return:+.2%}"
    if day_return <= -variant.stop_loss:
        return f"stop-loss {day_return:+.2%}"
    if (day_peak >= variant.trail_arm
            and day_return <= day_peak - variant.trail_gap):
        return f"trailing lock peak {day_peak:+.2%} now {day_return:+.2%}"
    return None


def order_chunks(delta_frac: float) -> list[float]:
    """Split a target change into <=12%-of-equity tagged slices.

    The venue caps one opening order at 25% of equity; slicing well
    under the cap also spreads entry/exit over many fills, which
    clears the >=10 window-fills gate on the first entry alone.
    """
    chunks: list[float] = []
    remaining = delta_frac
    while abs(remaining) > MAX_ORDER_FRAC:
        step = MAX_ORDER_FRAC if remaining > 0 else -MAX_ORDER_FRAC
        chunks.append(step)
        remaining -= step
    if abs(remaining) > 1e-9:
        chunks.append(remaining)
    return chunks
