"""Unit tests for key color choice, chroma keying, unmixing, and despill."""

from __future__ import annotations

import numpy as np

from kirie.pipeline.keying import choose_key_color, count_opaque_pixels, key_out


def test_choose_key_color_avoids_dominant_colors() -> None:
    green_img = np.zeros((64, 64, 3), dtype=np.uint8)
    green_img[..., 1] = 240
    key_name, _, _ = choose_key_color(green_img)
    assert key_name in ("magenta", "blue")
    assert key_name != "green"

    magenta_img = np.zeros((64, 64, 3), dtype=np.uint8)
    magenta_img[..., 0] = 245
    magenta_img[..., 2] = 245
    key_name2, _, _ = choose_key_color(magenta_img)
    assert key_name2 == "green"

    blue_img = np.zeros((64, 64, 3), dtype=np.uint8)
    blue_img[..., 2] = 250
    key_name3, _, _ = choose_key_color(blue_img)
    assert key_name3 != "blue"


def test_key_out_green_opaque_dark_hair_and_unmixed_edge() -> None:
    img = np.zeros((3, 3, 3), dtype=np.float32)
    # Pure green key background
    img[:, :] = (0.0, 255.0, 0.0)
    # Dark hair pixel: must stay fully opaque and preserve dark color
    dark_hair = np.array([18.0, 16.0, 24.0], dtype=np.float32)
    img[0, 0] = dark_hair
    # Semi-transparent edge pixel: ~75% dark-warm edge blended with ~25% pure green
    # Blended ~ (90, 150, 60) -> excess = 60 -> alpha = 0.5
    true_fg = np.array([120.0, 115.0, 80.0], dtype=np.float32)
    img[1, 1] = 0.75 * true_fg + 0.25 * np.array([0.0, 255.0, 0.0], dtype=np.float32)

    fg, alpha = key_out(img, "green")

    # Background pixels completely keyed out
    assert alpha[2, 2] == 0.0
    assert np.all(fg[2, 2] == 0.0)

    # Dark hair remains opaque and uncorrupted
    assert alpha[0, 0] == 1.0
    assert np.allclose(fg[0, 0], dark_hair, atol=1.0)

    # Semi-transparent edge has intermediate alpha and green spill removed via unmix + despill
    assert 0.35 < alpha[1, 1] < 0.75
    assert fg[1, 1, 0] > img[1, 1, 0]  # foreground unmixed brighter than blended RGB
    assert fg[1, 1, 1] <= max(fg[1, 1, 0], fg[1, 1, 2]) + 1e-4  # despilled


def test_key_out_magenta_opaque_dark_hair_and_unmixed_edge() -> None:
    img = np.zeros((3, 3, 3), dtype=np.float32)
    img[:, :] = (255.0, 0.0, 255.0)
    dark_hair = np.array([20.0, 22.0, 28.0], dtype=np.float32)
    img[0, 0] = dark_hair
    # Semi-transparent edge pixel: neutral warm gray blended with magenta
    # Blended ~ (136.25, 75, 136.25) -> excess = 61.25 -> alpha ~ 0.49
    true_fg = np.array([100.0, 100.0, 100.0], dtype=np.float32)
    img[1, 1] = 0.75 * true_fg + 0.25 * np.array([255.0, 0.0, 255.0], dtype=np.float32)

    fg, alpha = key_out(img, "magenta")

    assert alpha[2, 2] == 0.0
    assert alpha[0, 0] == 1.0
    assert np.allclose(fg[0, 0], dark_hair, atol=1.0)
    assert 0.35 < alpha[1, 1] < 0.75
    # Unmixed green channel rises above the blended value, and magenta spill is removed
    assert fg[1, 1, 1] > img[1, 1, 1]
    assert min(fg[1, 1, 0], fg[1, 1, 2]) <= fg[1, 1, 1] + 1e-4


def test_key_out_blue_and_count_opaque_pixels() -> None:
    img = np.zeros((4, 4, 3), dtype=np.float32)
    img[:, :] = (0.0, 0.0, 255.0)
    img[1:3, 1:3] = (230.0, 190.0, 160.0)
    fg, alpha = key_out(img, "blue")
    assert count_opaque_pixels(alpha) == 4
    assert alpha[0, 0] == 0.0
    assert np.allclose(fg[1, 1], (230.0, 190.0, 160.0), atol=1.0)
