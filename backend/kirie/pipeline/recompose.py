"""Layer recomposition and reconstruction scoring."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np
from PIL import Image

from kirie.constants import FLATTEN_BG, PART_ORDER


def recompose_layers(
    keyed_layers: Mapping[str, Image.Image],
    canvas_size: tuple[int, int],
    pad_color: tuple[int, int, int] = FLATTEN_BG,
    order: Sequence[str] = PART_ORDER,
) -> Image.Image:
    """Alpha-composite keyed layers in back-to-front draw order onto the canvas."""
    canvas = Image.new("RGBA", canvas_size, (*pad_color, 255))
    for part_id in order:
        layer = keyed_layers.get(part_id)
        if layer is None:
            continue
        rgba = layer.convert("RGBA")
        if rgba.size != canvas_size:
            rgba = rgba.resize(canvas_size, Image.Resampling.LANCZOS)
        canvas = Image.alpha_composite(canvas, rgba)
    return canvas.convert("RGB")


def score_recomposition(
    input_rgb: Image.Image,
    recomposed_rgb: Image.Image,
    keyed_layers: Mapping[str, Image.Image],
) -> dict[str, float]:
    """Compare recomposed image against normalized input within the character mask."""
    base = np.asarray(input_rgb.convert("RGB"), dtype=np.float32)
    rec = np.asarray(recomposed_rgb.convert("RGB"), dtype=np.float32)
    h, w = base.shape[:2]

    union = np.zeros((h, w), dtype=bool)
    for part_id, layer in keyed_layers.items():
        if part_id == "background" or part_id in ("eyes_closed", "mouth_open", "eyes"):
            continue
        rgba = layer.convert("RGBA")
        if rgba.size != (w, h):
            rgba = rgba.resize((w, h), Image.Resampling.LANCZOS)
        union |= np.asarray(rgba)[..., 3] > 128

    diff = np.abs(rec - base).mean(axis=2)
    if union.any():
        mad = float(diff[union].mean())
        pct_off = float((diff[union] > 40.0).mean() * 100.0)
    else:
        mad = 0.0
        pct_off = 0.0

    return {
        "mad_in_character": round(mad, 2),
        "pct_pixels_off_gt40": round(pct_off, 2),
        "character_coverage": round(float(union.mean()), 3),
    }
