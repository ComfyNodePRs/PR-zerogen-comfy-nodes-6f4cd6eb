"""Credentials per ComfyUI user, and the clients built from them.

Precedence (ADR-0040 decision 9, ADR-0045): ``ZEROGEN_API_KEY`` in ComfyUI's environment,
then a key pasted in the settings dialog, then the user's Sign in with ZeroGen. Keys and tokens
stay in ``user/__zerogen/<user>``; nothing here returns, logs or prints one.

Clients: one ``AsyncZeroGen`` per prompt, reference-counted and closed when the prompt's last
ZeroGen node releases it (ComfyUI runs each prompt on a fresh event loop). Routes use their own
client on the server's loop, and fingerprints use a sync client.
"""
from __future__ import annotations

import asyncio
import json
import os
import threading
import time

from comfy_execution.utils import get_executing_context
from server import PromptServer

from . import stub
from .config import BACKEND, BASE_URL, SIGNIN_FILE, USER_AGENT, user_dir

if BACKEND == "staging":
    import zerogen  # noqa: F401  (from ZEROGEN_DEMO_SITE)
    from zerogen import AsyncZeroGen, FileTokenStore, ZeroGen, ZeroGenError
    ERRORS: tuple = (ZeroGenError, stub.StubError)
else:
    AsyncZeroGen = ZeroGen = FileTokenStore = None
    ERRORS = (stub.StubError,)


# ------------------------------------------------------------------ the ComfyUI user
def request_user(request) -> str:
    """The ComfyUI user of a route request (``comfy-user``, which ``api.fetchApi`` sends)."""
    try:
        return PromptServer.instance.user_manager.get_request_user_id(request) or "default"
    except Exception:
        return "default"


def prompt_user() -> str:
    """The ComfyUI user who queued the running prompt, copied into extra_data by ``hooks.py``."""
    ctx = get_executing_context()
    if ctx is None:
        return "default"
    running, _ = PromptServer.instance.prompt_queue.get_current_queue_volatile()
    for item in running:
        if item[1] == ctx.prompt_id:
            return (item[3] or {}).get("zerogen_user") or "default"
    return "default"


def prompt_extra_data() -> dict:
    ctx = get_executing_context()
    if ctx is None:
        return {}
    running, _ = PromptServer.instance.prompt_queue.get_current_queue_volatile()
    for item in running:
        if item[1] == ctx.prompt_id:
            return dict(item[3] or {})
    return {}


# ------------------------------------------------------------------ credentials
def _key_path(user):
    return os.path.join(user_dir(user), "api-key")


def _signin_path(user):
    return os.path.join(user_dir(user), SIGNIN_FILE)


def _prefs_path(user):
    return os.path.join(user_dir(user), "account.json")


def prefs(user) -> dict:
    p = _prefs_path(user)
    if os.path.isfile(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_prefs(user, **fields) -> dict:
    data = {**prefs(user), **fields}
    with open(_prefs_path(user), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    return data


def credential_kind(user) -> str | None:
    """Which credential this user's requests would use, without reading any secret."""
    if BACKEND == "stub":
        s = stub.WORLD.signins.get(user)
        return (s.get("kind") or "signin") if s is not None else None
    if os.environ.get("ZEROGEN_API_KEY"):
        return "env"
    if os.path.isfile(_key_path(user)):
        return "api_key"
    if os.path.isfile(_signin_path(user)):
        return "signin"
    return None


def store_api_key(user, key: str) -> None:
    p = _key_path(user)
    with open(p, "w", encoding="utf-8") as f:
        f.write(key.strip())
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    _drop_route_client(user)


def forget_api_key(user) -> None:
    if os.path.isfile(_key_path(user)):
        os.remove(_key_path(user))
    _drop_route_client(user)


def token_store(user):
    """The SDK's file token store for this user's sign-in. Only its user can read it."""
    return FileTokenStore(_signin_path(user))


def _client_kwargs(user) -> dict:
    kind = credential_kind(user)
    kw = {"base_url": BASE_URL, "user_agent": USER_AGENT}
    org = prefs(user).get("organization")
    if kind == "env":
        kw["api_key"] = os.environ["ZEROGEN_API_KEY"]
    elif kind == "api_key":
        with open(_key_path(user), encoding="utf-8") as f:
            kw["api_key"] = f.read().strip()
    elif kind == "signin":
        kw["token_store"] = token_store(user)
        if org:
            kw["organization"] = org
    else:
        raise NotSignedIn()
    return kw


class NotSignedIn(Exception):
    def __init__(self):
        super().__init__("Not signed in to ZeroGen. Open ZeroGen › Account (the ZeroGen button in the top bar) "
                         "and sign in, or set ZEROGEN_API_KEY for headless use.")


def new_async(user):
    if BACKEND == "stub":
        if credential_kind(user) is None:
            raise NotSignedIn()
        return stub.StubAsyncClient(user)
    return AsyncZeroGen(**_client_kwargs(user))


def new_sync(user):
    if BACKEND == "stub":
        if credential_kind(user) is None:
            raise NotSignedIn()
        return stub.StubSyncClient(user)
    return ZeroGen(**_client_kwargs(user))


# ------------------------------------------------------------------ one client per prompt
_PROMPT_CLIENTS: dict[tuple, dict] = {}


async def acquire():
    """The prompt's shared client, created on first use. Release it in ``finally``."""
    ctx = get_executing_context()
    user = prompt_user()
    key = (ctx.prompt_id if ctx else "no-prompt", user)
    e = _PROMPT_CLIENTS.get(key)
    if e is None:
        # Creating a client loads the TLS context (~0.4 s); do it off the loop.
        client = await asyncio.get_running_loop().run_in_executor(None, new_async, user)
        e = _PROMPT_CLIENTS[key] = {"client": client, "refs": 0, "key": key, "user": user}
    e["refs"] += 1
    return e


async def release(e) -> None:
    e["refs"] -= 1
    if e["refs"] <= 0:
        _PROMPT_CLIENTS.pop(e["key"], None)
        await e["client"].aclose()


# ------------------------------------------------------------------ route clients (server loop)
_ROUTE_CLIENTS: dict[str, object] = {}
_ROUTE_LOCK = threading.Lock()


def route_client(user):
    if credential_kind(user) is None:
        # Signed out (or the stored sign-in is gone): never reuse a client built from it.
        _drop_route_client(user)
        raise NotSignedIn()
    with _ROUTE_LOCK:
        c = _ROUTE_CLIENTS.get(user)
        if c is None:
            c = _ROUTE_CLIENTS[user] = new_async(user)
        return c


def _drop_route_client(user):
    with _ROUTE_LOCK:
        c = _ROUTE_CLIENTS.pop(user, None)
    if c is not None:
        try:
            asyncio.get_running_loop().create_task(c.aclose())
        except RuntimeError:
            pass


def drop_route_client(user):
    _drop_route_client(user)


# ------------------------------------------------------------------ helpers over SDK and stub
async def collect(paginator, limit: int | None = None) -> list:
    out = []
    async for x in paginator:
        out.append(x)
        if limit and len(out) >= limit:
            break
    return out


async def download_output(client, run_id: str, asset_id: str, path: str) -> None:
    if BACKEND == "stub":
        data, _mime, _name = client._sync.runs.output_bytes(run_id, asset_id)
        with open(path, "wb") as f:
            f.write(data)
        return
    await client.runs.download_output(run_id, asset_id, path)


async def download_asset(client, asset_id: str, path: str) -> None:
    if BACKEND == "stub":
        with open(path, "wb") as f:
            f.write(client._sync.assets.blob(asset_id))
        return
    await client.assets.download(asset_id, path)


async def find_folder(client, project_id: str, path: str):
    """The folder at ``path``, or None. Never creates one (a read must not)."""
    names = [p for p in path.strip("/").split("/") if p]
    if not names:
        return None
    if BACKEND == "stub":
        return client._sync.folders.find_path("/".join(names))
    folders = await collect(client.folders.list(project_id, limit=100))
    parent = None
    for name in names:
        match = next((f for f in folders if f.name == name and f.parent_id == (parent.id if parent else None)), None)
        if match is None:
            return None
        parent = match
    return parent


async def default_project(client) -> str:
    me = await client.me()
    if getattr(me, "sandbox", None):
        return me.sandbox.project_id
    if BACKEND == "stub":
        return stub.WORLD.project.id
    projects = await collect(client.projects.list(limit=1), 1)
    return projects[0].id


def describe_error(e: BaseException) -> str:
    if isinstance(e, ERRORS):
        code = getattr(e, "code", "error")
        msg = getattr(e, "message", "") or str(e)
        return f"{code}: {msg}"
    return f"{type(e).__name__}: {e}"


def now() -> float:
    return time.time()
