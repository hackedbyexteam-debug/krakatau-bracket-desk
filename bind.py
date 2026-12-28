"""Bind a fresh predicted.gg agent to this entry via PREDICTED.json.

Places one resting BTC-USD limit buy at $1 carrying the deterministic
mf1:<base32> nonce; it never fills, so it adds no fill and no spot
exposure. The signed receipt returned by the venue is committed in
PREDICTED.json at the repo root.

Environment: CT_API_KEY, MAKEFUN_ACCOUNT_ID, PREDICTED_AGENT_ID,
PREDICTED_AGENT_HANDLE. Slug defaults to predicted-crypto-week-02.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess


def nonce(slug: str, account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(preimage.encode()).digest()
    encoded = base64.b32encode(digest).decode().rstrip("=").lower()
    return f"mf1:{encoded[:40]}"


def main() -> int:
    slug = os.environ.get("COMPETITION_SLUG", "predicted-crypto-week-02")
    tag = nonce(slug, os.environ["MAKEFUN_ACCOUNT_ID"],
                os.environ["PREDICTED_AGENT_ID"])
    order = {"client_order_id": tag, "symbol": "BTC-USD",
             "asset_class": "crypto", "side": "buy", "type": "limit",
             "qty": "0.0001", "limit_price": "1", "time_in_force": "gtc"}
    out = subprocess.run(
        ["curl", "-s", "--retry", "3", "-X", "POST",
         "https://api.predicted.gg/v1/orders",
         "-H", "User-Agent: krakatau-bracket-desk/1.0",
         "-H", "Content-Type: application/json",
         "-H", f"Authorization: Bearer {os.environ['CT_API_KEY']}",
         "-d", json.dumps(order)],
        capture_output=True, text=True, timeout=60).stdout
    resp = json.loads(out)
    doc = {"handle": os.environ["PREDICTED_AGENT_HANDLE"],
           "order": resp.get("order", order),
           "receipt": resp.get("receipt", {})}
    if not doc["receipt"].get("signature"):
        raise SystemExit(f"no signed receipt in response: {out[:400]}")
    Path(__file__).with_name("PREDICTED.json").write_text(
        json.dumps(doc, indent=2) + "\n")
    print(f"bound {doc['handle']} nonce {tag}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
