"""Chroma key selection, keying, unmixing, and despill."""

from __future__ import annotations

import numpy as np
from PIL import Image

from kirie.constants import KEY_CANDIDATES


def choose_key_color(image: Image.Image | np.ndarray) -> tuple[str, tuple[int, int, int], str]:
    """Pick green, magenta, or blue — whichever is farthest from image colors (1st percentile)."""
    arr = np.asarray(image, dtype=np.float32)
    if arr.ndim == 3 and arr.shape[2] >= 3:
        arr = arr[..., :3]
    total_px = arr.shape[0] * arr.shape[1]
    stride = max(1, total_px // 200_000)
    px = arr.reshape(-1, 3)[::stride]

    def _dist_p1(name: str) -> float:
        cand = np.array(KEY_CANDIDATES[name], dtype=np.float32)
        return float(np.percentile(np.linalg.norm(px - cand, axis=1), 1))

    key_name = max(KEY_CANDIDATES, key=_dist_p1)
    rgb = KEY_CANDIDATES[key_name]
    hex_key = f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"
    return key_name, rgb, hex_key


def key_out(rgb: np.ndarray, key_name: str) -> tuple[np.ndarray, np.ndarray]:
    """Extract foreground RGB and alpha using channel excess, color unmixing, and despill.

    Returns (fg, alpha) where fg is float32 (H, W, 3) in [0, 255] and alpha is float32 (H, W) in [0, 1].
    """
    if key_name not in KEY_CANDIDATES:
        raise ValueError(f"Unsupported key color: {key_name}")

    a = np.asarray(rgb, dtype=np.float32)
    if a.ndim != 3 or a.shape[2] < 3:
        raise ValueError("Expected an RGB array of shape (H, W, 3)")
    a = a[..., :3]

    key_rgb = np.array(KEY_CANDIDATES[key_name], dtype=np.float32)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]

    if key_name == "green":
        excess = g - np.maximum(r, b)
    elif key_name == "magenta":
        excess = np.minimum(r, b) - g
    else:
        excess = b - np.maximum(r, g)

    alpha = 1.0 - np.clip(excess / 120.0, 0.0, 1.0)
    al = np.maximum(alpha, 1e-3)[..., None]
    fg = np.clip((a - (1.0 - al) * key_rgb) / al, 0.0, 255.0)

    # Final despill: key channel may not exceed the other channels
    if key_name == "green":
        fg[..., 1] = np.minimum(fg[..., 1], np.maximum(fg[..., 0], fg[..., 2]))
    elif key_name == "magenta":
        spill = np.maximum(np.minimum(fg[..., 0], fg[..., 2]) - fg[..., 1], 0.0)
        fg[..., 0] = np.clip(fg[..., 0] - spill, 0.0, 255.0)
        fg[..., 2] = np.clip(fg[..., 2] - spill, 0.0, 255.0)
    else:
        fg[..., 2] = np.minimum(fg[..., 2], np.maximum(fg[..., 0], fg[..., 1]))

    alpha = np.where(alpha < 0.04, 0.0, alpha).astype(np.float32)
    fg = np.where(alpha[..., None] == 0.0, 0.0, fg).astype(np.float32)
    return fg, alpha


def count_opaque_pixels(alpha: np.ndarray) -> int:
    """Count pixels with alpha > 0.5 (for float alpha in [0,1]) or > 128 (for uint8)."""
    arr = np.asarray(alpha)
    if np.issubdtype(arr.dtype, np.floating):
        return int((arr > 0.5).sum())
    return int((arr > 128).sum())
