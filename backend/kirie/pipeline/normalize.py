"""Image normalization and head-crop utilities."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageOps

from kirie.constants import (
    FLATTEN_BG,
    HEAD_CROP_MARGIN,
    HEAD_CROP_SIZE,
    MAX_SIDE,
    SUPPORTED_RATIOS,
)


@dataclass(frozen=True)
class NormalizedImage:
    """Result of normalizing an input illustration."""

    image: Image.Image
    orig_size: tuple[int, int]
    canvas_size: tuple[int, int]
    ratio: str
    pad_color: tuple[int, int, int]


def normalize_image(
    image: Image.Image,
    *,
    max_side: int = MAX_SIDE,
    flatten_bg: tuple[int, int, int] = FLATTEN_BG,
) -> NormalizedImage:
    """Flatten alpha, pad to the nearest supported aspect ratio, and cap the long side."""
    im = ImageOps.exif_transpose(image)
    if im.mode in ("RGBA", "LA", "P"):
        rgba = im.convert("RGBA")
        flat = Image.new("RGB", rgba.size, flatten_bg)
        flat.paste(rgba, mask=rgba.split()[-1])
        rgb = flat
    else:
        rgb = im.convert("RGB")

    w, h = rgb.size
    r = w / h
    ratio = min(SUPPORTED_RATIOS, key=lambda k: abs(math.log(SUPPORTED_RATIOS[k] / r)))
    target_r = SUPPORTED_RATIOS[ratio]
    if target_r > r:
        w2, h2 = round(h * target_r), h
    else:
        w2, h2 = w, round(w / target_r)

    arr = np.asarray(rgb)
    edge = np.concatenate([arr[0], arr[-1], arr[:, 0], arr[:, -1]], axis=0)
    pad_color_raw = np.median(edge, axis=0)
    pad_color = (int(pad_color_raw[0]), int(pad_color_raw[1]), int(pad_color_raw[2]))

    canvas = Image.new("RGB", (w2, h2), pad_color)
    canvas.paste(rgb, ((w2 - w) // 2, (h2 - h) // 2))

    scale = min(1.0, max_side / max(w2, h2))
    if scale < 1.0:
        canvas = canvas.resize((round(w2 * scale), round(h2 * scale)), Image.Resampling.LANCZOS)

    return NormalizedImage(
        image=canvas,
        orig_size=(w, h),
        canvas_size=canvas.size,
        ratio=ratio,
        pad_color=pad_color,
    )


def compute_head_crop_box(
    canvas_size: tuple[int, int],
    head_box_norm: list[float] | tuple[float, float, float, float],
    *,
    margin: float = HEAD_CROP_MARGIN,
) -> tuple[int, int, int, int]:
    """Compute a clamped square pixel crop box around the normalized head_box."""
    w, h = canvas_size
    x0, y0, x1, y1 = (float(v) for v in head_box_norm)
    cx = (x0 + x1) / 2.0 * w
    cy = (y0 + y1) / 2.0 * h
    side = max((x1 - x0) * w, (y1 - y0) * h) * margin
    side = min(side, float(w), float(h))
    side_int = max(1, int(side))
    hx0 = int(np.clip(cx - side / 2.0, 0.0, max(0.0, w - side)))
    hy0 = int(np.clip(cy - side / 2.0, 0.0, max(0.0, h - side)))
    hx1 = min(w, hx0 + side_int)
    hy1 = min(h, hy0 + side_int)
    return (hx0, hy0, hx1, hy1)


def make_head_crop(
    canvas: Image.Image,
    head_box_norm: list[float] | tuple[float, float, float, float],
    *,
    output_size: int = HEAD_CROP_SIZE,
    margin: float = HEAD_CROP_MARGIN,
) -> tuple[Image.Image, tuple[int, int, int, int]]:
    """Crop the head region and upscale to a square image for facial part generation."""
    box = compute_head_crop_box(canvas.size, head_box_norm, margin=margin)
    cropped = canvas.crop(box).resize((output_size, output_size), Image.Resampling.LANCZOS)
    return cropped, box
