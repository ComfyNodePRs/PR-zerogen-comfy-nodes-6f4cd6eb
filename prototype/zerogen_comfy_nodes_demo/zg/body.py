"""Builds a ``POST /v1/runs`` body from a run node's inputs. The quote route and the nodes share it,
so the quote line prices exactly what the node will send (minus the cap)."""
from __future__ import annotations

import hashlib
import json

DEFAULT = "model default"


class SettingsError(ValueError):
    pass


def parse_settings(text: str) -> dict:
    text = (text or "").strip()
    if not text:
        return {}
    try:
        value = json.loads(text)
    except json.JSONDecodeError as e:
        raise SettingsError(f"settings isn't valid JSON: {e.msg} (line {e.lineno}, column {e.colno})") from None
    if not isinstance(value, dict):
        raise SettingsError("settings must be a JSON object, such as {\"parameters\": {\"cfg\": 0.5}}")
    return value


def check_wired(capability: str, duration, aspect_ratio, resolution) -> None:
    """Wired values skip ComfyUI's min, max and list checks (probe check 3), so check them here,
    before anything is spent."""
    if capability == "video":
        if not isinstance(duration, (int, float)) or not 1 <= duration <= 60:
            raise ValueError(f"duration must be 1 to 60 seconds, not {duration!r}")
    if not isinstance(aspect_ratio, str) or (aspect_ratio != DEFAULT and ":" not in aspect_ratio):
        raise ValueError(f"aspect_ratio must look like 16:9, not {aspect_ratio!r}")
    if resolution is not None and resolution != DEFAULT and (not isinstance(resolution, str) or len(resolution) > 8):
        raise ValueError(f"resolution must look like 720p, not {resolution!r}")


def build(capability: str, model: str, prompt: str, *, duration=None, aspect_ratio=DEFAULT, resolution=DEFAULT,
          settings: str = "", inputs: list | None = None, seed: int | None = None) -> dict:
    model = (model or "").strip()
    if model.count("/") < 2 or " " in model:
        raise ValueError(f"model_id {model!r} doesn't look like maker/model/operation; use Pick model")
    body: dict = {"model": model}
    if prompt and prompt.strip():
        body["prompt"] = prompt
    out: dict = {"count": 1} if capability == "image" else {}
    if capability == "video" and duration is not None:
        out["durationSeconds"] = duration
    if aspect_ratio and aspect_ratio != DEFAULT:
        out["aspectRatio"] = aspect_ratio
    if capability == "video" and resolution and resolution != DEFAULT:
        out["resolution"] = resolution
    extra = parse_settings(settings)
    for k, v in extra.items():
        if k in ("output", "parameters") and isinstance(v, dict):
            body[k] = {**(out if k == "output" else body.get(k, {})), **v}
            if k == "output":
                out = body[k]
        else:
            body[k] = v
    if out:
        body["output"] = out
    if seed is not None:
        body.setdefault("parameters", {})["seed"] = seed
    if inputs:
        body["inputs"] = inputs
    return body


def request_hash(backend: str, body: dict, variation: int) -> str:
    canon = json.dumps({k: v for k, v in body.items() if k != "maxCostMicroUsd"}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(f"{backend}|{canon}|variation={variation}".encode()).hexdigest()[:32]
