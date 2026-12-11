"""The pack's routes on ComfyUI's server, for its frontend. They never return a key or a token.

ComfyUI refuses cross-site requests to these routes, but anyone who can reach the server can
call them (design section 6), so they stay to reads, quotes and the account.
"""
from __future__ import annotations

import asyncio
import io as _io
import os
import threading
import time
import uuid

from aiohttp import web
from server import PromptServer

from . import body as B
from . import clients as C
from . import stub
from .config import BACKEND, BASE_URL, CLIENT_ID, JOURNAL_BACKEND, PROFILE, SCOPES, log

routes = PromptServer.instance.routes

if BACKEND == "staging":
    import zerogen
    from zerogen import LoginError
else:
    LoginError = Exception


def _err(status: int, code: str, message: str):
    return web.json_response({"error": {"code": code, "message": message}}, status=status)


# ------------------------------------------------------------------ account
_ME_CACHE: dict[str, tuple[float, dict]] = {}


def summarize_me(me, kind: str) -> dict:
    app = getattr(me, "app", None)
    key = getattr(me, "api_key", None)
    mode = (app.mode if app else key.mode if key else "live")
    return {
        "signed_in": True,
        "credential": kind,  # env | api_key | signin
        "mode": mode,
        "app": {"name": app.name, "client_id": app.client_id} if app else None,
        "key_name": key.name if key else None,
        "scopes": sorted((app or key).scopes) if (app or key) else [],
        "organization": {"id": me.organization.id, "name": me.organization.name},
        "organizations": [{"id": o.id, "name": o.name} for o in (getattr(me, "organizations", None) or [me.organization])],
        "sandbox_project": me.sandbox.project_id if getattr(me, "sandbox", None) else None,
        "user_id": me.user.id,
    }


async def me_for(user: str, fresh: bool = False) -> dict:
    base = {"backend": BACKEND, "profile": PROFILE if BACKEND == "staging" else None,
            "api": BASE_URL if BACKEND == "staging" else "stub (in-process, no network)"}
    kind = C.credential_kind(user)
    if kind is None:
        return {**base, "signed_in": False}
    hit = _ME_CACHE.get(user)
    if hit and not fresh and time.time() - hit[0] < 60:
        return {**base, **hit[1]}
    try:
        me = await C.route_client(user).me()
    except Exception as e:  # noqa: BLE001  shown to the artist, never with a secret
        return {**base, "signed_in": False, "credential": kind, "error": C.describe_error(e)}
    data = summarize_me(me, kind)
    _ME_CACHE[user] = (time.time(), data)
    return {**base, **data}


@routes.get("/zerogen/me")
async def _me(request):
    user = C.request_user(request)
    return web.json_response(await me_for(user, fresh=request.rel_url.query.get("fresh") == "1"))


_SIGNINS: dict[str, dict] = {}


@routes.post("/zerogen/signin/start")
async def _signin_start(request):
    user = C.request_user(request)
    loop = asyncio.get_running_loop()
    try:
        if BACKEND == "stub":
            device = stub.StubDeviceLogin(user)
        else:
            device = await loop.run_in_executor(None, lambda: zerogen.start_login(
                base_url=BASE_URL, client_id=CLIENT_ID, scopes=list(SCOPES), token_store=C.token_store(user)))
    except Exception as e:  # noqa: BLE001
        log.warning("ZeroGen sign-in didn't start: %s", C.describe_error(e))
        code = getattr(e, "code", "login_failed")
        return _err(502, code, getattr(e, "message", None) or str(e))
    sid = uuid.uuid4().hex
    sess = {"id": sid, "user": user, "state": "pending", "error": None, "started": time.time()}
    _SIGNINS[sid] = sess

    def wait():
        try:
            device.wait()
            if sess["state"] == "pending":
                sess["state"] = "signed_in"
                C.forget_api_key(user)  # a fresh sign-in replaces a pasted key
                C.drop_route_client(user)
                _ME_CACHE.pop(user, None)
        except LoginError as e:
            sess["state"], sess["error"] = "error", {"code": getattr(e, "code", "login_failed"), "message": getattr(e, "message", str(e))}
        except Exception as e:  # noqa: BLE001
            sess["state"], sess["error"] = "error", {"code": "login_failed", "message": C.describe_error(e)}
        log.info("ZeroGen sign-in %s: %s", sid[:8], sess["state"] if not sess["error"] else sess["error"]["code"])

    threading.Thread(target=wait, name="zerogen-signin", daemon=True).start()
    # The code is the artist's to type; it's shown once, in their dialog, and never logged.
    return web.json_response({
        "id": sid,
        "user_code": device.user_code,
        "verification_uri": device.verification_uri,
        "verification_uri_complete": device.verification_uri_complete,
        "expires_at": device.expires_at,
    })


@routes.get("/zerogen/signin/status")
async def _signin_status(request):
    sess = _SIGNINS.get(request.rel_url.query.get("id", ""))
    if sess is None or sess["user"] != C.request_user(request):
        return _err(404, "not_found", "No such sign-in")
    return web.json_response({"state": sess["state"], "error": sess["error"]})


@routes.post("/zerogen/signin/cancel")
async def _signin_cancel(request):
    body = await request.json()
    sess = _SIGNINS.get(body.get("id", ""))
    if sess and sess["user"] == C.request_user(request) and sess["state"] == "pending":
        sess["state"] = "cancelled"
    return web.json_response({"ok": True})


@routes.post("/zerogen/key")
async def _store_key(request):
    """Checks a pasted key with /v1/me, then stores it. The key is never sent back."""
    user = C.request_user(request)
    key = ((await request.json()).get("api_key") or "").strip()
    if not key.startswith("zg_") or len(key) < 20 or any(c.isspace() for c in key):
        return _err(400, "invalid_key", "That doesn't look like a ZeroGen API key (they start with zg_).")
    if BACKEND == "stub":
        stub.WORLD.signins[user] = {"at": time.time(), "kind": "api_key"}
        return web.json_response(await me_for(user, fresh=True))
    try:
        async with zerogen.AsyncZeroGen(api_key=key, base_url=BASE_URL, user_agent="zerogen-comfy-nodes-demo") as c:
            await c.me()
    except Exception as e:  # noqa: BLE001
        return _err(400, getattr(e, "code", "invalid_key"), C.describe_error(e))
    C.store_api_key(user, key)
    _ME_CACHE.pop(user, None)
    return web.json_response(await me_for(user, fresh=True))


@routes.post("/zerogen/signout")
async def _signout(request):
    user = C.request_user(request)
    _ME_CACHE.pop(user, None)
    if BACKEND == "stub":
        stub.WORLD.signins.pop(user, None)
        return web.json_response({"ok": True})
    C.forget_api_key(user)
    loop = asyncio.get_running_loop()
    try:
        await loop.run_in_executor(None, lambda: zerogen.logout(base_url=BASE_URL, token_store=C.token_store(user)))
    except Exception as e:  # noqa: BLE001
        return _err(502, getattr(e, "code", "logout_incomplete"), C.describe_error(e))
    C.drop_route_client(user)
    return web.json_response({"ok": True})


@routes.post("/zerogen/organization")
async def _organization(request):
    user = C.request_user(request)
    org = (await request.json()).get("id")
    C.save_prefs(user, organization=org)
    C.drop_route_client(user)
    _ME_CACHE.pop(user, None)
    return web.json_response(await me_for(user, fresh=True))


# ------------------------------------------------------------------ models (the search picker)
_MODELS: dict[tuple, tuple[float, list]] = {}


@routes.get("/zerogen/models")
async def _models(request):
    user = C.request_user(request)
    cap = request.rel_url.query.get("capability")
    key = (user, cap)
    hit = _MODELS.get(key)
    if not hit or time.time() - hit[0] > 600 or request.rel_url.query.get("fresh") == "1":
        try:
            # limit=50 returns the whole catalog in one page (the API's maximum); the default
            # paging took 2 to 3.6 s for 48 image models in the probe.
            items = await C.collect(C.route_client(user).models.list(capability=cap, limit=50))
        except C.NotSignedIn as e:
            return _err(401, "not_signed_in", str(e))
        except Exception as e:  # noqa: BLE001
            return _err(502, getattr(e, "code", "error"), C.describe_error(e))
        hit = _MODELS[key] = (time.time(), [{
            "id": m.id, "name": m.name, "operation": m.operation, "status": m.status,
            "sunset_at": str(m.sunset_at) if m.sunset_at else None} for m in items])
    return web.json_response({"models": hit[1], "cached_at": hit[0]})


# ------------------------------------------------------------------ quotes (the quote line)
_QUOTES: dict[str, tuple[float, dict]] = {}
_STAND_IN: dict[str, str] = {}


async def _stand_in_frame(user, client) -> str | None:
    """A Library image to price a local, not-yet-uploaded frame with; the line then says 'from'."""
    if user in _STAND_IN:
        return _STAND_IN[user]
    items = await C.collect(client.assets.search(type="image", limit=1), 1)
    if items:
        _STAND_IN[user] = items[0].id
        return items[0].id
    return None


@routes.post("/zerogen/quote")
async def _quote(request):
    user = C.request_user(request)
    q = await request.json()
    cap = q.get("capability", "image")
    try:
        client = C.route_client(user)
        inputs, estimated = [], False
        for role, ref in (q.get("inputs") or {}).items():
            if ref == "local":
                aid, estimated = await _stand_in_frame(user, client), True
            else:
                aid = ref
            if aid:
                inputs.append({"role": role, "asset": aid})
        body = B.build(cap, q.get("model_id", ""), q.get("prompt", ""), duration=q.get("duration"),
                       aspect_ratio=q.get("aspect_ratio", B.DEFAULT), resolution=q.get("resolution", B.DEFAULT),
                       settings=q.get("settings", ""), inputs=inputs)
    except (ValueError, C.NotSignedIn) as e:
        return _err(400, "not_quotable", str(e))
    h = B.request_hash(JOURNAL_BACKEND, body, 0)
    hit = _QUOTES.get(h)
    if hit and time.time() - hit[0] < 300:
        return web.json_response({**hit[1], "cached": True})
    try:
        # Never with maxCostMicroUsd: the API refuses a capped quote over the cap (probe finding 6),
        # and the line compares the uncapped quote with the node's cap itself.
        quote = await client.runs.quote(body)
    except Exception as e:  # noqa: BLE001
        return _err(400, getattr(e, "code", "error"), C.describe_error(e))
    data = {"quoted_micro_usd": quote.billing.quoted_micro_usd, "mode": quote.billing.mode, "estimated": estimated}
    _QUOTES[h] = (time.time(), data)
    return web.json_response(data)


# ------------------------------------------------------------------ assets (the Load Asset picker)
def _asset_json(a) -> dict:
    return {"id": a.id, "name": a.name, "type": a.type, "favorite": a.favorite,
            "labels": [l.name for l in (a.labels or [])], "width": a.width, "height": a.height,
            "created_at": str(a.created_at)}


@routes.get("/zerogen/assets")
async def _assets(request):
    user = C.request_user(request)
    qs = request.rel_url.query
    try:
        client = C.route_client(user)
        kw = {"limit": 30}
        if qs.get("q") and len(qs["q"].strip()) >= 2:
            kw["q"] = qs["q"].strip()
        if qs.get("type") in ("image", "video", "audio"):
            kw["type"] = qs["type"]
        if qs.get("favorite") == "1":
            kw["favorite"] = True
        items = await C.collect(client.assets.search(**kw), 30)
    except C.NotSignedIn as e:
        return _err(401, "not_signed_in", str(e))
    except Exception as e:  # noqa: BLE001
        return _err(502, getattr(e, "code", "error"), C.describe_error(e))
    return web.json_response({"assets": [_asset_json(a) for a in items]})


@routes.get("/zerogen/preview/{asset_id}")
async def _preview(request):
    """Streams a small preview. ComfyUI's --offline CSP keeps the browser off ZeroGen's storage
    host, so the server fetches the signed URL itself."""
    user = C.request_user(request)
    aid = request.match_info["asset_id"]
    try:
        client = C.route_client(user)
        if BACKEND == "stub":
            from PIL import Image
            blob = client._sync.assets.blob(aid)
            if client._sync.assets.get(aid).type == "video":
                import av
                with av.open(_io.BytesIO(blob)) as cont:
                    img = next(cont.decode(video=0)).to_image()
            else:
                img = Image.open(_io.BytesIO(blob)).convert("RGB")
            img.thumbnail((256, 256))
            buf = _io.BytesIO()
            img.save(buf, format="WEBP", quality=80)
            return web.Response(body=buf.getvalue(), content_type="image/webp")
        a = await client.assets.get(aid)
        if not a.preview:
            return _err(404, "no_preview", "No preview yet")
        import httpx
        async with httpx.AsyncClient(timeout=20) as h:
            r = await h.get(a.preview.image96_url if request.rel_url.query.get("size") == "96" else a.preview.image512_url)
        return web.Response(body=r.content, content_type=r.headers.get("content-type", "image/webp"))
    except Exception as e:  # noqa: BLE001
        return _err(502, getattr(e, "code", "error"), C.describe_error(e))


@routes.get("/zerogen/info")
async def _info(request):
    import comfyui_version
    return web.json_response({"pack": "zerogen-comfy-nodes demo", "backend": BACKEND,
                              "comfyui": comfyui_version.__version__, "pid": os.getpid()})
