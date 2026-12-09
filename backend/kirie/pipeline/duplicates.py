"""Detection of duplicated upper-layer content erroneously drawn inside lower layers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

from kirie.constants import (
    DUPLICATE_COLOR_DIFF_THRESHOLD,
    DUPLICATE_EDGE_BAND_PX,
    DUPLICATE_OVERLAP_THRESHOLD,
    EMPTY_PIXEL_THRESHOLD,
    PART_ORDER,
)

EXCLUDED_PARTS: frozenset[str] = frozenset({"background", "eyes_closed", "mouth_open", "eyes"})
FACIAL_FEATURE_PARTS: frozenset[str] = frozenset({"eye_left", "eye_right", "brows", "mouth"})


@dataclass(frozen=True)
class DuplicateOverlap:
    """Detected duplication where `lower_part` contains pixels identical to `upper_part`."""

    lower_part: str
    upper_part: str
    share: float


def compute_duplicate_share(
    lower_rgba: Image.Image,
    upper_rgba: Image.Image,
    *,
    edge_band_px: int = DUPLICATE_EDGE_BAND_PX,
    color_diff_threshold: float = DUPLICATE_COLOR_DIFF_THRESHOLD,
) -> float:
    """Compute share of `upper_rgba` interior opaque pixels duplicated in `lower_rgba`.

    Ignores a band of `edge_band_px` pixels along the upper layer's alpha edge so
    anti-aliased boundaries do not trigger false positives.
    """
    low_im = lower_rgba.convert("RGBA")
    up_im = upper_rgba.convert("RGBA")
    if low_im.size != up_im.size:
        low_im = low_im.resize(up_im.size, Image.Resampling.LANCZOS)

    low_arr = np.asarray(low_im)
    up_arr = np.asarray(up_im)

    up_opaque = (up_arr[..., 3] > 128).astype(np.uint8)
    if int(up_opaque.sum()) < EMPTY_PIXEL_THRESHOLD:
        return 0.0

    if edge_band_px > 0:
        # Pad with 1 so pixels touching the canvas border are not treated as alpha edges
        padded = np.pad(up_opaque, pad_width=1, mode="constant", constant_values=1)
        dist = cv2.distanceTransform(padded, cv2.DIST_L2, 5)[1:-1, 1:-1]
        interior = dist > float(edge_band_px)
    else:
        interior = up_opaque.astype(bool)

    interior_count = int(interior.sum())
    if interior_count < EMPTY_PIXEL_THRESHOLD:
        return 0.0

    low_opaque = low_arr[..., 3] > 128
    overlap = interior & low_opaque
    if not overlap.any():
        return 0.0

    diff = np.abs(
        low_arr[..., :3].astype(np.float32) - up_arr[..., :3].astype(np.float32)
    ).mean(axis=2)
    duplicated = overlap & (diff < color_diff_threshold)
    return float(duplicated.sum()) / float(interior_count)


def detect_duplicated_layers(
    keyed_layers: Mapping[str, Image.Image],
    *,
    order: Sequence[str] = PART_ORDER,
    threshold: float = DUPLICATE_OVERLAP_THRESHOLD,
    edge_band_px: int = DUPLICATE_EDGE_BAND_PX,
    color_diff_threshold: float = DUPLICATE_COLOR_DIFF_THRESHOLD,
) -> list[DuplicateOverlap]:
    """Check all ordered pairs (lower, upper) for duplicated content in the lower layer."""
    eligible = [pid for pid in order if pid in keyed_layers and pid not in EXCLUDED_PARTS]
    findings: list[DuplicateOverlap] = []

    for i, lower_id in enumerate(eligible):
        lower_img = keyed_layers[lower_id]
        for upper_id in eligible[i + 1 :]:
            if lower_id in FACIAL_FEATURE_PARTS and upper_id in FACIAL_FEATURE_PARTS:
                continue
            share = compute_duplicate_share(
                lower_img,
                keyed_layers[upper_id],
                edge_band_px=edge_band_px,
                color_diff_threshold=color_diff_threshold,
            )
            if share > threshold:
                findings.append(
                    DuplicateOverlap(
                        lower_part=lower_id,
                        upper_part=upper_id,
                        share=round(share, 4),
                    )
                )
    return findings
