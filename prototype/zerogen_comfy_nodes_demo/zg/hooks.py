"""Copies the queuing ComfyUI user into a prompt's extra_data, so nodes can pick that user's
credential. ComfyUI gives node code no user (probe check 6); this is an unofficial hook: an
aiohttp middleware appended at import time plus an on_prompt handler. ``comfy-user`` is not
authentication, so per-user credentials give attribution among trusted artists, not isolation.
"""
from __future__ import annotations

import contextvars

from aiohttp import web
from server import PromptServer

_request_user: contextvars.ContextVar = contextvars.ContextVar("zerogen_request_user", default=None)
STATUS = {"middleware": False}


@web.middleware
async def _middleware(request, handler):
    token = None
    if request.method == "POST" and request.path in ("/prompt", "/api/prompt"):
        try:
            user = PromptServer.instance.user_manager.get_request_user_id(request)
        except Exception:
            user = None
        token = _request_user.set(user)
    try:
        return await handler(request)
    finally:
        if token is not None:
            _request_user.reset(token)


def _on_prompt(json_data):
    user = _request_user.get()
    if user:
        json_data.setdefault("extra_data", {})["zerogen_user"] = user
    return json_data


try:
    PromptServer.instance.app.middlewares.append(_middleware)
    STATUS["middleware"] = True
except Exception:  # a frozen app: every prompt then uses the default user
    pass
PromptServer.instance.add_on_prompt_handler(_on_prompt)
