"""Live bot for predicted-crypto-week-02 — runs on the entrant's machine.

One process per agent/variant. Every race order is tagged
mf1.<commit8>.<n> with a persistent counter, so a restart never
reuses a client_order_id. State (counter, UTC day, day-start equity,
day peak, bracket-halt day, entered day) lives in BOT_STATE and
survives restarts; never delete it mid-race.

Daily rhythm (UTC): enter the variant's target book once per day,
poll equity every two minutes for the bracket (take-profit /
stop-loss / trailing lock from strategy.py), flatten and halt for
the day when it triggers, flatten before the UTC close, and flatten
for good 30 minutes before the race deadline. Prices and hourly
candles come from Hyperliquid's public info API; predicted.gg
serves no market quotes. Venue calls go through curl with retries
because predicted.gg drops a share of Python urllib calls.

Environment:
  CT_API_KEY    predicted.gg agent key (required, never committed)
  RACE_COMMIT8  first 8 hex of the submitted commit (required)
  VARIANT       strategy variant name (default "main")
  BOT_STATE     state file path (optional)
  ONCE=1        run one cycle and exit (optional)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import time

from strategy import (MIN_ORDER_USD, SINGLE_POOL, VARIANTS, bracket_exit,
                      order_chunks, target_fractions)

API = "https://api.predicted.gg"
HL = "https://api.hyperliquid.xyz/info"
UA = "krakatau-bracket-desk/1.0"
RACE_END = datetime(2027, 1, 4, 21, 54, tzinfo=timezone.utc)
FLATTEN_AT = RACE_END - timedelta(minutes=30)
POLL_SEC = 120


def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)


def curl_json(url: str, method: str = "GET", payload=None,
              key: str = "") -> dict:
    cmd = ["curl", "-s", "--retry", "3", "-X", method, url,
           "-H", f"User-Agent: {UA}", "-H", "Content-Type: application/json"]
    if key:
        cmd += ["-H", f"Authorization: Bearer {key}"]
    if payload is not None:
        cmd += ["-d", json.dumps(payload)]
    out = subprocess.run(cmd, capture_output=True, text=True,
                         timeout=60).stdout
    if not out.strip():
        raise RuntimeError(f"empty response {method} {url}")
    return json.loads(out)


class Bot:
    def __init__(self) -> None:
        self.key = os.environ["CT_API_KEY"]
        self.commit8 = os.environ["RACE_COMMIT8"].lower()
        self.variant = VARIANTS[os.environ.get("VARIANT", "main")]
        self.state_path = Path(os.environ.get(
            "BOT_STATE", Path(__file__).with_name("bot-state.json")))
        self.state = {"seq": int(time.time()), "day": "",
                      "day_start_equity": 0.0, "day_peak": 0.0,
                      "halted_day": "", "entered_day": "",
                      "flattened_final": False}
        if self.state_path.exists():
            self.state.update(json.loads(self.state_path.read_text()))

    def save(self) -> None:
        self.state_path.write_text(json.dumps(self.state))

    def account_equity(self) -> float:
        return float(curl_json(f"{API}/v1/account", key=self.key)["equity"])

    def positions(self) -> dict[str, float]:
        doc = curl_json(f"{API}/v1/positions", key=self.key)
        return {str(i["symbol"]): float(i.get("qty") or 0)
                for i in doc.get("items", [])}

    def candles(self, coin: str) -> list[float]:
        now_ms = int(time.time() * 1000)
        doc = curl_json(HL, "POST", {"type": "candleSnapshot", "req": {
            "coin": coin, "interval": "1h",
            "startTime": now_ms - 400 * 3600_000, "endTime": now_ms}})
        return [float(c["c"]) for c in doc]

    def place(self, symbol: str, delta_frac: float, equity: float,
              price: float, held_qty: float) -> float:
        """Send one tagged chunk; returns the new held qty estimate."""
        self.state["seq"] += 1
        tag = f"mf1.{self.commit8}.{self.state['seq']}"
        notional = abs(delta_frac) * equity
        order = {"client_order_id": tag, "symbol": symbol,
                 "asset_class": "crypto", "type": "market",
                 "time_in_force": "gtc"}
        if delta_frac > 0:
            order.update(side="buy", notional=f"{notional:.2f}")
            new_qty = held_qty + notional / price
        elif held_qty > 0 and notional >= held_qty * price * 0.999:
            order.update(side="sell", qty=repr(held_qty))  # exact close
            new_qty = 0.0
        elif held_qty < 0 and notional >= -held_qty * price * 0.999:
            order.update(side="buy", qty=repr(-held_qty))  # exact cover
            new_qty = 0.0
        else:
            order.update(side="sell", notional=f"{notional:.2f}")
            new_qty = held_qty - notional / price
        resp = curl_json(f"{API}/v1/orders", "POST", order, key=self.key)
        status = (resp.get("order") or {}).get("status", resp)
        log(f"{order['side']} ${notional:,.0f} {symbol} tag={tag} -> {status}")
        self.save()
        return new_qty

    def move_to(self, symbol: str, target_frac: float, equity: float,
                price: float, held_qty: float) -> None:
        delta = target_frac - held_qty * price / equity
        if abs(delta) * equity < MIN_ORDER_USD:
            return
        for chunk in order_chunks(delta):
            held_qty = self.place(symbol, chunk, equity, price, held_qty)

    def flatten(self, equity: float, prices: dict[str, float]) -> None:
        for symbol, qty in self.positions().items():
            coin = symbol.split("-")[0]
            price = prices.get(symbol) or prices.get(coin)
            if price and abs(qty * price) > MIN_ORDER_USD:
                self.move_to(symbol, 0.0, equity, price, qty)
        log("flattened")

    def cycle(self) -> None:
        now = datetime.now(timezone.utc)
        if now >= RACE_END:
            log("race over, exiting")
            raise SystemExit(0)
        equity = self.account_equity()
        today = now.date().isoformat()
        if self.state["day"] != today:
            self.state.update(day=today, day_start_equity=equity,
                              day_peak=0.0)
            self.save()
            log(f"new UTC day {today}, start equity ${equity:,.2f}")
        closes = {coin: self.candles(coin) for coin in SINGLE_POOL}
        prices = {coin: closes[coin][-1] for coin in SINGLE_POOL}
        prices.update({f"{c}-PERP.HYPERLIQUID": prices[c]
                       for c in SINGLE_POOL})
        day_ret = equity / self.state["day_start_equity"] - 1
        self.state["day_peak"] = max(self.state["day_peak"], day_ret)
        self.save()

        if now >= FLATTEN_AT:
            if not self.state["flattened_final"]:
                log("deadline flatten")
                self.flatten(equity, prices)
                self.state["flattened_final"] = True
                self.save()
            return
        # Flatten into the UTC close; re-enter fresh next day.
        if now.hour == 23 and now.minute >= 45:
            if self.state["entered_day"] == today:
                log("UTC close flatten")
                self.flatten(equity, prices)
                self.state["entered_day"] = ""
                self.state["halted_day"] = today
                self.save()
            return
        if self.state["halted_day"] == today:
            return
        held = self.positions()
        in_position = any(abs(qty * prices.get(sym, 0)) > MIN_ORDER_USD
                          for sym, qty in held.items())
        if in_position:
            reason = bracket_exit(self.variant, day_ret,
                                  self.state["day_peak"])
            if reason:
                log(f"bracket exit: {reason}, equity ${equity:,.2f}")
                self.flatten(equity, prices)
                self.state["halted_day"] = today
                self.save()
            else:
                log(f"hold {self.variant.name}: equity ${equity:,.2f} "
                    f"day {day_ret:+.2%} peak {self.state['day_peak']:+.2%}")
            return
        if self.state["entered_day"] == today:
            return  # already entered and exited without a bracket halt
        targets = target_fractions(self.variant, closes)
        if not targets:
            log("no signal, staying flat")
            return
        for symbol, frac in targets.items():
            log(f"{symbol} target {frac:+.1%} of equity "
                f"({self.variant.name} gross {self.variant.gross:.1%} "
                f"TP {self.variant.take_profit:.1%} "
                f"SL {self.variant.stop_loss:.1%})")
            self.move_to(symbol, frac, equity, prices[symbol],
                         held.get(symbol, 0.0))
        self.state["entered_day"] = today
        self.save()


def main() -> int:
    bot = Bot()
    log(f"krakatau bracket bot up, variant={bot.variant.name} "
        f"commit8={bot.commit8}")
    while True:
        try:
            bot.cycle()
        except SystemExit:
            raise
        except Exception as exc:  # keep racing through venue hiccups
            log(f"cycle error: {exc}")
        if os.environ.get("ONCE") == "1":
            return 0
        time.sleep(POLL_SEC)


if __name__ == "__main__":
    raise SystemExit(main())
