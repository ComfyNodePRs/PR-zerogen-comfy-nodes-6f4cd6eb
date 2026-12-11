"""The run journal, ``user/__zerogen/journal.json``: decides when money is spent again.

- ``runs``: by request hash (canonical body plus variation). A fresh ``Idempotency-Key`` is
  written before each create, so a lost response gets the same run back; a run in flight after a
  restart is resumed; one that succeeded is reused for the same variation; failed and cancelled
  runs are never reused.
- ``submitted``: runs started in submit-and-continue mode, keyed by workflow and node, which
  ZeroGen Collect reads on a later queue instead of a wire.
"""
from __future__ import annotations

import json
import os
import threading
import time

from .config import system_dir

_LOCK = threading.RLock()
ENDED = ("succeeded", "partial", "failed", "cancelled")


def _path() -> str:
    return os.path.join(system_dir(), "journal.json")


def _load() -> dict:
    p = _path()
    if os.path.isfile(p):
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
    else:
        data = {}
    data.setdefault("runs", {})
    data.setdefault("submitted", [])
    return data


def _save(data: dict) -> None:
    p = _path()
    tmp = p + ".partial"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, p)


def get(key: str) -> dict | None:
    with _LOCK:
        return _load()["runs"].get(key)


def put(key: str, **fields) -> dict:
    with _LOCK:
        data = _load()
        entry = {**data["runs"].get(key, {}), **fields, "updated": time.time()}
        data["runs"][key] = entry
        _save(data)
        return entry


def mark_run(run_id: str, status: str) -> None:
    with _LOCK:
        data = _load()
        for e in data["runs"].values():
            if e.get("run_id") == run_id:
                e["status"] = status
        for s in data["submitted"]:
            if s["run_id"] == run_id:
                s["status"] = status
        _save(data)


def submit(**fields) -> None:
    with _LOCK:
        data = _load()
        data["submitted"].append({**fields, "submitted": time.time(), "collected": False})
        _save(data)


def submitted(workflow_id: str | None, backend: str, *, include_collected: bool = False) -> list[dict]:
    with _LOCK:
        return [s for s in _load()["submitted"]
                if s.get("backend") == backend and (workflow_id is None or s.get("workflow_id") == workflow_id)
                and (include_collected or not s.get("collected"))]


def mark_collected(run_ids: list[str]) -> None:
    with _LOCK:
        data = _load()
        now = time.time()
        for s in data["submitted"]:
            if s["run_id"] in run_ids:
                s["collected"] = True
                s["collected_at"] = now
        _save(data)


def last_collected(workflow_id: str | None, backend: str) -> list[dict]:
    """The batch a Collect node gathered last, so a re-queue shows it again instead of nothing."""
    done = [s for s in submitted(workflow_id, backend, include_collected=True) if s.get("collected_at")]
    if not done:
        return []
    last = max(s["collected_at"] for s in done)
    return [s for s in done if s["collected_at"] == last]


def purge(backend: str) -> None:
    """Drops a backend's entries; the stub's runs don't survive a restart, so neither do its entries."""
    with _LOCK:
        data = _load()
        data["runs"] = {k: v for k, v in data["runs"].items() if v.get("backend") != backend}
        data["submitted"] = [s for s in data["submitted"] if s.get("backend") != backend]
        _save(data)
