"""What the Image and Video run nodes share: inputs, the journal, create with a cap, the cancellable
wait, progress text and outputs (design section 5, with the probe's changes)."""
from __future__ import annotations

import asyncio
import json
import time
import uuid

import torch
import comfy.model_management as mm
from comfy_api.latest import InputImpl, io
from server import PromptServer

from . import body as B
from . import clients as C
from . import journal
from . import media
from .config import BACKEND, BUDGET_USD, JOURNAL_BACKEND, MAX_QUOTE_USD, usd
from . import spend

ZEROGEN_ASSET = io.Custom("ZEROGEN_ASSET")
SUBMIT = "submit and continue"
INTERRUPTS = (asyncio.CancelledError, mm.InterruptProcessingException)


def handle(asset_id: str, name: str = "", kind: str = "", run_id: str | None = None) -> dict:
    """A ``ZEROGEN_ASSET`` value: an asset by reference, never its bytes."""
    return {"id": asset_id, "name": name, "type": kind, "run_id": run_id}


def handle_ids(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, dict):
        return [value["id"]]
    if isinstance(value, str):
        return [value]
    return [i for v in value for i in handle_ids(v)]


# ------------------------------------------------------------------ interrupts
async def watched(aw, poll: float = 0.25):
    """Awaits ``aw`` while checking ComfyUI's interrupt flag, so Cancel stops any SDK call at once,
    including a create sleeping on a 429 inside the SDK (probe finding 4)."""
    task = asyncio.ensure_future(aw)
    try:
        while not task.done():
            if mm.processing_interrupted():
                task.cancel()
                mm.throw_exception_if_processing_interrupted()  # resets the flag and raises
            await asyncio.wait({task}, timeout=poll)
        return task.result()
    except BaseException:
        if not task.done():
            task.cancel()
        raise


# ------------------------------------------------------------------ progress text on the node
class Progress:
    def __init__(self, node_id: str):
        self.node_id = node_id
        self.t0 = time.time()
        self.status = "starting"
        self.detail = ""
        self.extra = ""
        self._task = None

    def say(self, text: str) -> None:
        PromptServer.instance.send_progress_text(text, self.node_id)

    def result(self, info: dict) -> None:
        """Shows a result on the node when it ends without a UI output (Cancel, a refusal)."""
        PromptServer.instance.send_sync("zerogen.node", {"node": str(self.node_id), "info": info})

    def line(self) -> str:
        s = int(time.time() - self.t0)
        parts = [f"ZeroGen: {self.status}", f"{s // 60}:{s % 60:02d}"]
        if self.detail:
            parts.append(self.detail)
        if self.extra:
            parts.append(self.extra)
        return " · ".join(parts)

    def start_ticker(self) -> None:
        async def tick():
            while True:
                self.say(self.line())
                await asyncio.sleep(1.0)
        self._task = asyncio.ensure_future(tick())

    def stop(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None


# ------------------------------------------------------------------ the graph
def workflow_id(extra_pnginfo) -> str:
    wf = (extra_pnginfo or {}).get("workflow") if isinstance(extra_pnginfo, dict) else None
    if isinstance(wf, dict) and wf.get("id"):
        return str(wf["id"])
    meta = C.prompt_extra_data().get("workflow_metadata") or {}
    return str(meta.get("workflow_id") or "headless")


def has_downstream(prompt, node_id) -> bool:
    for n in (prompt or {}).values():
        for v in (n.get("inputs") or {}).values():
            if isinstance(v, list) and len(v) == 2 and str(v[0]) == str(node_id):
                return True
    return False


# ------------------------------------------------------------------ model seeds
_SEEDS: dict[str, bool] = {}


async def takes_seed(client, model: str) -> bool:
    """Whether the model's request schema lists ``parameters.seed`` (gap 13): then ``variation``
    sets the seed, so a re-roll is a new seed rather than a new random draw."""
    if BACKEND == "stub":
        return False
    if model not in _SEEDS:
        try:
            detail = await client.models.get(model)
            props = (detail.request_schema.get("properties") or {}).get("parameters", {}).get("properties", {})
            _SEEDS[model] = "seed" in props
        except Exception:  # noqa: BLE001  the run still validates server-side
            _SEEDS[model] = False
    return _SEEDS[model]


# ------------------------------------------------------------------ create, wait, cancel
async def create(client, body: dict, idem: str, prog: Progress):
    """Creates with ``max_retries=0`` and waits out a 429 here, cancellably, as 'waiting for a run
    slot', instead of inside the SDK where an interrupt can't reach it."""
    for attempt in range(40):
        try:
            return await watched(client.runs.create(body, idempotency_key=idem, max_retries=0))
        except C.ERRORS as e:
            if getattr(e, "status", None) == 429:
                wait_s = float((getattr(e, "headers", {}) or {}).get("retry-after") or 5)
                prog.status, prog.detail = "waiting for a run slot", f"the organization is at its run cap; retrying in {int(wait_s)} s"
                await watched(asyncio.sleep(min(wait_s, 60)))
                continue
            if getattr(e, "code", "") == "cost_limit_exceeded":
                d = getattr(e, "details", None) or {}
                raise ValueError(f"The quote, {usd(d.get('quotedMicroUsd'))}, is over this node's max_cost_usd, "
                                 f"{usd(d.get('maxCostMicroUsd'))}. Nothing ran and nothing was charged.") from None
            raise
    raise RuntimeError("Still no run slot after 40 tries; queue again later")


async def cancel_quietly(client, run_id: str, prog: Progress) -> str | None:
    try:
        run = await asyncio.wait_for(client.runs.cancel(run_id), timeout=15)
        journal.mark_run(run_id, run.status)
        if spend.ENABLED:
            spend.note(run)
        return run.status
    except BaseException as e:  # noqa: BLE001  report, don't mask the interrupt
        prog.say(f"ZeroGen: couldn't cancel {run_id}: {C.describe_error(e)}")
        return None


def billing_lines(run, reused: bool) -> tuple[str, list[str]]:
    b = run.billing
    quoted = getattr(b, "quoted_micro_usd", None)
    if b.mode == "test":
        head = "Test run: no charge" + (f" (quote {usd(quoted)})" if quoted is not None else "")
    elif b.state == "charged":
        head = f"Charged {usd(b.charged_micro_usd)} (quote {usd(quoted)})"
    elif b.state == "held":
        head = f"Held {usd(b.held_micro_usd)}; a hold is not a charge"
    elif b.state == "released":
        head = f"Released: nothing charged (quote {usd(quoted)})"
    else:
        head = f"Billing: {b.state or 'not admitted'}"
    if b.mode == "byok":
        head += " · your provider key"
    lines = []
    if reused:
        lines.append("Reused the take in the journal (same request and variation): no new run, nothing spent.")
    return head, lines


async def wait(client, run_id: str, prog: Progress, quoted: int | None, test: bool):
    prog.extra = ("test: no charge" if test else f"quote {usd(quoted)}") if quoted is not None else ""

    def on_update(r):
        done = sum(1 for o in r.outputs if o.status == "succeeded")
        prog.status = {"queued": "queued", "running": "running"}.get(r.status, r.status)
        prog.detail = f"{done} of {len(r.outputs)} outputs ready"
        if getattr(r.billing, "held_micro_usd", None) and not test:
            prog.extra = f"held {usd(r.billing.held_micro_usd)}"
        journal.mark_run(r.id, r.status)

    return await watched(client.runs.wait_for(run_id, poll=5, on_update=on_update, max_retries=2))


# ------------------------------------------------------------------ outputs
async def fetch_outputs(client, run, capability: str):
    ok = [o for o in run.outputs if o.status == "succeeded" and o.asset]
    failed = [o for o in run.outputs if o.status in ("failed", "cancelled")]
    if not ok:
        err = getattr(run, "error", None)
        codes = ", ".join(f"{o.error.code}" for o in failed if getattr(o, "error", None)) or (err.code if err else run.status)
        raise RuntimeError(f"ZeroGen run {run.id} {run.status}: {codes}")
    handles, previews, videos, images = [], [], [], []
    for o in ok:
        a = o.asset
        handles.append(handle(a.id, "", "video" if capability == "video" else "image", run.id))
        if capability == "video":
            path, _ = media.temp_file(".mp4")
            await watched(C.download_output(client, run.id, a.id, path))
            videos.append(InputImpl.VideoFromFile(path))
            previews.append(media.preview_file(path))
        else:
            path, _ = media.temp_file(".png")
            await watched(C.download_output(client, run.id, a.id, path))
            with open(path, "rb") as f:
                img, _mask = media.decode_image(f.read())
            images.append(img)
            previews.append(media.preview_file(path))
    notes = [f"Output {o.index + 1} {o.status}: {o.error.code}" for o in failed if getattr(o, "error", None)]
    return handles, previews, videos, images, notes


def stack_images(images: list) -> torch.Tensor:
    if not images:
        return torch.zeros((1, 64, 64, 3))
    h, w = images[0].shape[1:3]
    same = [i for i in images if i.shape[1:3] == (h, w)]
    return torch.cat(same, dim=0)


def ui_for(capability: str, previews: list, info: dict) -> dict:
    ui = {"zerogen": [info]}
    if previews:
        ui["images"] = previews
        if capability == "video":
            ui["animated"] = (True,)
    return ui


# ------------------------------------------------------------------ the node body
async def run_node(cls, capability: str, *, model_id, prompt, frame, frame_role, duration, aspect_ratio, resolution,
                   settings, variation, max_cost_usd, mode):
    uid = cls.hidden.unique_id
    B.check_wired(capability, duration, aspect_ratio, resolution)
    if not isinstance(max_cost_usd, (int, float)) or max_cost_usd <= 0:
        raise ValueError("max_cost_usd must be more than 0: every ZeroGen run is sent with a cap")
    prog = Progress(uid)
    e = await C.acquire()
    client = e["client"]
    run_id, ended = None, False
    prog.start_ticker()
    try:
        me = await watched(client.me())
        test = ((getattr(me, "app", None) or getattr(me, "api_key", None)).mode == "test")
        inputs, input_refs = [], {}
        if frame is not None:
            ids = handle_ids(frame) if not isinstance(frame, torch.Tensor) else []
            if ids:
                aid = ids[0]
            else:
                prog.status, prog.detail = "uploading", f"{frame_role} (SHA-256 dedupe)"
                data = media.image_to_png(frame)
                up = await watched(client.uploads.upload(data, filename=f"comfyui-input-{media.sha256(data)[:12]}.png"))
                aid = up.asset_id
            inputs.append({"role": frame_role, "asset": aid})
            input_refs[frame_role] = aid
        seed = variation if await takes_seed(client, model_id) else None
        body = B.build(capability, model_id, prompt, duration=duration, aspect_ratio=aspect_ratio,
                       resolution=resolution, settings=settings, inputs=inputs, seed=seed)
        jkey = B.request_hash(JOURNAL_BACKEND, body, variation)
        entry = journal.get(jkey)
        reused, quoted = False, None
        if entry and entry.get("status") in ("succeeded", "partial") and entry.get("run_id"):
            run = await watched(client.runs.get(entry["run_id"]))
            run_id, ended, reused = run.id, True, True
        elif entry and entry.get("run_id") and entry.get("status") not in ("failed", "cancelled", "refused"):
            run_id = entry["run_id"]
            prog.status, prog.detail = "resuming", f"{run_id} from the journal"
        else:
            idem = entry["idempotency_key"] if (entry and entry.get("status") == "creating" and not entry.get("run_id")) else str(uuid.uuid4())
            journal.put(jkey, idempotency_key=idem, status="creating", run_id=None, model=model_id, backend=JOURNAL_BACKEND)
            cap_micro = int(round(max_cost_usd * 1_000_000))
            quoted_now = None
            try:
                if spend.ENABLED:
                    # Quote before every live run, and admit it only within the walkthrough's budget.
                    prog.status, prog.detail = "quoting", ""
                    quoted_now = (await watched(client.runs.quote(body))).billing.quoted_micro_usd
                    cap_micro = spend.admit(quoted_now, cap_micro)
                prog.status, prog.detail = "creating", f"cap {usd(cap_micro)}"
                run = await create(client, {**body, "maxCostMicroUsd": cap_micro}, idem, prog)
            except C.ERRORS + (ValueError,) as x:
                journal.put(jkey, status="refused", error=C.describe_error(x))
                prog.result({"headline": "Refused: nothing ran, nothing was charged", "lines": [str(x) if isinstance(x, ValueError) else C.describe_error(x)]})
                raise
            run_id = run.id
            quoted = getattr(run.billing, "quoted_micro_usd", None) or quoted_now
            journal.put(jkey, run_id=run.id, status=run.status, quoted=quoted)
            if spend.ENABLED:
                spend.note(run, quoted=quoted_now, model=model_id)
        if mode == SUBMIT and not reused:
            wf = workflow_id(cls.hidden.extra_pnginfo)
            journal.submit(workflow_id=wf, node_id=str(uid), run_id=run_id, capability=capability, backend=JOURNAL_BACKEND,
                           model=model_id, prompt=(prompt or "")[:120], status="submitted")
            prog.stop()
            prog.say(f"ZeroGen: submitted {run_id}; ComfyUI's queue moves on. Collect it with ZeroGen Collect on a later queue.")
            info = {"headline": f"Submitted {run_id}", "lines": [
                "Running in ZeroGen while ComfyUI's queue moves on.",
                "ZeroGen Collect picks it up from the journal on a later queue."], "inputs": input_refs, "run_id": run_id}
            blocked = "Submitted to ZeroGen; collect the result with ZeroGen Collect" if has_downstream(cls.hidden.prompt, uid) else None
            empty = (None, [], json.dumps({"run_id": run_id, "status": "submitted"}))
            return io.NodeOutput(*empty, ui={"zerogen": [info], "text": [f"submitted {run_id}"]}, block_execution=blocked)
        if not reused:
            run = await wait(client, run_id, prog, quoted, test)
            ended = True
            journal.mark_run(run.id, run.status)
            if spend.ENABLED:
                spend.note(run)
        prog.status, prog.detail = "downloading", "outputs"
        try:
            handles, previews, videos, images, notes = await fetch_outputs(client, run, capability)
        except RuntimeError:
            # A fully failed run: say why on the node, with what it cost, then fail the node.
            prog.stop()
            head, _ = billing_lines(run, False)
            errs = [f"{o.error.code}: {o.error.message}" for o in run.outputs if getattr(o, "error", None)]
            if not errs and getattr(run, "error", None):
                errs = [f"{run.error.code}: {run.error.message}"]
            prog.result({"headline": f"Failed in ZeroGen ({run.status}) · {head}", "lines": [*errs[:2], f"run {run.id}"]
                         + ([spend.line()] if spend.line() else [])})
            raise
        prog.stop()
        head, lines = billing_lines(run, reused)
        s = int(time.time() - prog.t0)
        lines = [f"{run.status} · {run_id} · {s // 60}:{s % 60:02d}", *lines, *notes]
        if spend.line():
            lines.append(spend.line())
        prog.say(f"ZeroGen: {run.status} · {head}")
        info = {"headline": head, "lines": lines, "web_url": getattr(run, "web_url", None), "show_open": True,
                "inputs": input_refs, "run_id": run.id}
        run_info = json.dumps({"run_id": run.id, "status": run.status, "assets": [h["id"] for h in handles],
                               "billing": {"mode": run.billing.mode, "state": run.billing.state,
                                           "charged_micro_usd": run.billing.charged_micro_usd}, "reused": reused})
        first = videos[0] if capability == "video" else stack_images(images)
        return io.NodeOutput(first, handles, run_info, ui=ui_for(capability, previews, info))
    except BaseException as x:
        if isinstance(x, INTERRUPTS) and run_id and not ended:
            prog.stop()
            status = await asyncio.shield(cancel_quietly(client, run_id, prog))
            if status:
                s = int(time.time() - prog.t0)
                prog.result({"headline": f"Cancelled in ZeroGen: {run_id} is {status}", "lines": [
                    f"ComfyUI's Cancel stopped the wait at {s // 60}:{s % 60:02d} and called runs.cancel.",
                    "Unfinished outputs stop and aren't charged; outputs a provider already finished are kept and charged."]})
        raise
    finally:
        prog.stop()
        await C.release(e)
