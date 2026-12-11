"""An in-process stand-in for ZeroGen's /v1, shaped like the ``zerogen`` SDK's clients.

It exists so the demo can be built and filmed without a network or a credential. Everything
here is invented: models, prices, the Library and the runs. Nothing is sent anywhere and
nothing is charged. ``ZEROGEN_DEMO_STUB_MODE`` picks ``live`` (default: charges are shown,
folders and labels work, runs link to ZeroGen) or ``test`` (what a test credential gets).
"""
from __future__ import annotations

import asyncio
import hashlib
import io as _io
import math
import os
import threading
import time
import uuid
from types import SimpleNamespace as NS

from .config import BACKEND

STUB_MODE = os.environ.get("ZEROGEN_DEMO_STUB_MODE", "live").strip().lower()
WEB_HOST = "https://app.zerogen.example"  # a stub host; never a real ZeroGen address


class StubError(Exception):
    """Shaped like ``zerogen.ZeroGenError``."""

    def __init__(self, status: int, code: str, message: str, details: dict | None = None, retry_after: int | None = None):
        super().__init__(f"{status} {code}: {message}")
        self.status, self.code, self.message, self.details = status, code, message, details or {}
        self.param = None
        self.retryable = status in (429, 503)
        self.reason = None
        self.headers = {"retry-after": str(retry_after)} if retry_after else {}


# ------------------------------------------------------------------ catalog
_MODELS = [
    # id, name, capability, operation, base price µUSD (per image, or per second at 720p), status
    ("bytedance/seedream-5-flash/generate", "Seedream 5 Flash", "image", "generate", 23_400, "active"),
    ("openai/gpt-image-2/generate", "GPT Image 2", "image", "generate", 42_000, "active"),
    ("google/nano-banana-3/edit", "Nano Banana 3 Edit", "image", "edit", 39_000, "active"),
    ("black-forest-labs/flux-2-pro/generate", "FLUX.2 Pro", "image", "generate", 55_000, "active"),
    ("kling/o3-pro/image-to-video", "Kling O3 Pro", "video", "image-to-video", 112_000, "active"),
    ("kling/o3-standard/image-to-video", "Kling O3 Standard", "video", "image-to-video", 56_000, "active"),
    ("bytedance/seedance-2.0-mini/image-to-video", "Seedance 2.0 Mini", "video", "image-to-video", 52_000, "active"),
    ("bytedance/seedance-2.0-fast/image-to-video", "Seedance 2.0 Fast", "video", "image-to-video", 80_000, "active"),
    ("google/veo-4-fast/image-to-video", "Veo 4 Fast", "video", "image-to-video", 150_000, "active"),
    ("minimax/hailuo-03/image-to-video", "Hailuo 03", "video", "image-to-video", 45_000, "active"),
    ("lumalabs/ray-3/image-to-video", "Ray 3", "video", "image-to-video", 98_000, "deprecated"),
    ("google/veo-4/text-to-video", "Veo 4", "video", "text-to-video", 400_000, "active"),
]
_RES_FACTOR = {"480p": 0.55, "720p": 1.0, "1080p": 1.8, "4k": 4.0}


def _price(body: dict) -> int:
    m = next((x for x in _MODELS if x[0] == body.get("model")), None)
    if m is None:
        raise StubError(400, "model_unavailable", f"{body.get('model')} isn't available to this organization; pick a replacement with the same operation")
    out = body.get("output") or {}
    if m[2] == "image":
        return m[4] * int(out.get("count") or 1)
    secs = float(out.get("durationSeconds") or 5)
    return int(round(m[4] * secs * _RES_FACTOR.get(str(out.get("resolution") or "720p"), 1.0), -2))


# ------------------------------------------------------------------ media
def _plate(seed: int, w: int = 1280, h: int = 720, label: str = ""):
    """A procedural 'plate': sky, sun, layered hills. Deterministic per seed."""
    from PIL import Image, ImageDraw, ImageFilter
    import random
    rnd = random.Random(seed)
    palettes = [
        ((24, 38, 74), (232, 140, 92), (255, 214, 140)),
        ((14, 52, 70), (120, 190, 200), (250, 240, 200)),
        ((40, 22, 60), (210, 90, 120), (255, 190, 120)),
        ((20, 40, 30), (150, 180, 120), (240, 230, 170)),
    ]
    top, mid, sun = palettes[seed % len(palettes)]
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):
        t = y / (h - 1)
        c = tuple(int(top[i] + (mid[i] - top[i]) * min(1, t * 1.4)) for i in range(3))
        for x in range(w):
            px[x, y] = c
    d = ImageDraw.Draw(img)
    sx, sy, r = int(w * rnd.uniform(0.25, 0.75)), int(h * rnd.uniform(0.3, 0.45)), int(h * 0.09)
    d.ellipse([sx - r, sy - r, sx + r, sy + r], fill=sun)
    img = img.filter(ImageFilter.GaussianBlur(1.2))
    d = ImageDraw.Draw(img)
    for layer in range(4):
        base = h * (0.55 + layer * 0.11)
        amp = h * (0.08 - layer * 0.012)
        ph = rnd.uniform(0, 6.28)
        shade = tuple(max(0, int(top[i] * (0.9 - layer * 0.18) + 10)) for i in range(3))
        pts = [(0, h)]
        for x in range(0, w + 16, 16):
            pts.append((x, base + amp * math.sin(x / w * (3 + layer) + ph) + amp * 0.4 * math.sin(x / w * 11 + ph * 2)))
        pts.append((w, h))
        d.polygon(pts, fill=shade)
    if label:
        d.text((24, h - 40), label, fill=(255, 255, 255))
    return img


def _png(img) -> bytes:
    buf = _io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _placeholder_image(prompt: str, idx: int):
    from PIL import ImageDraw
    seed = int(hashlib.sha256(f"{prompt}|{idx}".encode()).hexdigest()[:8], 16)
    img = _plate(seed, 1024, 1024)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 1024, 44], fill=(0, 0, 0))
    d.text((16, 14), "STUB OUTPUT · placeholder image · " + prompt[:80], fill=(255, 255, 255))
    return img


def _placeholder_video(frame_png: bytes | None, prompt: str, seconds: float, path: str) -> None:
    """A slow push-in on the start frame, H.264, so the output visibly comes from the input."""
    import av
    import numpy as np
    from PIL import Image, ImageDraw
    if frame_png:
        src = Image.open(_io.BytesIO(frame_png)).convert("RGB")
    else:
        src = _plate(int(hashlib.sha256(prompt.encode()).hexdigest()[:8], 16))
    W, H, fps = 960, 540, 24
    src = src.resize((W, H))
    n = max(12, int(min(seconds, 6) * fps))
    out = av.open(path, mode="w")
    st = out.add_stream("libx264", rate=fps)
    st.width, st.height, st.pix_fmt = W, H, "yuv420p"
    st.options = {"crf": "26", "preset": "veryfast"}
    for i in range(n):
        z = 1.0 + 0.16 * i / (n - 1)
        cw, ch = W / z, H / z
        x0, y0 = (W - cw) / 2 + 30 * i / n, (H - ch) / 2
        f = src.resize((W, H), box=(x0, y0, x0 + cw, y0 + ch))
        d = ImageDraw.Draw(f)
        d.rectangle([0, H - 30, W, H], fill=(0, 0, 0))
        d.text((12, H - 22), f"STUB OUTPUT · placeholder video · {prompt[:70]}", fill=(255, 255, 255))
        frame = av.VideoFrame.from_ndarray(np.asarray(f), format="rgb24")
        for p in st.encode(frame):
            out.mux(p)
    for p in st.encode():
        out.mux(p)
    out.close()


# ------------------------------------------------------------------ the world
class _World:
    def __init__(self):
        self.lock = threading.RLock()
        self.org = NS(id="org_stub_demo", name="Northwind Pictures (stub)")
        self.project = NS(id="proj_stub_spot_a", name="Spot A")
        self.folders: dict[str, NS] = {}
        self.labels = {n: NS(id=f"lbl_{n.replace('-', '_')}", name=n, color="#4f8cff", archived=False, description=None)
                       for n in ("approved", "needs-review", "in-comp", "hero")}
        self.assets: dict[str, NS] = {}
        self.blobs: dict[str, bytes] = {}
        self.by_sha: dict[str, str] = {}
        self.runs: dict[str, dict] = {}
        self.signins: dict[str, dict] = {}
        self._seed()

    def _folder(self, path: str) -> NS:
        parent = None
        f = None
        for name in [p for p in path.split("/") if p]:
            key = f"{parent.id if parent else ''}/{name}"
            f = self.folders.get(key)
            if f is None:
                f = NS(id=f"fld_{uuid.uuid4().hex[:10]}", name=name, parent_id=parent.id if parent else None,
                       project_id=self.project.id, path=((parent.path + "/") if parent else "") + name)
                self.folders[key] = f
            parent = f
        return f

    def folder_by_path(self, path: str) -> NS | None:
        parent = None
        for name in [p for p in path.split("/") if p]:
            f = self.folders.get(f"{parent.id if parent else ''}/{name}")
            if f is None:
                return None
            parent = f
        return parent

    def _add_asset(self, name, data, mime, kind, folder=None, labels=(), favorite=False, origin="upload",
                   prompt=None, run_id=None, width=None, height=None, duration_ms=None, created=None):
        aid = f"ast_{uuid.uuid4().hex[:12]}"
        sha = hashlib.sha256(data).hexdigest()
        a = NS(id=aid, project_id=self.project.id, name=name, type=kind, origin=origin, mime_type=mime,
               size_bytes=len(data), width=width, height=height, duration_ms=duration_ms, favorite=favorite,
               labels=[NS(id=self.labels[l].id, name=l) for l in labels], run_id=run_id, output_index=0 if run_id else None,
               created_by=NS(id="usr_stub", name="Mara (stub)"), created_via="api", declared=None,
               created_at=created or time.time(), web_url=(f"{WEB_HOST}/library/assets/{aid}" if STUB_MODE == "live" else None),
               prompt=prompt, prompt_truncated=False, preview=None, folders=set([folder.id] if folder else []))
        self.assets[aid] = a
        self.blobs[aid] = data
        if origin == "upload":
            # As staging behaves: an upload dedupes against earlier uploads, not run outputs.
            self.by_sha[sha] = aid
        return a

    def _seed(self):
        now = time.time()
        plates = [
            ("SH010_plate_v001.png", "SH010/plates", 3, ("approved",), False, now - 86400 * 3),
            ("SH010_plate_v002.png", "SH010/plates", 7, ("approved",), True, now - 86400 * 1),
            ("SH010_plate_v003_wip.png", "SH010/plates", 11, (), False, now - 3600 * 5),
            ("SH020_plate_v001.png", "SH020/plates", 2, ("approved",), False, now - 86400 * 2),
            ("SH030_plate_v004.png", "SH030/plates", 5, ("approved",), True, now - 3600 * 20),
            ("moodboard_dusk.png", "", 9, ("hero",), False, now - 86400 * 6),
        ]
        for name, path, seed, labels, fav, created in plates:
            img = _plate(seed, label="")
            self._add_asset(name, _png(img), "image/png", "image", self._folder(path) if path else None, labels, fav,
                            width=img.width, height=img.height, created=created)
        for p in ("SH010/anim", "SH020/anim"):
            self._folder(p)


WORLD = _World() if BACKEND == "stub" else None
if WORLD is not None:
    from . import journal as _journal
    _journal.purge("stub")


def _asset_view(a: NS) -> NS:
    return a


# ------------------------------------------------------------------ resources
class _Page:
    def __init__(self, items):
        self._items = items

    def __aiter__(self):
        async def gen():
            for x in self._items:
                yield x
        return gen()

    def __iter__(self):
        return iter(self._items)


class _Models:
    def list(self, *, capability=None, q=None, limit=None, **_):
        items = [NS(id=i, name=n, capability=c, operation=o, status=s,
                    sunset_at=("2027-01-31T00:00:00Z" if s == "deprecated" else None))
                 for i, n, c, o, _p, s in _MODELS if (capability is None or c == capability)
                 and (not q or q.lower() in (i + " " + n).lower())]
        return _Page(items)


class _Runs:
    def quote(self, body, **_):
        return NS(model=body.get("model"), inputs=[], billing=NS(mode="test" if STUB_MODE == "test" else "platform",
                                                                  quoted_micro_usd=_price(body)))

    def create(self, body, *, idempotency_key=None, **_):
        w = WORLD
        with w.lock:
            for r in w.runs.values():
                if idempotency_key and r["idem"] == idempotency_key:
                    return self._view(r)
            price = _price(body)
            cap = body.get("maxCostMicroUsd")
            if cap is not None and price > cap:
                raise StubError(402, "cost_limit_exceeded", "The quote is over maxCostMicroUsd; nothing started.",
                                {"quotedMicroUsd": price, "maxCostMicroUsd": cap})
            model = next(x for x in _MODELS if x[0] == body["model"])
            delay = float(((body.get("test") or {}).get("delaySeconds")) or (5 if model[2] == "image" else 14))
            rid = f"run_{uuid.uuid4().hex[:12]}"
            now = time.time()
            r = {"id": rid, "idem": idempotency_key, "body": body, "capability": model[2], "price": price,
                 "created": now, "start": now + 1.2, "end": now + 1.2 + delay, "status": None, "outputs": [],
                 "cancelled": False, "materialized": False}
            w.runs[rid] = r
            return self._view(r)

    def _status(self, r):
        if r["cancelled"]:
            return "cancelled"
        now = time.time()
        if now < r["start"]:
            return "queued"
        if now < r["end"]:
            return "running"
        if not r["materialized"]:
            self._materialize(r)
        return "succeeded"

    def _materialize(self, r):
        w = WORLD
        body = r["body"]
        prompt = body.get("prompt") or ""
        dest = w.folder_by_path("ComfyUI") or w._folder("ComfyUI")
        if r["capability"] == "image":
            img = _placeholder_image(prompt, 0)
            a = w._add_asset(f"{r['id'][-6:]}_image.png", _png(img), "image/png", "image", dest, origin="generated",
                             prompt=prompt, run_id=r["id"], width=img.width, height=img.height)
        else:
            frame = None
            for inp in body.get("inputs") or []:
                if inp.get("role") in ("start-frame", "source") and inp.get("asset") in w.blobs:
                    frame = w.blobs[inp["asset"]]
            secs = float((body.get("output") or {}).get("durationSeconds") or 5)
            import tempfile
            tmp = os.path.join(tempfile.gettempdir(), f"zg_stub_{r['id']}.mp4")
            _placeholder_video(frame, prompt, secs, tmp)
            with open(tmp, "rb") as f:
                data = f.read()
            os.remove(tmp)
            a = w._add_asset(f"{r['id'][-6:]}_video.mp4", data, "video/mp4", "video", dest, origin="generated",
                             prompt=prompt, run_id=r["id"], width=960, height=540, duration_ms=int(min(secs, 6) * 1000))
        r["outputs"] = [a.id]
        r["materialized"] = True

    def _view(self, r):
        st = self._status(r)
        live = STUB_MODE == "live"
        ended = st in ("succeeded", "cancelled")
        outs = []
        if st == "succeeded":
            for i, aid in enumerate(r["outputs"]):
                a = WORLD.assets[aid]
                outs.append(NS(index=i, status="succeeded", error=None, warnings=None,
                               asset=NS(id=a.id, mime_type=a.mime_type, width=a.width, height=a.height,
                                        duration_ms=a.duration_ms, preview=None)))
        else:
            outs.append(NS(index=0, status={"queued": "queued", "running": "running", "cancelled": "cancelled"}[st],
                           asset=None, error=None, warnings=None))
        charged = None
        state = "held"
        if ended:
            state = "charged" if (live and st == "succeeded") else "released"
            charged = int(r["price"] * 0.92) if state == "charged" else 0
        billing = NS(mode="platform" if live else "test", state=state, quoted_micro_usd=r["price"],
                     held_micro_usd=None if ended else r["price"], charged_micro_usd=charged)
        web = f"{WEB_HOST}/generate/runs/{r['id']}" if (live and st == "succeeded") else None
        return NS(id=r["id"], project_id=WORLD.project.id, status=st, outputs=outs, error=None, billing=billing,
                  model=r["body"].get("model"), created_at=r["created"], ended_at=(r["end"] if ended else None),
                  web_url=web, request=NS(prompt=r["body"].get("prompt")))

    def get(self, rid, **_):
        r = WORLD.runs.get(rid)
        if r is None:
            raise StubError(404, "not_found", f"No run {rid}")
        return self._view(r)

    def cancel(self, rid, **_):
        r = WORLD.runs[rid]
        if self._status(r) in ("queued", "running"):
            r["cancelled"] = True
        return self._view(r)

    def output_bytes(self, rid, aid):
        return WORLD.blobs[aid], WORLD.assets[aid].mime_type, WORLD.assets[aid].name


class _Assets:
    def search(self, *, folder_id=None, label_id=None, favorite=None, q=None, type=None, sort=None, limit=None, **_):
        items = list(WORLD.assets.values())
        if folder_id:
            items = [a for a in items if folder_id in a.folders]
        if label_id:
            ids = {label_id} if isinstance(label_id, str) else set(label_id)
            items = [a for a in items if any(l.id in ids for l in a.labels)]
        if favorite:
            items = [a for a in items if a.favorite]
        if q:
            items = [a for a in items if all(wd.lower() in a.name.lower() for wd in q.split()[:8])]
        if type:
            items = [a for a in items if a.type == type]
        items.sort(key=lambda a: a.created_at, reverse=(sort != "oldest"))
        return _Page(items[: (limit or 20)])

    def get(self, aid, **_):
        a = WORLD.assets.get(aid)
        if a is None:
            raise StubError(404, "not_found", f"No asset {aid}, or this credential can't read it")
        return a

    def update(self, aid, body, **_):
        a = self.get(aid)
        if "favorite" in body:
            a.favorite = bool(body["favorite"])
        if "name" in body:
            a.name = body["name"]
        return a

    def blob(self, aid):
        return WORLD.blobs[aid]


class _Uploads:
    def upload(self, data: bytes, *, filename=None, folder_id=None, **_):
        w = WORLD
        sha = hashlib.sha256(data).hexdigest()
        existing = w.by_sha.get(sha)
        reused = existing is not None
        if reused:
            a = w.assets[existing]
        else:
            ext = (filename or "").lower().rsplit(".", 1)[-1]
            kind, mime = ("video", "video/mp4") if ext in ("mp4", "mov", "webm") else ("image", "image/png")
            a = w._add_asset((filename or "upload").rsplit(".", 1)[0], data, mime, kind)
        folder = None
        if folder_id:
            a.folders.add(folder_id)
            folder = NS(id=folder_id, filed=True, error=None)
        return NS(asset_id=a.id, status="ready", reused=reused, folder=folder, run_id=None)


class _Folders:
    def ensure_path(self, project_id, path, **_):
        if STUB_MODE == "test":
            raise StubError(403, "forbidden", "A test key can't create folders.")
        return WORLD._folder(path)

    def find_path(self, path):
        return WORLD.folder_by_path(path)

    def add_assets(self, folder_id, body, **_):
        for aid in body["assetIds"]:
            WORLD.assets[aid].folders.add(folder_id)
        return NS(changed=body["assetIds"], skipped=[])


class _Labels:
    def list(self, **_):
        return _Page(list(WORLD.labels.values()))

    def add_assets(self, label_id, body, **_):
        lab = next(l for l in WORLD.labels.values() if l.id == label_id)
        changed = []
        for aid in body["assetIds"]:
            a = WORLD.assets[aid]
            if not any(l.id == label_id for l in a.labels):
                a.labels.append(NS(id=lab.id, name=lab.name))
                changed.append(aid)
        return NS(changed=changed, skipped=[x for x in body["assetIds"] if x not in changed])


class _Async:
    """Wraps a sync stub resource so its methods are awaitable, keeping list() an async iterator."""

    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, name):
        fn = getattr(self._inner, name)
        if name in ("list", "search"):
            return fn

        async def call(*a, **k):
            await asyncio.sleep(0.05)
            return fn(*a, **k)
        return call


class _AsyncRuns(_Async):
    async def wait_for(self, rid, *, poll=5, on_update=None, **_):
        while True:
            r = self._inner.get(rid)
            if on_update:
                res = on_update(r)
                if asyncio.iscoroutine(res):
                    await res
            if r.status not in ("queued", "running"):
                return r
            await asyncio.sleep(min(poll, 1.0))


class StubSyncClient:
    def __init__(self, user: str = "default"):
        self.user = user
        self.models, self.runs, self.assets = _Models(), _Runs(), _Assets()
        self.uploads, self.folders, self.labels = _Uploads(), _Folders(), _Labels()

    def me(self):
        return _me(self.user)

    def close(self):
        pass


class StubAsyncClient:
    def __init__(self, user: str = "default"):
        s = StubSyncClient(user)
        self._sync = s
        self.models, self.runs, self.assets = _Async(s.models), _AsyncRuns(s.runs), _Async(s.assets)
        self.uploads, self.folders, self.labels = _Async(s.uploads), _Async(s.folders), _Async(s.labels)

    async def me(self):
        return _me(self._sync.user)

    async def aclose(self):
        pass


def _me(user="default"):
    test = STUB_MODE == "test"
    org = WORLD.org
    scopes = ["models:read", "runs:read", "runs:create", "runs:cancel", "uploads:create",
              "library:read", "library:organize", "account:read"]
    by_key = (WORLD.signins.get(user) or {}).get("kind") == "api_key"
    return NS(api_key=NS(id="key_stub", name="ComfyUI on the studio box (stub)", mode="test" if test else "live", scopes=scopes) if by_key else None,
              app=None if by_key else NS(client_id="client_stub", name="ZeroGen for ComfyUI" + (" (test)" if test else ""),
                                         mode="test" if test else "live", scopes=scopes),
              organization=org, organizations=[org, NS(id="org_stub_other", name="Northwind Commercials (stub)")],
              user=NS(id="usr_stub"), sandbox=NS(project_id=WORLD.project.id) if test else None)


# ------------------------------------------------------------------ device sign-in
class StubDeviceLogin:
    """Like ``zerogen.DeviceLogin``; the stub approves it by itself after a few seconds."""

    def __init__(self, user):
        self.user_code = "WDJB-MJHT"
        self.verification_uri = "https://signin.zerogen.example/device"
        self.verification_uri_complete = self.verification_uri + "?user_code=" + self.user_code
        self.expires_at = time.time() + 600
        self._user = user

    def wait(self):
        time.sleep(7)
        WORLD.signins[self._user] = {"at": time.time()}
