"""ZeroGen Load Asset, Find Assets, Save to Library and Organize: thin wrappers over one or two SDK
calls each, agreeing with the MCP tools (design section 3)."""
from __future__ import annotations

import json
import math
import os
import re
import time

import torch
from comfy_api.latest import InputImpl, io

from . import clients as C
from . import media
from . import runner as R
from .config import BACKEND, PACK_VERSION, cache_dir

ZEROGEN_ASSET = R.ZEROGEN_ASSET
_EXT = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "video/mp4": ".mp4", "video/quicktime": ".mov",
        "video/webm": ".webm", "audio/flac": ".flac", "audio/mpeg": ".mp3", "audio/wav": ".wav"}


def fill(template: str, **parts) -> str:
    """Resolves ``{shot}``-style parts, so one template works across shots (revision item 8)."""
    def sub(m):
        k = m.group(1)
        if k == "date":
            return time.strftime("%Y-%m-%d")
        v = parts.get(k)
        if v is None or v == "":
            raise ValueError(f"the path {template!r} needs a value for {{{k}}}")
        return str(v)
    out = re.sub(r"\{([a-z_]+)\}", sub, template or "")
    return "/".join(p.strip() for p in out.split("/") if p.strip())


async def _cached_file(client, asset) -> str:
    """Asset bytes never change, so the cache is keyed by ID and needs no invalidation."""
    ext = _EXT.get(asset.mime_type, os.path.splitext(asset.name)[1] or ".bin")
    path = os.path.join(cache_dir(), f"{BACKEND}-{asset.id}{ext}")
    if not os.path.isfile(path):
        tmp = path + ".partial"
        await R.watched(C.download_asset(client, asset.id, tmp))
        os.replace(tmp, path)
        return path
    return path


def _report(node_id, e: BaseException) -> None:
    """Shows why a node failed on the node itself; ComfyUI only says "Job failed"."""
    if isinstance(e, Exception):
        R.Progress(node_id).result({"headline": "Failed: nothing was changed", "lines": [str(e) if isinstance(e, ValueError) else C.describe_error(e)]})


def _labels(a) -> list[str]:
    return [l.name for l in (getattr(a, "labels", None) or [])]


# ------------------------------------------------------------------ Load Asset
class LoadAsset(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="ZeroGen_LoadAsset",
            display_name="ZeroGen Load Asset",
            category="ZeroGen",
            description="Loads a Library asset by ID, or the ZEROGEN_ASSET wired in, which wins.",
            inputs=[
                io.String.Input("asset_id", default="", tooltip="Filled by Pick from Library; ignored when an asset is wired in"),
                ZEROGEN_ASSET.Input("asset", optional=True),
            ],
            outputs=[io.Image.Output("image"), io.Mask.Output("mask"), io.Video.Output("video"),
                     ZEROGEN_ASSET.Output("asset"), io.String.Output("name"), io.String.Output("prompt")],
            hidden=[io.Hidden.unique_id],
        )

    @classmethod
    async def execute(cls, asset_id, asset=None):
        ids = R.handle_ids(asset) if asset is not None else [asset_id.strip()]
        if not ids or not ids[0]:
            raise ValueError("Pick an asset, or wire one in from ZeroGen Find Assets")
        e = await C.acquire()
        client = e["client"]
        try:
            images, masks, video, metas, hit = [], [], None, [], True
            for aid in ids:
                # Every execution checks access with ZeroGen, even when the bytes are cached: a
                # revoked credential or a trashed asset stops loading. The cache saves bytes, not permission.
                a = await R.watched(client.assets.get(aid))
                cached = os.path.isfile(os.path.join(cache_dir(), f"{BACKEND}-{a.id}{_EXT.get(a.mime_type, '')}"))
                hit = hit and cached
                path = await _cached_file(client, a)
                metas.append(a)
                if a.type == "image":
                    with open(path, "rb") as f:
                        img, mask = media.decode_image(f.read())
                    images.append(img)
                    masks.append(mask)
                elif a.type == "video" and video is None:
                    video = InputImpl.VideoFromFile(path)
            a0 = metas[0]
            image = R.stack_images(images) if images else torch.zeros((1, 64, 64, 3))
            mask = torch.cat([m for m in masks if m.shape == masks[0].shape], 0) if masks else torch.zeros((1, 64, 64))
            info = {"headline": f"{a0.name}" + (f" · {a0.width}×{a0.height}" if a0.width else "") + ("  ★" if a0.favorite else ""),
                    "lines": [", ".join(_labels(a0)) or "no labels",
                              ("Access checked with ZeroGen; bytes from the local cache" if hit else "Access checked; downloaded once into user/__zerogen/cache")
                              + (f" · {len(ids)} assets" if len(ids) > 1 else "")],
                    "web_url": getattr(a0, "web_url", None), "show_open": True}
            ui = {"zerogen": [info]}
            if images:
                ui["images"] = [media.preview_image(images[0])]
            handle = R.handle(a0.id, a0.name, a0.type, getattr(a0, "run_id", None))
            prompt = getattr(a0, "prompt", None) or ""
            return io.NodeOutput(image, mask, video, handle, a0.name, prompt, ui=ui)
        finally:
            await C.release(e)


# ------------------------------------------------------------------ Find Assets
class FindAssets(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="ZeroGen_FindAssets",
            display_name="ZeroGen Find Assets",
            category="ZeroGen",
            description="Searches the Library, such as \"the newest approved plate in {shot}/plates\". Re-runs downstream only when the result changes.",
            inputs=[
                io.String.Input("folder", default="{shot}/plates", tooltip="A folder path; {shot} comes from the shot input. Empty searches the whole project"),
                io.String.Input("shot", default="SH010"),
                io.String.Input("label", default="approved", tooltip="An organization label's name; empty for any"),
                io.Boolean.Input("favorites_only", default=False),
                io.Combo.Input("type", options=["image", "video", "audio", "any"], default="image"),
                io.String.Input("name_contains", default=""),
                io.Combo.Input("sort", options=["newest", "oldest"], default="newest"),
                io.Int.Input("count", default=4, min=1, max=50),
                io.Int.Input("pick", default=1, min=0, max=50, tooltip="Pick #N of the results; 0 keeps them all"),
                io.Combo.Input("output", options=["list", "batch"], default="list",
                               tooltip="list: downstream runs once per asset. batch: one handle holding them all"),
            ],
            outputs=[ZEROGEN_ASSET.Output("assets", is_output_list=True), io.String.Output("names", is_output_list=True)],
            hidden=[io.Hidden.unique_id, io.Hidden.prompt],
        )

    @classmethod
    async def _search(cls, client, folder, shot, label, favorites_only, type, name_contains, sort, count):
        project = await C.default_project(client)
        kw = {"project_id": project, "limit": count, "sort": sort}
        path = fill(folder, shot=shot) if folder.strip() else ""
        notes = []
        if path:
            f = await C.find_folder(client, project, path)
            if f is None:
                return [], [f"No folder {path} in this project"]
            kw["folder_id"] = f.id
        if label.strip():
            labels = await C.collect(client.labels.list(limit=100))
            lab = next((l for l in labels if l.name.lower() == label.strip().lower()), None)
            if lab is None:
                return [], [f"No label named {label!r} in this organization"]
            kw["label_id"] = lab.id
        if favorites_only:
            kw["favorite"] = True
        if type != "any":
            kw["type"] = type
        if len(name_contains.strip()) >= 2:
            kw["q"] = name_contains.strip()
        items = await C.collect(client.assets.search(**kw), count)
        return items, notes

    @classmethod
    async def fingerprint_inputs(cls, folder, shot, label, favorites_only, type, name_contains, sort, count, pick, output):
        """The resolved asset IDs (one search per queue), so downstream work re-runs only when the
        result changes. ComfyUI awaits an async fingerprint."""
        try:
            c = C.new_async(C.prompt_user())
            try:
                items, _ = await cls._search(c, folder, shot, label, favorites_only, type, name_contains, sort, count)
            finally:
                await c.aclose()
            return json.dumps([[a.id for a in items], pick, output])
        except Exception:  # noqa: BLE001
            return float("nan")

    @classmethod
    async def execute(cls, folder, shot, label, favorites_only, type, name_contains, sort, count, pick, output):
        uid = cls.hidden.unique_id
        e = await C.acquire()
        client = e["client"]
        try:
            items, notes = await R.watched(cls._search(client, folder, shot, label, favorites_only, type, name_contains, sort, count))
        finally:
            await C.release(e)
        where = fill(folder, shot=shot) if folder.strip() else "the project"
        names = [f"#{i + 1} {a.name}" + ("  ★" if a.favorite else "") for i, a in enumerate(items)]
        picked = items[pick - 1:pick] if pick else items
        if not picked:
            msg = notes[0] if notes else (f"Nothing at #{pick}: found {len(items)}" if items else f"Nothing in {where} matches")
            info = {"headline": f"Found nothing to pass on", "lines": [msg]}
            # An empty list crashes downstream nodes (probe check 8), so block cleanly instead.
            return io.NodeOutput([], [], ui={"zerogen": [info]}, block_execution=f"Find Assets: {msg}")
        handles = [R.handle(a.id, a.name, a.type, getattr(a, "run_id", None)) for a in picked]
        info = {"headline": f"Found {len(items)} in {where}" + (f" · picked #{pick}: {picked[0].name}" if pick else f" · passing all {len(picked)}"),
                "lines": [" · ".join(names[:6])]}
        if output == "batch":
            return io.NodeOutput([handles], [", ".join(a.name for a in picked)], ui={"zerogen": [info]})
        return io.NodeOutput(handles, [a.name for a in picked], ui={"zerogen": [info]})


# ------------------------------------------------------------------ Save to Library
_SECRET_NAMES = re.compile(r"(api_?key|token|secret|password|auth)", re.I)
_SECRET_VALUES = re.compile(r"\b(zg_[A-Za-z0-9_]{8,}|sk-[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_-]{20,}|r8_[A-Za-z0-9]{16,})")


def scrub(obj):
    """Drops credential-shaped widget values before a workflow is stored with the upload."""
    if isinstance(obj, dict):
        return {k: ("<removed>" if _SECRET_NAMES.search(str(k)) else scrub(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [scrub(v) for v in obj]
    if isinstance(obj, str):
        return _SECRET_VALUES.sub("<removed>", obj)
    return obj


def upstream_asset_ids(prompt, node_id) -> list[str]:
    """Library assets upstream of this node that are static in the prompt (Load Asset IDs)."""
    seen, out, todo = set(), [], [str(node_id)]
    while todo:
        nid = todo.pop()
        if nid in seen or nid not in (prompt or {}):
            continue
        seen.add(nid)
        n = prompt[nid]
        if n.get("class_type") == "ZeroGen_LoadAsset" and isinstance(n["inputs"].get("asset_id"), str) and n["inputs"]["asset_id"]:
            out.append(n["inputs"]["asset_id"])
        for v in n.get("inputs", {}).values():
            if isinstance(v, list) and len(v) == 2:
                todo.append(str(v[0]))
    return out


class SaveToLibrary(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="ZeroGen_SaveToLibrary",
            display_name="ZeroGen Save to Library",
            category="ZeroGen",
            description="Uploads a local result into the shared Library at a folder path, with what it was made from.",
            inputs=[
                io.Video.Input("video", optional=True),
                io.Image.Input("image", optional=True),
                io.String.Input("path", default="{shot}/anim", tooltip="Folder path, created as needed; {shot} comes from the shot input"),
                io.String.Input("shot", default="SH010"),
                io.String.Input("name", default="{shot}_anim", tooltip="File name; a version number is added"),
                ZEROGEN_ASSET.Input("sources", optional=True, tooltip="Wire a run node's assets to declare what this was made from"),
            ],
            outputs=[ZEROGEN_ASSET.Output("asset")],
            hidden=[io.Hidden.unique_id, io.Hidden.prompt, io.Hidden.extra_pnginfo],
            is_output_node=True,
            not_idempotent=True,
        )

    @classmethod
    async def execute(cls, path, shot, name, video=None, image=None, sources=None):
        if video is None and image is None:
            raise ValueError("Wire a VIDEO or an IMAGE to save")
        uid = cls.hidden.unique_id
        prog = R.Progress(uid)
        folder_path = fill(path, shot=shot)
        stem = fill(name, shot=shot).replace("/", "_")
        if video is not None:
            data, ext = media.video_bytes(video)
            preview = media.preview_file(_write_temp(data, ext))
        else:
            data, ext = media.image_to_png(image), ".png"
            preview = media.preview_image(image)
        e = await C.acquire()
        client = e["client"]
        notes = []
        try:
            prog.say("ZeroGen: saving to the Library…")
            project = await R.watched(C.default_project(client))
            folder = await R.watched(C.find_folder(client, project, folder_path))
            if folder is None:
                try:
                    folder = await R.watched(client.folders.ensure_path(project, folder_path))
                except C.ERRORS as x:
                    notes.append(f"Couldn't create {folder_path} ({C.describe_error(x)}); saved without a folder")
            where_kw = {"folder_id": folder.id} if folder is not None else {}
            existing = await R.watched(C.collect(client.assets.search(project_id=project, q=stem, limit=50, **where_kw), 50))
            nums = [int(m.group(1)) for a in existing for m in [re.search(rf"{re.escape(stem)}_v(\d+)", a.name)] if m]
            filename = f"{stem}_v{(max(nums) + 1) if nums else 1:03d}{ext}"
            src_ids = list(dict.fromkeys(R.handle_ids(sources) + upstream_asset_ids(cls.hidden.prompt, uid)))[:32]
            declaration = {"tool": {"name": "comfyui", "version": _comfy_version(),
                                    "integration": {"name": "zerogen-comfy-nodes", "version": PACK_VERSION}}}
            if src_ids:
                declaration["sources"] = [{"asset": s} for s in src_ids]
            wf = (cls.hidden.extra_pnginfo or {}).get("workflow") if isinstance(cls.hidden.extra_pnginfo, dict) else None
            if wf and len(json.dumps(wf)) < 256 * 1024:
                declaration["workflow"] = scrub(wf)
            kw = {"filename": filename, "project_id": project}
            if folder is not None:
                kw["folder_id"] = folder.id
            try:
                up = await R.watched(client.uploads.upload(data, declaration=declaration, **kw) if BACKEND == "staging"
                                     else client.uploads.upload(data, **kw))
            except C.ERRORS as x:
                if BACKEND != "staging" or getattr(x, "status", 500) >= 500:
                    raise
                notes.append(f"Declaration refused ({C.describe_error(x)}); saved without it")
                up = await R.watched(client.uploads.upload(data, **kw))
            asset = await R.watched(client.assets.get(up.asset_id))
            # A new upload takes the name asked for (ZeroGen drops the extension); a reused asset keeps
            # its own. Comparing timestamps instead broke on clock skew between here and the API.
            reused = asset.origin != "upload" or asset.name not in (filename, filename.rsplit(".", 1)[0])
            filed = getattr(getattr(up, "folder", None), "filed", None)
            where = f"{folder_path}" if folder is not None and filed is not False else "the project, no folder"
            head = f"Saved to {where}: {asset.name}"
            lines = []
            if reused:
                lines.append("Same bytes as an asset already in the project, so ZeroGen reused it rather than storing a copy"
                             + (f", and filed it into {folder_path}" if folder is not None and filed is not False else ""))
            else:
                lines.append(f"New asset {asset.id} · uploaded with SHA-256 dedupe")
            if getattr(up, "declaration_recorded", False):
                lines.append(f"Declared: made in ComfyUI from {len(src_ids)} Library asset{'s' if len(src_ids) != 1 else ''}, workflow stored with it")
            lines += notes
            info = {"headline": head, "lines": lines, "web_url": getattr(asset, "web_url", None), "show_open": True}
            prog.say("ZeroGen: " + head)
            ui = {"zerogen": [info], "images": [preview]}
            if video is not None:
                ui["animated"] = (True,)
            return io.NodeOutput(R.handle(asset.id, asset.name, asset.type, getattr(asset, "run_id", None)), ui=ui)
        finally:
            await C.release(e)


def _write_temp(data: bytes, ext: str) -> str:
    path, _ = media.temp_file(ext)
    with open(path, "wb") as f:
        f.write(data)
    return path


def _comfy_version() -> str:
    try:
        import comfyui_version
        return comfyui_version.__version__
    except Exception:  # noqa: BLE001
        return "unknown"


# ------------------------------------------------------------------ Organize
class Organize(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="ZeroGen_Organize",
            display_name="ZeroGen Organize",
            category="ZeroGen",
            description="Labels, favorites or files the assets it's handed. Never creates a label: owners and admins do, in ZeroGen.",
            inputs=[
                ZEROGEN_ASSET.Input("assets"),
                io.String.Input("add_label", default="needs-review"),
                io.Combo.Input("favorite", options=["leave as is", "favorite", "unfavorite"], default="leave as is"),
                io.String.Input("also_file_into", default="", tooltip="A folder path to add the assets to; empty to skip"),
            ],
            outputs=[ZEROGEN_ASSET.Output("assets")],
            hidden=[io.Hidden.unique_id],
            is_output_node=True,
        )

    @classmethod
    async def execute(cls, assets, add_label, favorite, also_file_into):
        ids = R.handle_ids(assets)
        if not ids:
            raise ValueError("No assets to organize")
        e = await C.acquire()
        client = e["client"]
        lines = []
        try:
            return await cls._organize(client, ids, assets, add_label, favorite, also_file_into, lines)
        except BaseException as x:
            _report(cls.hidden.unique_id, x)
            raise
        finally:
            await C.release(e)

    @classmethod
    async def _organize(cls, client, ids, assets, add_label, favorite, also_file_into, lines):
        if True:
            if add_label.strip():
                labels = await R.watched(C.collect(client.labels.list(limit=100)))
                lab = next((l for l in labels if l.name.lower() == add_label.strip().lower()), None)
                if lab is None:
                    raise ValueError(f"There's no label named {add_label!r}. Owners and admins create labels in ZeroGen; "
                                     "Organize only assigns existing ones.")
                res = await R.watched(client.labels.add_assets(lab.id, {"assetIds": ids}))
                changed = len(getattr(res, "changed", None) or ids)
                lines.append(f"Label {lab.name}: added to {changed} asset{'s' if changed != 1 else ''}" +
                             ("" if changed == len(ids) else f", {len(ids) - changed} already had it"))
            if favorite != "leave as is":
                for aid in ids:
                    await R.watched(client.assets.update(aid, {"favorite": favorite == "favorite"}))
                lines.append(f"{'Favorited' if favorite == 'favorite' else 'Unfavorited'} {len(ids)} for the whole organization")
            if also_file_into.strip():
                project = await C.default_project(client)
                f = await C.find_folder(client, project, also_file_into.strip()) or await client.folders.ensure_path(project, also_file_into.strip())
                await R.watched(client.folders.add_assets(f.id, {"assetIds": ids}))
                lines.append(f"Filed into {also_file_into.strip()}")
            a = await R.watched(client.assets.get(ids[0]))
            info = {"headline": f"{a.name}: " + (", ".join(_labels(a)) or "no labels") + ("  ★" if a.favorite else ""),
                    "lines": lines, "web_url": getattr(a, "web_url", None), "show_open": True}
            return io.NodeOutput(assets, ui={"zerogen": [info]})


LIBRARY_NODES = [FindAssets, LoadAsset, SaveToLibrary, Organize]
