"""Model exporter: crops RGBA layers and writes model.json + assets."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from PIL import Image

from kirie.constants import (
    CROP_MARGIN,
    FLATTEN_BG,
    HAIR_PHYSICS_DEFAULTS,
    PART_DEPTH,
    PART_GROUP,
    PART_ORDER,
    PART_ORDER_INDEX,
    TAIL_ROOT_KEYPOINTS,
    VARIANT_OF,
)
from kirie.pipeline.recompose import recompose_layers


def crop_to_rect(
    rgba: Image.Image,
    *,
    margin: int = CROP_MARGIN,
    full_canvas: bool = False,
) -> tuple[Image.Image, list[int]] | None:
    """Crop an RGBA layer to its non-transparent bounding box plus a margin.

    Returns (cropped_image, [x, y, w, h]) or None if completely transparent.
    """
    im = rgba.convert("RGBA")
    w, h = im.size
    if full_canvas:
        return im, [0, 0, w, h]

    bbox = im.getchannel("A").getbbox()
    if bbox is None:
        return None

    bx0, by0, bx1, by1 = bbox
    x0 = max(0, bx0 - margin)
    y0 = max(0, by0 - margin)
    x1 = min(w, bx1 + margin)
    y1 = min(h, by1 + margin)
    return im.crop((x0, y0, x1, y1)), [x0, y0, x1 - x0, y1 - y0]


def export_model(
    input_img: Image.Image,
    analysis: Mapping[str, Any],
    keyed_layers: Mapping[str, Image.Image],
    out_dir: Path | str,
    *,
    pad_color: tuple[int, int, int] = FLATTEN_BG,
    recomposed_img: Image.Image | None = None,
    max_side: int | None = None,
    optimize_png: bool = True,
) -> dict[str, Any]:
    """Export a Kirie v1 model directory (model.json, parts/*.png, preview.png, input.png)."""
    out_path = Path(out_dir)
    parts_dir = out_path / "parts"
    parts_dir.mkdir(parents=True, exist_ok=True)

    # Remove stale PNGs in parts/ when re-exporting (e.g. after regenerating)
    for stale in parts_dir.glob("*.png"):
        stale.unlink()

    in_rgb = input_img.convert("RGB")
    orig_w, orig_h = in_rgb.size
    if max_side is not None and max(orig_w, orig_h) > max_side:
        scale = max_side / float(max(orig_w, orig_h))
        w = round(orig_w * scale)
        h = round(orig_h * scale)
        in_rgb = in_rgb.resize((w, h), Image.Resampling.LANCZOS)
    else:
        w, h = orig_w, orig_h

    scaled_layers: dict[str, Image.Image] = {}
    for pid, layer in keyed_layers.items():
        rgba = layer.convert("RGBA")
        if rgba.size != (w, h):
            rgba = rgba.resize((w, h), Image.Resampling.LANCZOS)
        scaled_layers[pid] = rgba

    # Skip merged "eyes" when split eye layers exist
    has_split_eyes = "eye_left" in scaled_layers or "eye_right" in scaled_layers

    exported_parts: list[dict[str, Any]] = []
    part_rects: dict[str, list[int]] = {}

    for pid, rgba in scaled_layers.items():
        if pid == "eyes" and has_split_eyes:
            continue
        cropped = crop_to_rect(rgba, margin=CROP_MARGIN, full_canvas=(pid == "background"))
        if cropped is None:
            continue
        crop_img, rect = cropped
        rel_file = f"parts/{pid}.png"
        crop_img.save(out_path / rel_file, format="PNG", optimize=optimize_png)

        part_rects[pid] = rect
        exported_parts.append(
            {
                "id": pid,
                "file": rel_file,
                "rect": rect,
                "group": PART_GROUP.get(pid, "head"),
                "order": PART_ORDER_INDEX.get(pid, len(PART_ORDER)),
                "depth": PART_DEPTH.get(pid, 0.0),
                "variantOf": VARIANT_OF.get(pid, None),
            }
        )

    exported_parts.sort(key=lambda p: (int(p["order"]), str(p["id"])))

    # Convert normalized keypoints (0..1) into canvas pixel coordinates
    keypoints: dict[str, list[float]] = {}
    raw_kp = analysis.get("keypoints") or {}
    for kp_name, coords in raw_kp.items():
        if isinstance(coords, (list, tuple)) and len(coords) >= 2:
            keypoints[kp_name] = [round(float(coords[0]) * w, 1), round(float(coords[1]) * h, 1)]

    # Hair tail root keypoints: fallback to top center of the tail's rect
    for tail_part, kp_name in TAIL_ROOT_KEYPOINTS.items():
        if tail_part in part_rects and kp_name not in keypoints:
            rx, ry, rw, _rh = part_rects[tail_part]
            keypoints[kp_name] = [round(rx + rw / 2.0, 1), round(float(ry), 1)]

    raw_hb = analysis.get("head_box") or [0.25, 0.05, 0.75, 0.45]
    head_box_px = [
        round(float(raw_hb[0]) * w, 1),
        round(float(raw_hb[1]) * h, 1),
        round(float(raw_hb[2]) * w, 1),
        round(float(raw_hb[3]) * h, 1),
    ]

    physics: dict[str, dict[str, float]] = {}
    for part_id, defaults in HAIR_PHYSICS_DEFAULTS.items():
        if part_id in part_rects:
            physics[part_id] = dict(defaults)

    # Preview image (recomposed still) and normalized input
    if recomposed_img is not None:
        preview = recomposed_img.convert("RGB")
        if preview.size != (w, h):
            preview = preview.resize((w, h), Image.Resampling.LANCZOS)
    else:
        preview = recompose_layers(scaled_layers, (w, h), pad_color=pad_color, order=PART_ORDER)

    preview.save(out_path / "preview.png", format="PNG", optimize=optimize_png)
    in_rgb.save(out_path / "input.png", format="PNG", optimize=optimize_png)

    model: dict[str, Any] = {
        "format": "kirie-model",
        "version": 1,
        "canvas": {"width": w, "height": h},
        "parts": exported_parts,
        "keypoints": keypoints,
        "headBox": head_box_px,
        "physics": physics,
    }
    (out_path / "model.json").write_text(json.dumps(model, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return model


def directory_size_bytes(directory: Path | str) -> int:
    """Compute total size in bytes of all files under directory."""
    root = Path(directory)
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
