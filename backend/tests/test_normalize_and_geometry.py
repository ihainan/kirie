"""Unit tests for normalization, head crop, eye split, rect cropping, and model.json export."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

from kirie.constants import FLATTEN_BG
from kirie.pipeline.exporter import crop_to_rect, export_model
from kirie.pipeline.normalize import compute_head_crop_box, normalize_image
from kirie.pipeline.placement import split_eyes


def test_normalize_flattens_alpha_pads_and_caps_size() -> None:
    # 100x200 RGBA with transparent border and opaque center
    rgba = Image.new("RGBA", (100, 200), (0, 0, 0, 0))
    for y in range(40, 160):
        for x in range(20, 80):
            rgba.putpixel((x, y), (40, 50, 60, 255))

    norm = normalize_image(rgba)
    assert norm.image.mode == "RGB"
    # Aspect ratio 0.5 is closest to 9:16 (0.5625)
    assert norm.ratio == "9:16"
    assert norm.pad_color == FLATTEN_BG
    # Corner was transparent -> flattened to FLATTEN_BG
    assert norm.image.getpixel((0, 0)) == FLATTEN_BG

    # Oversized image capped at 2048 on the long side
    big = Image.new("RGB", (3000, 4000), (180, 170, 160))
    norm_big = normalize_image(big)
    assert max(norm_big.canvas_size) == 2048
    assert norm_big.ratio == "3:4"


def test_head_crop_box_square_and_clamped() -> None:
    box = compute_head_crop_box((1000, 1000), [0.0, 0.0, 0.2, 0.2], margin=1.25)
    assert box == (0, 0, 250, 250)

    box_right = compute_head_crop_box((1000, 1000), [0.85, 0.85, 1.0, 1.0], margin=1.25)
    assert box_right[2] <= 1000
    assert box_right[3] <= 1000
    assert (box_right[2] - box_right[0]) == (box_right[3] - box_right[1])


def test_split_eyes_character_left_is_viewer_right() -> None:
    arr = np.zeros((100, 200, 4), dtype=np.uint8)
    # Viewer's left (x=50..60) = character's right eye
    arr[40:50, 50:60] = (200, 30, 30, 255)
    # Viewer's right (x=140..150) = character's left eye
    arr[40:50, 140:150] = (30, 30, 200, 255)
    eyes = Image.fromarray(arr, "RGBA")

    kp = {"eye_left_center": [0.725, 0.45], "eye_right_center": [0.275, 0.45]}
    eye_left, eye_right, pix, _ = split_eyes(eyes, kp, (200, 100))

    assert pix["eye_left"] == 100
    assert pix["eye_right"] == 100
    l_arr = np.asarray(eye_left)
    r_arr = np.asarray(eye_right)
    # eye_left must only have pixels on viewer's right (blue)
    assert l_arr[:, :100, 3].sum() == 0
    assert l_arr[45, 145, 2] == 200
    # eye_right must only have pixels on viewer's left (red)
    assert r_arr[:, 100:, 3].sum() == 0
    assert r_arr[45, 55, 0] == 200


def test_crop_to_rect_adds_4px_margin_clamped() -> None:
    arr = np.zeros((100, 100, 4), dtype=np.uint8)
    arr[20:40, 30:60] = (120, 130, 140, 255)
    cropped = crop_to_rect(Image.fromarray(arr, "RGBA"), margin=4)
    assert cropped is not None
    img, rect = cropped
    assert rect == [26, 16, 38, 28]
    assert img.size == (38, 28)

    # Edge clamp
    arr2 = np.zeros((50, 50, 4), dtype=np.uint8)
    arr2[0:5, 0:5] = (255, 255, 255, 255)
    cropped2 = crop_to_rect(Image.fromarray(arr2, "RGBA"), margin=4)
    assert cropped2 is not None
    assert cropped2[1] == [0, 0, 9, 9]

    # Empty returns None
    empty = Image.new("RGBA", (50, 50), (0, 0, 0, 0))
    assert crop_to_rect(empty) is None


def test_export_model_schema_and_tail_root_fallback(tmp_path: Path) -> None:
    canvas = Image.new("RGB", (300, 400), (220, 220, 220))
    layers: dict[str, Image.Image] = {}

    def _rect_layer(x0: int, y0: int, x1: int, y1: int, color: tuple[int, int, int]) -> Image.Image:
        arr = np.zeros((400, 300, 4), dtype=np.uint8)
        arr[y0:y1, x0:x1] = (*color, 255)
        return Image.fromarray(arr, "RGBA")

    layers["hair_tail_left"] = _rect_layer(200, 100, 260, 300, (30, 30, 40))
    layers["body"] = _rect_layer(80, 160, 220, 390, (50, 60, 100))
    layers["face_base"] = _rect_layer(100, 60, 200, 160, (240, 210, 195))
    layers["eye_left"] = _rect_layer(160, 100, 180, 115, (180, 30, 30))
    layers["eye_right"] = _rect_layer(120, 100, 140, 115, (180, 30, 30))
    layers["eyes_closed"] = _rect_layer(120, 105, 180, 112, (20, 20, 20))
    layers["mouth"] = _rect_layer(140, 135, 160, 142, (160, 80, 80))
    layers["mouth_open"] = _rect_layer(140, 132, 160, 148, (180, 60, 70))
    layers["front_hair"] = _rect_layer(90, 40, 210, 130, (25, 25, 35))

    analysis = {
        "riggable": True,
        "head_box": [0.3, 0.1, 0.7, 0.45],
        "keypoints": {
            "head_pivot": [0.5, 0.4],
            "eye_left_center": [0.56, 0.27],
            "eye_right_center": [0.44, 0.27],
            "mouth_center": [0.5, 0.35],
            "neck_base": [0.5, 0.42],
            "chest_center": [0.5, 0.6],
        },
    }

    out_dir = tmp_path / "model"
    model = export_model(canvas, analysis, layers, out_dir)
    loaded = json.loads((out_dir / "model.json").read_text(encoding="utf-8"))
    assert loaded == model
    assert loaded["format"] == "kirie-model"
    assert loaded["version"] == 1
    assert loaded["canvas"] == {"width": 300, "height": 400}
    assert loaded["headBox"] == [90.0, 40.0, 210.0, 180.0]

    parts_by_id = {p["id"]: p for p in loaded["parts"]}
    assert parts_by_id["front_hair"]["depth"] == 0.8
    assert parts_by_id["front_hair"]["order"] == 13
    assert parts_by_id["eyes_closed"]["variantOf"] == ["eye_left", "eye_right"]
    assert parts_by_id["mouth_open"]["variantOf"] == "mouth"

    # hair_tail_left_root fallback: top center of hair_tail_left rect
    tail_rect = parts_by_id["hair_tail_left"]["rect"]
    assert loaded["keypoints"]["hair_tail_left_root"] == [tail_rect[0] + tail_rect[2] / 2.0, float(tail_rect[1])]
    assert "hair_tail_left" in loaded["physics"]
    assert (out_dir / "preview.png").is_file()
    assert (out_dir / "input.png").is_file()
    for p in loaded["parts"]:
        assert (out_dir / p["file"]).is_file()
