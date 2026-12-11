# Walkthrough demo (not the pack)

This directory holds a throwaway prototype of the first release in
[the design](../docs/design.md) (its 2026-12-01 revision), built to film an
HTML walkthrough. It is **not** `zerogen-comfy-nodes`. It has no tests,
packaging or CI, and its quality matches that. Delete it once the walkthrough
is published or the real pack starts.

- `zerogen_comfy_nodes_demo/` is the ComfyUI pack. It uses V3 nodes in the
  "ZeroGen" category, with IDs prefixed `ZeroGen_`:
  - Image, Video and Collect;
  - Find Assets, Load Asset, Save to Library and Organize;
  - an account dialog (Sign in with ZeroGen by device code, or an API key);
  - a model and asset search picker, the quote line, and TEST badges.
- `walkthrough/` holds the scripts that ran ComfyUI and captured the media:
  - `demo_proc.py` starts and stops ComfyUI 0.47.3;
  - the `*.mjs` files drive Playwright screenshots and the recording.

  They hard-code the author's paths (the portable ComfyUI, a scratch base
  directory, the platform worktree's `playwright-core` and `ffmpeg-static`).

## Backends

`ZEROGEN_DEMO_BACKEND` picks the backend when ComfyUI starts:

- `stub` (the default): an in-process stand-in for `/v1` in `zg/stub.py`, with
  invented models, prices and Library. It makes no network calls.
- `staging`: the `zerogen` SDK (0.6.0rc1, with sign-in) against
  `https://api.zerogen-staging.com/v1`. It refuses any other API address.

  Sign in with the ComfyUI test app; test mode gives placeholder media and
  charges nothing. The SDK comes from `ZEROGEN_DEMO_SITE`, appended to
  `sys.path`.

Credentials live in `user/__zerogen/<comfy user>/`: the SDK's file token store,
or a pasted key. They are never in a widget, a workflow or a route response.
