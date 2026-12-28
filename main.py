"""Sandbox entrypoint: copy PREDICTED.json to /output, nothing else.

The make.fun grader runs this offline with no secrets; the live bot
(bot.py) runs on the entrant's own machine during the race window.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import sys

# Scorer cap for the bind file, and the bind nonce shape the kit
# issues: "mf1:" followed by 40 base32 characters (a-z, 2-7).
MAX_BIND_BYTES = 16384
NONCE_RE = re.compile(r"mf1:[a-z2-7]{40}\Z")


def bind_problem(path: Path) -> str | None:
    """Why this bind file would score valid=0, or None if it is sound.

    A truncated or hand-edited PREDICTED.json copied blindly would
    only fail at the deadline reading, so name the exact defect here
    instead: the file must parse as a JSON object, stay within the
    scorer's byte cap, and carry a handle plus a signed receipt
    whose order holds the mf1 bind nonce. Returning the reason (not
    just False) makes a broken bind diagnosable from the grader log
    alone, without rerunning anything locally.
    """
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return f"cannot read bind file: {exc.strerror or exc}"
    if len(raw) > MAX_BIND_BYTES:
        return f"bind file is {len(raw)} bytes, over the {MAX_BIND_BYTES} cap"
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return "bind file is not valid UTF-8 JSON"
    if not isinstance(doc, dict):
        return "bind file JSON is not an object"
    if not doc.get("handle"):
        return "bind file has no handle"
    receipt = doc.get("receipt")
    if not isinstance(receipt, dict) or not receipt.get("signature"):
        return "bind file receipt has no signature"
    order = doc.get("order")
    nonce = order.get("client_order_id") if isinstance(order, dict) else None
    if not isinstance(nonce, str) or not NONCE_RE.fullmatch(nonce):
        return "bind nonce is not mf1:<40-char base32>"
    return None


def valid_bind(path: Path) -> bool:
    """True only for a bind file the scorer can accept."""
    return bind_problem(path) is None


def main() -> int:
    bot_dir = Path(os.environ.get("MAKEFUN_BOT_DIR", "/bot"))
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    source = bot_dir / "PREDICTED.json"
    problem = bind_problem(source)
    if problem is not None:
        print(f"PREDICTED.json rejected: {problem}", file=sys.stderr)
        return 1
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / "PREDICTED.json"
    try:
        shutil.copyfile(source, target)
    except OSError as exc:
        print(f"copy failed: {exc}", file=sys.stderr)
        return 1
    # A short write would hand the scorer a truncated bind; verify
    # the copy is byte-for-byte the size of the validated source.
    if target.stat().st_size != source.stat().st_size:
        print("copy truncated: size mismatch after copy", file=sys.stderr)
        return 1
    print(f"PREDICTED.json staged ({source.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
