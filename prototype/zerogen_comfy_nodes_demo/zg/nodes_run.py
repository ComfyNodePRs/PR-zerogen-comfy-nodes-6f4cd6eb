"""ZeroGen Image, ZeroGen Video and ZeroGen Collect."""
from __future__ import annotations

import json
import time

from comfy_api.latest import io

from . import body as B
from . import clients as C
from . import journal
from . import runner as R
from .config import BACKEND, DEFAULT_CAP_USD, JOURNAL_BACKEND, usd

DEFAULT_IMAGE_MODEL = "bytedance/seedream-5-flash/generate"
DEFAULT_VIDEO_MODEL = "bytedance/seedance-2.0-mini/image-to-video"
ASPECTS = [B.DEFAULT, "16:9", "9:16", "1:1", "4:3", "3:4", "21:9"]
RESOLUTIONS = [B.DEFAULT, "480p", "720p", "1080p"]
MODES = ["blocking", R.SUBMIT]

_COMMON_TIPS = {
    "model_id": "A ZeroGen model ID. Use Pick model to search the catalog. Kept as text, so a saved workflow keeps "
                "its model even after the catalog changes; a retired model fails only when run.",
    "settings": "JSON for the model's other settings, such as {\"parameters\": {\"cfg\": 0.5}}. The server validates the whole request.",
    "variation": "Each queue makes a new take (control after generate: increment). The same variation reuses the "
                 "journal's earlier result instead of paying again. Where the model takes a seed, this is the seed.",
    "mode": "blocking waits for the result. submit and continue starts the run and lets ComfyUI's queue move on; "
            "collect the result with ZeroGen Collect on a later queue.",
}


def _validate_model(model_id):
    # A STRING, not a remote combo: the frontend replaced unlisted saved values on load (probe
    # finding 1). Check only the shape here; the catalog is checked when the run is created.
    if not isinstance(model_id, str) or model_id.count("/") < 2 or " " in model_id.strip():
        return f"model_id {model_id!r} doesn't look like maker/model/operation"
    return True


class RunImage(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="ZeroGen_RunImage",
            display_name="ZeroGen Image",
            category="ZeroGen",
            description="Runs a ZeroGen image model. Outputs land in the shared Library either way.",
            inputs=[
                io.String.Input("model_id", default=DEFAULT_IMAGE_MODEL, tooltip=_COMMON_TIPS["model_id"]),
                io.String.Input("prompt", default="", multiline=True),
                io.MultiType.Input(io.Image.Input("reference", optional=True), types=[R.ZEROGEN_ASSET], optional=True,
                                   tooltip="Local IMAGE (uploaded with SHA-256 dedupe) or a ZEROGEN_ASSET by reference"),
                io.Combo.Input("aspect_ratio", options=ASPECTS, default=B.DEFAULT),
                io.String.Input("settings", default="{}", tooltip=_COMMON_TIPS["settings"]),
                io.Int.Input("variation", default=0, min=0, max=2**31 - 1,
                             control_after_generate=io.ControlAfterGenerate.increment, tooltip=_COMMON_TIPS["variation"]),
                io.Float.Input("max_cost_usd", default=DEFAULT_CAP_USD["image"], min=0.01, max=1000.0, step=0.01, round=0.01,
                               tooltip="Sent as maxCostMicroUsd: a quote over it is refused and nothing is spent"),
                io.Combo.Input("mode", options=MODES, default="blocking", tooltip=_COMMON_TIPS["mode"]),
            ],
            outputs=[io.Image.Output("image"), R.ZEROGEN_ASSET.Output("assets"), io.String.Output("run_info")],
            hidden=[io.Hidden.unique_id, io.Hidden.prompt, io.Hidden.extra_pnginfo],
            is_output_node=True,
            not_idempotent=True,
        )

    @classmethod
    def validate_inputs(cls, model_id):
        return _validate_model(model_id)

    @classmethod
    async def execute(cls, model_id, prompt, aspect_ratio, settings, variation, max_cost_usd, mode, reference=None):
        return await R.run_node(cls, "image", model_id=model_id, prompt=prompt, frame=reference, frame_role="reference",
                                duration=None, aspect_ratio=aspect_ratio, resolution=None, settings=settings,
                                variation=variation, max_cost_usd=max_cost_usd, mode=mode)


class RunVideo(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="ZeroGen_RunVideo",
            display_name="ZeroGen Video",
            category="ZeroGen",
            description="Runs a ZeroGen video model. Outputs land in the shared Library either way.",
            inputs=[
                io.String.Input("model_id", default=DEFAULT_VIDEO_MODEL, tooltip=_COMMON_TIPS["model_id"]),
                io.String.Input("prompt", default="", multiline=True),
                io.MultiType.Input(io.Image.Input("start_frame", optional=True), types=[R.ZEROGEN_ASSET], optional=True,
                                   tooltip="Local IMAGE (uploaded with SHA-256 dedupe) or a ZEROGEN_ASSET by reference"),
                io.Int.Input("duration", default=5, min=1, max=20, tooltip="Seconds. Wireable; checked again before spending"),
                io.Combo.Input("aspect_ratio", options=ASPECTS, default=B.DEFAULT,
                               tooltip="model default sends nothing: image-to-video models take the frame's"),
                io.Combo.Input("resolution", options=RESOLUTIONS, default=B.DEFAULT),
                io.String.Input("settings", default="{}", tooltip=_COMMON_TIPS["settings"]),
                io.Int.Input("variation", default=0, min=0, max=2**31 - 1,
                             control_after_generate=io.ControlAfterGenerate.increment, tooltip=_COMMON_TIPS["variation"]),
                io.Float.Input("max_cost_usd", default=DEFAULT_CAP_USD["video"], min=0.01, max=1000.0, step=0.01, round=0.01,
                               tooltip="Sent as maxCostMicroUsd: a quote over it is refused and nothing is spent"),
                io.Combo.Input("mode", options=MODES, default="blocking", tooltip=_COMMON_TIPS["mode"]),
            ],
            outputs=[io.Video.Output("video"), R.ZEROGEN_ASSET.Output("assets"), io.String.Output("run_info")],
            hidden=[io.Hidden.unique_id, io.Hidden.prompt, io.Hidden.extra_pnginfo],
            is_output_node=True,
            not_idempotent=True,
        )

    @classmethod
    def validate_inputs(cls, model_id):
        return _validate_model(model_id)

    @classmethod
    async def execute(cls, model_id, prompt, duration, aspect_ratio, resolution, settings, variation, max_cost_usd, mode,
                      start_frame=None):
        return await R.run_node(cls, "video", model_id=model_id, prompt=prompt, frame=start_frame, frame_role="start-frame",
                                duration=duration, aspect_ratio=aspect_ratio, resolution=resolution, settings=settings,
                                variation=variation, max_cost_usd=max_cost_usd, mode=mode)


class Collect(io.ComfyNode):
    """Reads runs submitted from this workflow out of the journal, not from a wire: a wire from a
    Submit node would start a new run on every queue (probe finding 2)."""

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="ZeroGen_Collect",
            display_name="ZeroGen Collect",
            category="ZeroGen",
            description="Collects runs that run nodes submitted in submit-and-continue mode, on a later queue.",
            inputs=[
                io.Combo.Input("from_workflow", options=["this workflow", "any workflow"], default="this workflow"),
                io.Int.Input("pick", default=0, min=0, max=100, tooltip="0 collects every ready run; N only the Nth newest"),
            ],
            outputs=[io.Video.Output("video", is_output_list=True), io.Image.Output("images"),
                     R.ZEROGEN_ASSET.Output("assets"), io.String.Output("report")],
            hidden=[io.Hidden.unique_id, io.Hidden.prompt, io.Hidden.extra_pnginfo],
            is_output_node=True,
        )

    @classmethod
    def fingerprint_inputs(cls, from_workflow, pick):
        # Re-run on every queue while anything submitted is uncollected; stable once all are.
        pending = journal.submitted(None, JOURNAL_BACKEND)
        return float("nan") if pending else f"done:{from_workflow}:{pick}"

    @classmethod
    async def execute(cls, from_workflow, pick):
        uid = cls.hidden.unique_id
        wf = R.workflow_id(cls.hidden.extra_pnginfo) if from_workflow == "this workflow" else None
        subs = sorted(journal.submitted(wf, JOURNAL_BACKEND), key=lambda s: s["submitted"], reverse=True)
        again = False
        if not subs:
            subs, again = journal.last_collected(wf, JOURNAL_BACKEND), True
        if pick:
            subs = subs[pick - 1:pick]
        prog = R.Progress(uid)
        if not subs:
            info = {"headline": "Nothing to collect", "lines": ["No submitted runs are waiting in the journal for this workflow."]}
            prog.say("ZeroGen: nothing to collect")
            return io.NodeOutput([], None, [], "[]", ui={"zerogen": [info]},
                                 block_execution="Nothing to collect" if R.has_downstream(cls.hidden.prompt, uid) else None)
        e = await C.acquire()
        client = e["client"]
        try:
            runs = [await R.watched(client.runs.get(s["run_id"])) for s in subs]
            for r in runs:
                journal.mark_run(r.id, r.status)
                if R.spend.ENABLED:
                    R.spend.note(r)
            pending = [r for r in runs if r.status in ("queued", "running")]
            ready = [r for r in runs if r.status not in ("queued", "running")]
            if pending:
                # A plain message, not an error: ComfyUI shows a blocked node as ExecutionBlocked,
                # so block only when something downstream is wired.
                now = time.time()
                lines = [f"{r.id}: {r.status}, {int(now - next(s['submitted'] for s in subs if s['run_id'] == r.id))} s since submit" for r in pending]
                info = {"headline": f"Still running: {len(pending)} of {len(runs)} run{'s' if len(runs) != 1 else ''}. Queue again to collect.",
                        "lines": lines}
                prog.say(f"ZeroGen: still running ({len(pending)} of {len(runs)}). Queue again to collect.")
                blocked = "Still running in ZeroGen; queue again to collect" if R.has_downstream(cls.hidden.prompt, uid) else None
                return io.NodeOutput([], None, [], json.dumps(lines), ui={"zerogen": [info]}, block_execution=blocked)
            videos, images, handles, previews, lines = [], [], [], [], []
            for r in ready:
                sub = next(s for s in subs if s["run_id"] == r.id)
                try:
                    hs, pv, vs, ims, notes = await R.fetch_outputs(client, r, sub["capability"])
                except RuntimeError as x:
                    lines.append(str(x))
                    continue
                videos += vs
                images += ims
                handles += hs
                previews += pv
                head, _ = R.billing_lines(r, False)
                lines.append(f"{r.id} {r.status} · {head}")
            journal.mark_collected([r.id for r in ready])
            info = {"headline": ("Already collected: " if again else "Collected ") + f"{len(handles)} output{'s' if len(handles) != 1 else ''} from {len(ready)} run{'s' if len(ready) != 1 else ''}",
                    "lines": lines, "show_open": True,
                    "web_url": next((getattr(r, "web_url", None) for r in ready if getattr(r, "web_url", None)), None)}
            prog.say("ZeroGen: " + info["headline"])
            ui = {"zerogen": [info]}
            if previews:
                ui["images"] = previews
                if videos:
                    ui["animated"] = (True,)
            return io.NodeOutput(videos, R.stack_images(images) if images else None, handles, json.dumps(lines), ui=ui)
        finally:
            await C.release(e)


RUN_NODES = [RunImage, RunVideo, Collect]
