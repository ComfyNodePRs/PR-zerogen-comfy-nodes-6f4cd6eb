"""Paths, the backend switch and constants for the demo pack.

The demo talks to one of two backends, chosen when ComfyUI starts:

- ``stub`` (default): an in-process stand-in for ``/v1`` (``stub.py``). No network.
- ``staging``: the real ``zerogen`` SDK against ZeroGen's staging API. Production is refused.
"""
from __future__ import annotations

import logging
import os
import re
import sys

import folder_paths

BACKEND = os.environ.get("ZEROGEN_DEMO_BACKEND", "stub").strip().lower()
if BACKEND not in ("stub", "staging"):
    raise RuntimeError(f"ZEROGEN_DEMO_BACKEND must be stub or staging, not {BACKEND!r}")

BASE_URL = os.environ.get("ZEROGEN_DEMO_BASE_URL", "https://api.zerogen-staging.com/v1").rstrip("/")
if BACKEND == "staging" and "staging" not in BASE_URL:
    # The demo never calls production: test mode on staging only.
    raise RuntimeError(f"the demo only calls ZeroGen's staging API, not {BASE_URL}")

# Which of the ComfyUI apps on staging to sign in with: "test" (placeholder media, nothing charged)
# or "live" (real models, charged). Each keeps its own sign-in file and journal entries.
PROFILE = os.environ.get("ZEROGEN_DEMO_PROFILE", "test").strip().lower()
if PROFILE not in ("test", "live"):
    raise RuntimeError(f"ZEROGEN_DEMO_PROFILE must be test or live, not {PROFILE!r}")
_CLIENT_IDS = {"test": "client_01M9H2R9HZ60V78HNRXRCVZJVW", "live": "client_01M9H2R9E1VSVGSDGTRBBBWPHW"}
CLIENT_ID = os.environ.get("ZEROGEN_DEMO_CLIENT_ID", _CLIENT_IDS[PROFILE])
SIGNIN_FILE = "signin.json" if PROFILE == "test" else "signin-live.json"
# The journal key's backend part, so a live request never reuses a test run (or the reverse).
JOURNAL_BACKEND = "stub" if BACKEND == "stub" else f"staging-{PROFILE}"

# The walkthrough's spending guard for live runs: a total budget across every run, and a ceiling on
# any one quote. 0 turns a limit off. This stands in for the design's soft session budget.
BUDGET_USD = float(os.environ.get("ZEROGEN_DEMO_BUDGET_USD", "0") or 0)
MAX_QUOTE_USD = float(os.environ.get("ZEROGEN_DEMO_MAX_QUOTE_USD", "0") or 0)

# The scopes the design's settings dialog recommends (design.md section 6), nothing destructive.
SCOPES = (
    "models:read",
    "runs:read",
    "runs:create",
    "runs:cancel",
    "uploads:create",
    "library:read",
    "library:organize",
    "account:read",
)

PACK_VERSION = "0.0.1-demo"
USER_AGENT = f"zerogen-comfy-nodes-demo/{PACK_VERSION}"

# Default caps (design decision 9).
DEFAULT_CAP_USD = {"image": 2.00, "video": 10.00}

# The SDK lives outside ComfyUI's Python for the demo; append it after site-packages so
# ComfyUI's own httpx and pydantic win.
SITE = os.environ.get("ZEROGEN_DEMO_SITE")
if SITE and SITE not in sys.path:
    sys.path.append(SITE)

# httpx logs every request line at INFO. Signed storage URLs carry signatures in their
# queries, so keep request logging off.
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)

log = logging.getLogger("zerogen_demo")


def system_dir() -> str:
    """``user/__zerogen``: ComfyUI never serves a ``__`` user directory over HTTP."""
    d = folder_paths.get_system_user_directory("zerogen")
    os.makedirs(d, exist_ok=True)
    return d


def user_dir(user: str | None) -> str:
    """Each ComfyUI user's credentials live apart, ``user/__zerogen/<user>``."""
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", user or "default") or "default"
    d = os.path.join(system_dir(), name)
    os.makedirs(d, exist_ok=True)
    return d


def temp_dir() -> str:
    d = os.path.join(folder_paths.get_temp_directory(), "zerogen")
    os.makedirs(d, exist_ok=True)
    return d


def cache_dir() -> str:
    d = os.path.join(system_dir(), "cache")
    os.makedirs(d, exist_ok=True)
    return d


def usd(micro: int | None) -> str:
    if micro is None:
        return "?"
    return f"${micro / 1_000_000:,.2f}" if micro >= 10_000 or micro == 0 else f"${micro / 1_000_000:,.4f}"
