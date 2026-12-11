"""The walkthrough's spending ledger for live runs, ``user/__zerogen/live-spend.json``.

Each run counts at its charged amount once charged, its held amount while held, nothing once
released, and its quote until ZeroGen reports any of those. A run is admitted only if its quote fits
in what's left of ``ZEROGEN_DEMO_BUDGET_USD``, and the node's cap is lowered to what's left.
"""
from __future__ import annotations

import json
import os
import threading
import time

from .config import BUDGET_USD, MAX_QUOTE_USD, PROFILE, system_dir, usd

_LOCK = threading.RLock()
ENABLED = bool(BUDGET_USD or MAX_QUOTE_USD)


def _path() -> str:
    return os.path.join(system_dir(), f"{PROFILE}-spend.json")


def _load() -> dict:
    p = _path()
    if os.path.isfile(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {"runs": {}}


def _save(data: dict) -> None:
    tmp = _path() + ".partial"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, _path())


def amount(e: dict) -> int:
    if e.get("charged") is not None:
        return int(e["charged"])
    if e.get("state") == "released":
        return 0
    if e.get("held") is not None:
        return int(e["held"])
    return int(e.get("quoted") or 0)


def total() -> int:
    with _LOCK:
        return sum(amount(e) for e in _load()["runs"].values())


def remaining() -> int:
    return int(BUDGET_USD * 1_000_000) - total()


def admit(quoted: int, cap: int) -> int:
    """Raises when a run mustn't start; otherwise returns the cap to send, within what's left."""
    if MAX_QUOTE_USD and quoted > MAX_QUOTE_USD * 1_000_000:
        raise ValueError(f"The quote, {usd(quoted)}, is over the walkthrough's {usd(int(MAX_QUOTE_USD * 1e6))} "
                         "per-run limit. Nothing ran; ask before running it.")
    if BUDGET_USD:
        left = remaining()
        if quoted > left:
            raise ValueError(f"The quote, {usd(quoted)}, is more than the walkthrough budget has left "
                             f"({usd(left)} of {usd(int(BUDGET_USD * 1e6))}). Nothing ran.")
        cap = min(cap, left)
    return cap


def note(run, quoted: int | None = None, model: str | None = None) -> None:
    b = getattr(run, "billing", None)
    with _LOCK:
        data = _load()
        e = data["runs"].setdefault(run.id, {"created": time.time()})
        if quoted is not None:
            e["quoted"] = quoted
        if model:
            e["model"] = model
        e["status"] = run.status
        if b is not None:
            e["mode"] = b.mode
            e["state"] = b.state
            e["held"] = b.held_micro_usd
            e["charged"] = b.charged_micro_usd
            if b.quoted_micro_usd is not None:
                e["quoted"] = b.quoted_micro_usd
        e["updated"] = time.time()
        _save(data)


def line() -> str | None:
    if not BUDGET_USD:
        return None
    return f"Walkthrough budget: {usd(total())} of {usd(int(BUDGET_USD * 1e6))} used (charged, held or quoted)"
