"""Unit tests for cross-layer prompt exclusions and post-keying duplicate detection."""

from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw

from kirie.constants import DUPLICATE_OVERLAP_THRESHOLD
from kirie.pipeline.duplicates import compute_duplicate_share, detect_duplicated_layers
from kirie.pipeline.runner import plan_part_jobs


def test_prompt_exclusions_name_other_present_parts() -> None:
    analysis = {
        "parts": [
            {"id": "back_hair", "desc": "dark shoulder-length hair behind head"},
            {"id": "hair_tail_left", "desc": "left twin tail"},
            {"id": "body", "desc": "navy hoodie torso and sleeves"},
            {"id": "headwear", "desc": "penguin hood with yellow badge"},
            {"id": "front_object", "desc": "both hands holding hood strings"},
            {"id": "back_object", "desc": "backpack straps"},
            {"id": "face_base", "desc": "pale face skin"},
            {"id": "front_hair", "desc": "bangs with cyan highlight"},
        ]
    }
    specs = {s.part_id: s for s in plan_part_jobs(analysis)}

    body_prompt = specs["body"].prompt_line + "\n" + specs["body"].exclusion_line
    assert "These are separate layers and must NOT appear in this image:" in body_prompt
    assert "headwear = penguin hood with yellow badge" in body_prompt
    assert "hoods count as headwear even when attached to clothing" in body_prompt
    assert "front_object = both hands holding hood strings" in body_prompt
    assert "back_object = backpack straps" in body_prompt
    assert "back_hair = dark shoulder-length hair behind head" in body_prompt

    back_hair_prompt = specs["back_hair"].prompt_line + "\n" + specs["back_hair"].exclusion_line
    assert "headwear = penguin hood with yellow badge" in back_hair_prompt
    assert "hair_tail_left = left twin tail" in back_hair_prompt
    assert "front_hair = bangs with cyan highlight" in back_hair_prompt


def test_duplicate_detection_flags_body_with_headwear_and_ignores_edge_band() -> None:
    size = (200, 200)
    # Headwear is a solid 80x80 penguin hood block in upper center
    headwear = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(headwear).rectangle((60, 20, 140, 100), fill=(40, 50, 90, 255))

    # Body erroneously includes the exact same 80x80 hood block + torso below
    body_dup = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(body_dup)
    d.rectangle((60, 20, 140, 100), fill=(42, 51, 88, 255))  # color diff < 12
    d.rectangle((50, 100, 150, 190), fill=(30, 80, 140, 255))

    # Clean body has only torso (only touches a 3px overlap strip along the hood edge)
    body_clean = Image.new("RGBA", size, (0, 0, 0, 0))
    d2 = ImageDraw.Draw(body_clean)
    d2.rectangle((60, 97, 140, 100), fill=(40, 50, 90, 255))  # inside 6px edge band -> ignored
    d2.rectangle((50, 100, 150, 190), fill=(30, 80, 140, 255))

    share_dup = compute_duplicate_share(body_dup, headwear)
    assert share_dup > DUPLICATE_OVERLAP_THRESHOLD
    findings = detect_duplicated_layers({"body": body_dup, "headwear": headwear})
    assert len(findings) == 1
    assert findings[0].lower_part == "body"
    assert findings[0].upper_part == "headwear"

    share_clean = compute_duplicate_share(body_clean, headwear)
    assert share_clean == 0.0
    assert detect_duplicated_layers({"body": body_clean, "headwear": headwear}) == []


def test_duplicate_detection_ignores_back_hair_under_bangs_with_different_strand_detail() -> None:
    """Black hair under black bangs with different completed strand shading must not trigger."""
    h, w = 200, 200
    back_arr = np.zeros((h, w, 4), dtype=np.uint8)
    front_arr = np.zeros((h, w, 4), dtype=np.uint8)

    # Back hair: smooth darker base mass behind the bangs (values ~18..28)
    back_arr[30:150, 40:160] = (20, 18, 26, 255)

    # Front bangs: dark hair with distinct strand highlights and sheen (values ~40..75, diff >= 12)
    yy, xx = np.mgrid[40:120, 50:150]
    strand = ((xx % 8) < 4).astype(np.int32)
    front_arr[40:120, 50:150, 0] = (38 + strand * 24).astype(np.uint8)
    front_arr[40:120, 50:150, 1] = (34 + strand * 22).astype(np.uint8)
    front_arr[40:120, 50:150, 2] = (46 + strand * 26).astype(np.uint8)
    front_arr[40:120, 50:150, 3] = 255

    back_hair = Image.fromarray(back_arr, "RGBA")
    front_hair = Image.fromarray(front_arr, "RGBA")

    share = compute_duplicate_share(back_hair, front_hair)
    assert share <= DUPLICATE_OVERLAP_THRESHOLD
    assert detect_duplicated_layers({"back_hair": back_hair, "front_hair": front_hair}) == []


def test_duplicate_detection_excludes_background_variants_and_facial_feature_pairs() -> None:
    size = (120, 120)
    solid = Image.new("RGBA", size, (100, 80, 90, 255))
    # Identical layers in excluded categories must not trigger
    layers = {
        "background": solid,
        "eye_left": solid,
        "eye_right": solid,
        "eyes_closed": solid,
        "brows": solid,
        "mouth": solid,
        "mouth_open": solid,
    }
    assert detect_duplicated_layers(layers) == []
