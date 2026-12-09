"""Kirie pipeline subpackage."""

from kirie.pipeline.duplicates import DuplicateOverlap, compute_duplicate_share, detect_duplicated_layers
from kirie.pipeline.exporter import crop_to_rect, directory_size_bytes, export_model
from kirie.pipeline.keying import choose_key_color, count_opaque_pixels, key_out
from kirie.pipeline.normalize import NormalizedImage, compute_head_crop_box, make_head_crop, normalize_image
from kirie.pipeline.placement import PlacedPart, place_part, split_eyes
from kirie.pipeline.recompose import recompose_layers, score_recomposition
from kirie.pipeline.runner import NonRiggableError, PartSpec, plan_part_jobs, regenerate_single_part, run_pipeline

__all__ = [
    "DuplicateOverlap",
    "NonRiggableError",
    "NormalizedImage",
    "PartSpec",
    "PlacedPart",
    "choose_key_color",
    "compute_duplicate_share",
    "compute_head_crop_box",
    "count_opaque_pixels",
    "crop_to_rect",
    "detect_duplicated_layers",
    "directory_size_bytes",
    "export_model",
    "key_out",
    "make_head_crop",
    "normalize_image",
    "place_part",
    "plan_part_jobs",
    "recompose_layers",
    "regenerate_single_part",
    "run_pipeline",
    "score_recomposition",
    "split_eyes",
]
