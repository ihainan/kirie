"""Layer placement (head-crop paste-back, full-canvas resize) and eye splitting."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image

from kirie.pipeline.keying import count_opaque_pixels, key_out


@dataclass(frozen=True)
class PlacedPart:
    """Result of keying and placing a generated part onto the full canvas."""

    image: Image.Image
    opaque_pixels: int
    coverage: float


def place_part(
    part_img: Image.Image,
    part_id: str,
    *,
    is_head_part: bool,
    canvas_size: tuple[int, int],
    head_box_px: tuple[int, int, int, int],
    key_name: str,
) -> PlacedPart:
    """Key out (unless background) and place a generated part onto the full canvas."""
    w, h = canvas_size
    rgb = part_img.convert("RGB")

    if part_id == "background":
        resized = rgb.resize((w, h), Image.Resampling.LANCZOS).convert("RGBA")
        return PlacedPart(image=resized, opaque_pixels=w * h, coverage=1.0)

    if is_head_part:
        hx0, hy0, hx1, hy1 = head_box_px
        target_w = max(1, hx1 - hx0)
        target_h = max(1, hy1 - hy0)
        scaled = rgb.resize((target_w, target_h), Image.Resampling.LANCZOS)
        fg, alpha = key_out(np.asarray(scaled, dtype=np.float32), key_name)
        full_fg = np.zeros((h, w, 3), dtype=np.float32)
        full_al = np.zeros((h, w), dtype=np.float32)
        full_fg[hy0:hy1, hx0:hx1] = fg
        full_al[hy0:hy1, hx0:hx1] = alpha
    else:
        if rgb.size != (w, h):
            rgb = rgb.resize((w, h), Image.Resampling.LANCZOS)
        full_fg, full_al = key_out(np.asarray(rgb, dtype=np.float32), key_name)

    opaque = count_opaque_pixels(full_al)
    coverage = float(opaque) / float(w * h) if (w * h) > 0 else 0.0
    rgba = np.dstack([full_fg, np.clip(full_al * 255.0, 0.0, 255.0)]).astype(np.uint8)
    return PlacedPart(image=Image.fromarray(rgba, "RGBA"), opaque_pixels=opaque, coverage=coverage)


def split_eyes(
    eyes_rgba: Image.Image,
    keypoints_norm: dict[str, list[float] | tuple[float, float]],
    canvas_size: tuple[int, int],
) -> tuple[Image.Image, Image.Image, dict[str, int], dict[str, float]]:
    """Split a merged eyes layer into character's eye_left (viewer right) and eye_right (viewer left)."""
    w, h = canvas_size
    if "eye_left_center" in keypoints_norm and "eye_right_center" in keypoints_norm:
        lx = float(keypoints_norm["eye_left_center"][0])
        rx = float(keypoints_norm["eye_right_center"][0])
        midx = int((lx + rx) / 2.0 * w)
    else:
        midx = w // 2
    midx = max(0, min(w, midx))

    arr = np.asarray(eyes_rgba.convert("RGBA")).copy()
    left_arr = arr.copy()
    right_arr = arr.copy()

    # Character's own left eye is on the viewer's right (x >= midx)
    left_arr[:, :midx, :] = 0
    # Character's own right eye is on the viewer's left (x < midx)
    right_arr[:, midx:, :] = 0

    eye_left = Image.fromarray(left_arr, "RGBA")
    eye_right = Image.fromarray(right_arr, "RGBA")

    pixcount = {
        "eye_left": count_opaque_pixels(left_arr[..., 3]),
        "eye_right": count_opaque_pixels(right_arr[..., 3]),
    }
    total = float(w * h) if (w * h) > 0 else 1.0
    coverage = {k: v / total for k, v in pixcount.items()}
    return eye_left, eye_right, pixcount, coverage
