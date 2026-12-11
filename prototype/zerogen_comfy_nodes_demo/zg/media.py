"""Tensors and files: encode local media for upload, decode Library media into ComfyUI types."""
from __future__ import annotations

import hashlib
import io as _io
import os
import uuid

import numpy as np
import torch
from PIL import Image, ImageOps

from .config import temp_dir


def image_to_png(image: torch.Tensor, index: int = 0) -> bytes:
    arr = (image[index].cpu().numpy() * 255.0).clip(0, 255).astype(np.uint8)
    buf = _io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def decode_image(data: bytes) -> tuple[torch.Tensor, torch.Tensor]:
    """As Load Image does: EXIF orientation applied, MASK as one minus alpha."""
    img = ImageOps.exif_transpose(Image.open(_io.BytesIO(data)))
    rgb = torch.from_numpy(np.array(img.convert("RGB")).astype(np.float32) / 255.0)[None, ...]
    if "A" in img.getbands():
        mask = 1.0 - torch.from_numpy(np.array(img.getchannel("A")).astype(np.float32) / 255.0)
    else:
        mask = torch.zeros((img.height, img.width), dtype=torch.float32)
    return rgb, mask[None, ...]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def temp_file(suffix: str) -> tuple[str, str]:
    """A path in ComfyUI's temp folder under ``zerogen/`` and its filename, for previews."""
    name = f"{uuid.uuid4().hex[:12]}{suffix}"
    return os.path.join(temp_dir(), name), name


def preview_image(image: torch.Tensor) -> dict:
    path, name = temp_file(".png")
    with open(path, "wb") as f:
        f.write(image_to_png(image))
    return {"filename": name, "subfolder": "zerogen", "type": "temp"}


def preview_file(path: str) -> dict:
    return {"filename": os.path.basename(path), "subfolder": "zerogen", "type": "temp"}


def video_bytes(video) -> tuple[bytes, str]:
    """A VIDEO's file: its original bytes when it's still the file it came from, else MP4."""
    src = None
    try:
        src = video.get_stream_source()
    except Exception:
        src = None
    if isinstance(src, str) and os.path.isfile(src):
        with open(src, "rb") as f:
            return f.read(), os.path.splitext(src)[1] or ".mp4"
    path, _ = temp_file(".mp4")
    video.save_to(path)
    with open(path, "rb") as f:
        return f.read(), ".mp4"
