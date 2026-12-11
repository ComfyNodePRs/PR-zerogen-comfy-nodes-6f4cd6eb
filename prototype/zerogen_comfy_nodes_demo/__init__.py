"""ZeroGen Nodes, demo build: a prototype of the first release in zerogen-comfy-nodes' design
(docs/design.md, revision of 2026-12-01), made to film a walkthrough. Not the pack.

V3 only: ``comfy_entrypoint()`` returns the extension, and no ``NODE_CLASS_MAPPINGS`` is defined,
because ComfyUI skips the entrypoint when both exist.
"""
from __future__ import annotations

from comfy_api.latest import ComfyExtension

from .zg import config  # noqa: F401  (backend switch, sys.path for the SDK)
from .zg import hooks  # noqa: F401
from .zg import routes  # noqa: F401
from .zg.nodes_library import LIBRARY_NODES
from .zg.nodes_run import RUN_NODES

WEB_DIRECTORY = "./web"


class ZeroGenExtension(ComfyExtension):
    async def on_load(self):
        config.system_dir()  # ComfyUI doesn't create user/__zerogen itself

    async def get_node_list(self):
        return [*RUN_NODES, *LIBRARY_NODES]


async def comfy_entrypoint() -> ComfyExtension:
    return ZeroGenExtension()
