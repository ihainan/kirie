"""Async pipeline orchestration and single-part regeneration."""

from __future__ import annotations

import asyncio
import io
import json
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

from kirie.constants import (
    ANALYSIS_PROMPT,
    DUPLICATE_OVERLAP_THRESHOLD,
    EMPTY_PIXEL_THRESHOLD,
    HEAD_PARTS,
    MAX_PART_CONCURRENCY,
    PART_ORDER,
    build_common_part_prompt,
    build_exclusion_clause,
    build_special_descriptions,
)
from kirie.gemini import GeminiClient
from kirie.pipeline.duplicates import compute_duplicate_share, detect_duplicated_layers
from kirie.pipeline.exporter import export_model
from kirie.pipeline.keying import choose_key_color
from kirie.pipeline.normalize import make_head_crop, normalize_image
from kirie.pipeline.placement import place_part, split_eyes
from kirie.pipeline.recompose import recompose_layers, score_recomposition

EventCallback = Callable[[str, dict[str, Any]], Awaitable[None]]


@dataclass(frozen=True)
class PartSpec:
    """Planned generation task for a single raw part."""

    part_id: str
    is_head_part: bool
    prompt_line: str
    exclusion_line: str = ""


class NonRiggableError(RuntimeError):
    """Raised when the analysis LLM reports that the image cannot be rigged."""

    def __init__(self, reason: str, analysis: dict[str, Any]):
        super().__init__(reason or "Image is not riggable")
        self.reason = reason or "Image is not riggable"
        self.analysis = analysis


def _extract_present_parts(analysis: dict[str, Any]) -> dict[str, str]:
    raw_parts = analysis.get("parts") or []
    present: dict[str, str] = {}
    for item in raw_parts:
        if isinstance(item, dict) and item.get("id"):
            present[str(item["id"])] = str(item.get("desc", ""))
    return present


def plan_part_jobs(analysis: dict[str, Any]) -> list[PartSpec]:
    """Build the ordered list of raw part generation tasks from an analysis JSON."""
    present = _extract_present_parts(analysis)
    special = build_special_descriptions(present)
    names = [pid for pid in present if pid not in ("eye_left", "eye_right")]
    if "eye_left" in present or "eye_right" in present:
        names.append("eyes")

    variants: list[str] = []
    if "eyes" in names:
        variants.append("eyes_closed")
    if "mouth" in names:
        variants.append("mouth_open")

    specs: list[PartSpec] = []
    seen: set[str] = set()
    for pid in names + variants:
        if pid in seen:
            continue
        seen.add(pid)
        desc = special.get(pid) or present.get(pid) or pid
        exclusion_line = build_exclusion_clause(pid, present)
        specs.append(
            PartSpec(
                part_id=pid,
                is_head_part=(pid in HEAD_PARTS),
                prompt_line=f"Requested part: {pid} = {desc}",
                exclusion_line=exclusion_line,
            )
        )
    return specs


def _save_thumbnail(rgba: Image.Image, dest: Path, max_dim: int = 256) -> None:
    """Write a cropped preview thumbnail for progress UI display."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    bbox = rgba.getchannel("A").getbbox()
    thumb = rgba.crop(bbox) if bbox else rgba.copy()
    thumb.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
    thumb.save(dest, format="PNG", optimize=True)


def _compose_part_prompt(common_prompt: str, spec: PartSpec, extra_instruction: str | None = None) -> str:
    lines = [common_prompt, spec.prompt_line]
    if spec.exclusion_line:
        lines.append(spec.exclusion_line)
    if extra_instruction:
        lines.append(extra_instruction)
    return "\n".join(lines)


async def _generate_and_key_part(
    client: GeminiClient,
    *,
    image_model: str,
    spec: PartSpec,
    common_prompt: str,
    input_path: Path,
    head_path: Path,
    ratio: str,
    canvas_size: tuple[int, int],
    head_box_px: tuple[int, int, int, int],
    key_name: str,
    parts_dir: Path,
    keyed_dir: Path,
    thumbs_dir: Path,
    extra_instruction: str | None = None,
) -> tuple[Image.Image, int, float]:
    """Generate a single raw part, key it, and regenerate once if it has < 20 opaque pixels."""
    src_img = head_path if spec.is_head_part else input_path
    aspect = "1:1" if spec.is_head_part else ratio
    prompt = _compose_part_prompt(common_prompt, spec, extra_instruction=extra_instruction)

    placed_img: Image.Image | None = None
    opaque_pixels = 0
    coverage = 0.0

    # At most 2 rounds: initial generation + 1 regeneration if empty (< 20 opaque pixels)
    for round_idx in range(2):
        img_bytes, _usage, _elapsed = await client.generate_image(
            image_model,
            prompt,
            [src_img],
            aspect=aspect,
            size="2K",
        )
        raw_path = parts_dir / f"{spec.part_id}.png"
        raw_path.write_bytes(img_bytes)

        with Image.open(io.BytesIO(img_bytes)) as opened:
            raw_img = opened.copy()

        placed = place_part(
            raw_img,
            spec.part_id,
            is_head_part=spec.is_head_part,
            canvas_size=canvas_size,
            head_box_px=head_box_px,
            key_name=key_name,
        )
        placed_img = placed.image
        opaque_pixels = placed.opaque_pixels
        coverage = placed.coverage

        if spec.part_id == "background" or opaque_pixels >= EMPTY_PIXEL_THRESHOLD or round_idx == 1:
            break

    assert placed_img is not None
    placed_img.save(keyed_dir / f"{spec.part_id}.png", format="PNG")
    _save_thumbnail(placed_img, thumbs_dir / f"{spec.part_id}.png")
    return placed_img, opaque_pixels, coverage


async def run_pipeline(
    *,
    job_id: str,
    job_dir: Path,
    raw_image_path: Path,
    client: GeminiClient,
    llm_model: str,
    image_model: str,
    emit: EventCallback,
    concurrency: int = MAX_PART_CONCURRENCY,
) -> dict[str, Any]:
    """Run the full Kirie pipeline for a job directory."""
    parts_dir = job_dir / "parts"
    keyed_dir = job_dir / "keyed"
    thumbs_dir = job_dir / "thumbs"
    model_dir = job_dir / "model"
    parts_dir.mkdir(parents=True, exist_ok=True)
    keyed_dir.mkdir(parents=True, exist_ok=True)
    thumbs_dir.mkdir(parents=True, exist_ok=True)

    # Step 1: normalize + choose key color
    t0 = time.monotonic()
    await emit("step_started", {"step": "normalize"})
    with Image.open(raw_image_path) as opened:
        norm = normalize_image(opened)
    input_path = job_dir / "input.png"
    norm.image.save(input_path, format="PNG")
    key_name, _key_rgb, hex_key = choose_key_color(norm.image)
    meta = {
        "ratio": norm.ratio,
        "pad_color": list(norm.pad_color),
        "canvas_size": list(norm.canvas_size),
        "orig_size": list(norm.orig_size),
        "key_name": key_name,
        "hex_key": hex_key,
    }
    (job_dir / "pipeline_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    await emit(
        "step_finished",
        {
            "step": "normalize",
            "elapsedMs": round((time.monotonic() - t0) * 1000),
            "detail": f"{norm.canvas_size[0]}x{norm.canvas_size[1]} ({norm.ratio}, key {key_name})",
        },
    )

    # Step 2: analyze
    t0 = time.monotonic()
    await emit("step_started", {"step": "analyze"})
    analysis, _usage, _elapsed = await client.generate_json(llm_model, ANALYSIS_PROMPT, [input_path])
    (job_dir / "analysis.json").write_text(
        json.dumps(analysis, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    riggable = bool(analysis.get("riggable", False))
    reason = str(analysis.get("reason") or "")
    await emit(
        "step_finished",
        {
            "step": "analyze",
            "elapsedMs": round((time.monotonic() - t0) * 1000),
            "detail": reason,
            "analysis": {
                "riggable": riggable,
                "reason": reason,
                "view": analysis.get("view"),
                "framing": analysis.get("framing"),
                "parts": [p.get("id") for p in analysis.get("parts", []) if isinstance(p, dict)],
            },
        },
    )
    if not riggable:
        raise NonRiggableError(reason, analysis)

    # Step 3: head crop
    t0 = time.monotonic()
    await emit("step_started", {"step": "head_crop"})
    head_box_norm = analysis.get("head_box") or [0.25, 0.05, 0.75, 0.45]
    head_img, head_box_px = make_head_crop(norm.image, head_box_norm)
    head_path = job_dir / "head.png"
    head_img.save(head_path, format="PNG")
    meta["head_box_px"] = list(head_box_px)
    (job_dir / "pipeline_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    await emit(
        "step_finished",
        {
            "step": "head_crop",
            "elapsedMs": round((time.monotonic() - t0) * 1000),
            "detail": f"{head_box_px[2] - head_box_px[0]}px crop",
        },
    )

    # Step 4: generate & key parts in parallel (concurrency limit = 4)
    specs = plan_part_jobs(analysis)
    specs_by_id = {s.part_id: s for s in specs}
    present_descs = _extract_present_parts(analysis)
    t0 = time.monotonic()
    await emit(
        "step_started",
        {
            "step": "generate_parts",
            "parts": [s.part_id for s in specs],
        },
    )
    common_prompt = build_common_part_prompt(hex_key)
    sem = asyncio.Semaphore(max(1, concurrency))
    keyed_layers: dict[str, Image.Image] = {}
    part_errors: dict[str, str] = {}
    coverage_map: dict[str, float] = {}
    pixcount_map: dict[str, int] = {}

    async def _worker(spec: PartSpec) -> None:
        async with sem:
            pt0 = time.monotonic()
            await emit("part_started", {"part": spec.part_id})
            try:
                img, opaque, cov = await _generate_and_key_part(
                    client,
                    image_model=image_model,
                    spec=spec,
                    common_prompt=common_prompt,
                    input_path=input_path,
                    head_path=head_path,
                    ratio=norm.ratio,
                    canvas_size=norm.canvas_size,
                    head_box_px=head_box_px,
                    key_name=key_name,
                    parts_dir=parts_dir,
                    keyed_dir=keyed_dir,
                    thumbs_dir=thumbs_dir,
                )
            except Exception as exc:
                msg = str(exc)
                part_errors[spec.part_id] = msg
                await emit("part_failed", {"part": spec.part_id, "error": msg})
                return

            keyed_layers[spec.part_id] = img
            pixcount_map[spec.part_id] = opaque
            coverage_map[spec.part_id] = cov
            await emit(
                "part_finished",
                {
                    "part": spec.part_id,
                    "elapsedMs": round((time.monotonic() - pt0) * 1000),
                    "opaquePixels": opaque,
                    "thumbnailUrl": f"/api/jobs/{job_id}/thumbnails/{spec.part_id}",
                },
            )

    await asyncio.gather(*(_worker(spec) for spec in specs))
    await emit(
        "step_finished",
        {
            "step": "generate_parts",
            "elapsedMs": round((time.monotonic() - t0) * 1000),
            "succeeded": len(keyed_layers),
            "failed": len(part_errors),
        },
    )

    if not keyed_layers:
        first_err = next(iter(part_errors.values()), "All parts failed to generate")
        raise RuntimeError(f"Part generation failed: {first_err}")

    # Step 5: place (eye split + cross-layer duplicate detection & single retry)
    t0 = time.monotonic()
    await emit("step_started", {"step": "place"})
    if "eyes" in keyed_layers:
        eye_left, eye_right, eye_pix, eye_cov = split_eyes(
            keyed_layers["eyes"],
            analysis.get("keypoints") or {},
            norm.canvas_size,
        )
        eye_left.save(keyed_dir / "eye_left.png", format="PNG")
        eye_right.save(keyed_dir / "eye_right.png", format="PNG")
        _save_thumbnail(eye_left, thumbs_dir / "eye_left.png")
        _save_thumbnail(eye_right, thumbs_dir / "eye_right.png")
        keyed_layers["eye_left"] = eye_left
        keyed_layers["eye_right"] = eye_right
        del keyed_layers["eyes"]
        pixcount_map.pop("eyes", None)
        coverage_map.pop("eyes", None)
        pixcount_map.update(eye_pix)
        coverage_map.update(eye_cov)

    warnings: list[dict[str, Any]] = []
    detections = detect_duplicated_layers(keyed_layers)
    if detections:
        by_lower: dict[str, list[tuple[str, float]]] = defaultdict(list)
        for finding in detections:
            by_lower[finding.lower_part].append((finding.upper_part, finding.share))

        for lower_id, dup_list in by_lower.items():
            raw_target = "eyes" if lower_id in ("eye_left", "eye_right") else lower_id
            spec = specs_by_id.get(raw_target)
            if spec is None:
                for upper_id, share in dup_list:
                    warnings.append(
                        {
                            "part": lower_id,
                            "duplicatedPart": upper_id,
                            "share": share,
                            "afterShare": share,
                            "fixed": False,
                        }
                    )
                continue

            upper_descriptions = []
            for upper_id, _share in dup_list:
                desc = present_descs.get(upper_id, "").strip()
                upper_descriptions.append(f"{upper_id} ({desc})" if desc else upper_id)
            upper_names_str = ", ".join(upper_descriptions)
            extra_instruction = (
                f"CORRECTION: The previous version of {raw_target} erroneously included content belonging to "
                f"separate upper layer(s): {upper_names_str}. Remove {upper_names_str} completely from "
                f"{raw_target}; fill that area with flat {hex_key} or plausible occluded {raw_target} behind it."
            )

            pt0 = time.monotonic()
            retry_ok = False
            try:
                new_img, new_opaque, new_cov = await _generate_and_key_part(
                    client,
                    image_model=image_model,
                    spec=spec,
                    common_prompt=common_prompt,
                    input_path=input_path,
                    head_path=head_path,
                    ratio=norm.ratio,
                    canvas_size=norm.canvas_size,
                    head_box_px=head_box_px,
                    key_name=key_name,
                    parts_dir=parts_dir,
                    keyed_dir=keyed_dir,
                    thumbs_dir=thumbs_dir,
                    extra_instruction=extra_instruction,
                )
                retry_ok = True
            except Exception:
                retry_ok = False

            if retry_ok:
                if raw_target == "eyes":
                    eye_left, eye_right, eye_pix, eye_cov = split_eyes(
                        new_img,
                        analysis.get("keypoints") or {},
                        norm.canvas_size,
                    )
                    eye_left.save(keyed_dir / "eye_left.png", format="PNG")
                    eye_right.save(keyed_dir / "eye_right.png", format="PNG")
                    _save_thumbnail(eye_left, thumbs_dir / "eye_left.png")
                    _save_thumbnail(eye_right, thumbs_dir / "eye_right.png")
                    keyed_layers["eye_left"] = eye_left
                    keyed_layers["eye_right"] = eye_right
                    pixcount_map.update(eye_pix)
                    coverage_map.update(eye_cov)
                else:
                    keyed_layers[raw_target] = new_img
                    pixcount_map[raw_target] = new_opaque
                    coverage_map[raw_target] = new_cov
                    await emit(
                        "part_finished",
                        {
                            "part": raw_target,
                            "elapsedMs": round((time.monotonic() - pt0) * 1000),
                            "opaquePixels": new_opaque,
                            "thumbnailUrl": f"/api/jobs/{job_id}/thumbnails/{raw_target}",
                        },
                    )

            for upper_id, initial_share in dup_list:
                after_share = (
                    round(compute_duplicate_share(keyed_layers[lower_id], keyed_layers[upper_id]), 4)
                    if retry_ok and lower_id in keyed_layers and upper_id in keyed_layers
                    else initial_share
                )
                warnings.append(
                    {
                        "part": lower_id,
                        "duplicatedPart": upper_id,
                        "share": initial_share,
                        "afterShare": after_share,
                        "fixed": retry_ok and after_share <= DUPLICATE_OVERLAP_THRESHOLD,
                    }
                )

        await emit("duplicate_warnings", {"warnings": warnings})

    await emit(
        "step_finished",
        {
            "step": "place",
            "elapsedMs": round((time.monotonic() - t0) * 1000),
            "detail": f"{len(warnings)} duplicate warning(s)" if warnings else None,
        },
    )

    # Step 6: recompose, score, export model
    t0 = time.monotonic()
    await emit("step_started", {"step": "export"})
    recomposed = recompose_layers(keyed_layers, norm.canvas_size, pad_color=norm.pad_color, order=PART_ORDER)
    recomposed.save(job_dir / "recomposed.png", format="PNG")
    score = score_recomposition(norm.image, recomposed, keyed_layers)
    model = export_model(
        norm.image,
        analysis,
        keyed_layers,
        model_dir,
        pad_color=norm.pad_color,
        recomposed_img=recomposed,
    )
    await emit(
        "step_finished",
        {
            "step": "export",
            "elapsedMs": round((time.monotonic() - t0) * 1000),
            "score": score,
        },
    )

    return {
        "analysis": analysis,
        "score": score,
        "model": model,
        "part_errors": part_errors,
        "coverage": coverage_map,
        "warnings": warnings,
    }


async def regenerate_single_part(
    *,
    job_id: str,
    job_dir: Path,
    part_id: str,
    client: GeminiClient,
    image_model: str,
) -> dict[str, Any]:
    """Regenerate one part (re-splitting eyes when eyes/eye_left/eye_right), then rebuild model."""
    meta_path = job_dir / "pipeline_meta.json"
    analysis_path = job_dir / "analysis.json"
    input_path = job_dir / "input.png"
    head_path = job_dir / "head.png"
    parts_dir = job_dir / "parts"
    keyed_dir = job_dir / "keyed"
    thumbs_dir = job_dir / "thumbs"
    model_dir = job_dir / "model"

    if not (meta_path.exists() and analysis_path.exists() and input_path.exists()):
        raise FileNotFoundError("Job artifacts required for regeneration are missing")

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    analysis = json.loads(analysis_path.read_text(encoding="utf-8"))
    canvas_size = (int(meta["canvas_size"][0]), int(meta["canvas_size"][1]))
    pad_color = (int(meta["pad_color"][0]), int(meta["pad_color"][1]), int(meta["pad_color"][2]))
    head_box_px = tuple(int(v) for v in meta["head_box_px"])
    assert len(head_box_px) == 4
    key_name = str(meta["key_name"])
    hex_key = str(meta["hex_key"])
    ratio = str(meta["ratio"])

    target_raw_part = "eyes" if part_id in ("eyes", "eye_left", "eye_right") else part_id

    present = _extract_present_parts(analysis)
    specs = {s.part_id: s for s in plan_part_jobs(analysis)}
    if target_raw_part in specs:
        spec = specs[target_raw_part]
    else:
        special = build_special_descriptions(present)
        desc = special.get(target_raw_part) or present.get(target_raw_part) or target_raw_part
        spec = PartSpec(
            part_id=target_raw_part,
            is_head_part=(target_raw_part in HEAD_PARTS),
            prompt_line=f"Requested part: {target_raw_part} = {desc}",
            exclusion_line=build_exclusion_clause(target_raw_part, present),
        )

    common_prompt = build_common_part_prompt(hex_key)
    img, opaque, cov = await _generate_and_key_part(
        client,
        image_model=image_model,
        spec=spec,
        common_prompt=common_prompt,
        input_path=input_path,
        head_path=head_path,
        ratio=ratio,
        canvas_size=canvas_size,
        head_box_px=head_box_px,
        key_name=key_name,
        parts_dir=parts_dir,
        keyed_dir=keyed_dir,
        thumbs_dir=thumbs_dir,
    )

    if target_raw_part == "eyes":
        eye_left, eye_right, _pix, _cov = split_eyes(img, analysis.get("keypoints") or {}, canvas_size)
        eye_left.save(keyed_dir / "eye_left.png", format="PNG")
        eye_right.save(keyed_dir / "eye_right.png", format="PNG")
        _save_thumbnail(eye_left, thumbs_dir / "eye_left.png")
        _save_thumbnail(eye_right, thumbs_dir / "eye_right.png")

    # Reload all keyed layers on disk and rebuild recomposed + model.json
    keyed_layers: dict[str, Image.Image] = {}
    for png in sorted(keyed_dir.glob("*.png")):
        pid = png.stem
        with Image.open(png) as opened:
            keyed_layers[pid] = opened.convert("RGBA")

    if "eye_left" in keyed_layers or "eye_right" in keyed_layers:
        keyed_layers.pop("eyes", None)

    with Image.open(input_path) as opened:
        input_img = opened.convert("RGB")

    recomposed = recompose_layers(keyed_layers, canvas_size, pad_color=pad_color, order=PART_ORDER)
    recomposed.save(job_dir / "recomposed.png", format="PNG")
    score = score_recomposition(input_img, recomposed, keyed_layers)
    model = export_model(
        input_img,
        analysis,
        keyed_layers,
        model_dir,
        pad_color=pad_color,
        recomposed_img=recomposed,
    )

    # Re-evaluate duplicate warnings after regeneration
    current_dups = detect_duplicated_layers(keyed_layers)
    updated_warnings = [
        {
            "part": d.lower_part,
            "duplicatedPart": d.upper_part,
            "share": d.share,
            "afterShare": d.share,
            "fixed": False,
        }
        for d in current_dups
    ]

    return {
        "jobId": job_id,
        "regeneratedPart": target_raw_part,
        "opaquePixels": opaque,
        "coverage": cov,
        "score": score,
        "model": model,
        "warnings": updated_warnings,
    }
