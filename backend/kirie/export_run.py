"""CLI to convert a probe run directory (like .brief/demo-run) into a Kirie model directory."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from PIL import Image

from kirie.pipeline.exporter import directory_size_bytes, export_model

DEMO_MAX_BYTES = 6 * 1024 * 1024
DEMO_FALLBACK_MAX_SIDE = 1536


def export_run_directory(
    run_dir: Path | str,
    out_dir: Path | str,
    *,
    demo: bool = False,
    max_side: int | None = None,
    max_size_bytes: int = DEMO_MAX_BYTES,
) -> dict:
    """Convert a probe run directory into a Kirie v1 model directory."""
    run_path = Path(run_dir)
    out_path = Path(out_dir)

    input_path = run_path / "input.png"
    analysis_path = run_path / "analysis.json"
    keyed_dir = run_path / "keyed"

    if not input_path.exists():
        raise FileNotFoundError(f"Missing input.png in {run_path}")
    if not analysis_path.exists():
        raise FileNotFoundError(f"Missing analysis.json in {run_path}")
    if not keyed_dir.is_dir():
        raise FileNotFoundError(f"Missing keyed/ directory in {run_path}")

    analysis = json.loads(analysis_path.read_text(encoding="utf-8"))
    with Image.open(input_path) as opened:
        input_img = opened.convert("RGB")

    recomposed_img: Image.Image | None = None
    recomposed_path = run_path / "recomposed.png"
    if recomposed_path.exists():
        with Image.open(recomposed_path) as opened:
            recomposed_img = opened.convert("RGB")

    keyed_layers: dict[str, Image.Image] = {}
    for png in sorted(keyed_dir.glob("*.png")):
        with Image.open(png) as opened:
            keyed_layers[png.stem] = opened.convert("RGBA")

    model = export_model(
        input_img,
        analysis,
        keyed_layers,
        out_path,
        recomposed_img=recomposed_img,
        max_side=max_side,
        optimize_png=True,
    )

    total_bytes = directory_size_bytes(out_path)
    if demo and max_side is None and total_bytes > max_size_bytes:
        model = export_model(
            input_img,
            analysis,
            keyed_layers,
            out_path,
            recomposed_img=recomposed_img,
            max_side=DEMO_FALLBACK_MAX_SIDE,
            optimize_png=True,
        )
        total_bytes = directory_size_bytes(out_path)

    return {"model": model, "total_bytes": total_bytes}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Convert a Kirie probe run directory into a Kirie v1 model.")
    parser.add_argument("run_dir", help="Path to the probe run directory (containing input.png, analysis.json, keyed/)")
    parser.add_argument("out_dir", help="Destination model directory")
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Demo mode: downscale canvas to 1536 px on the long side if optimized export exceeds 6 MB",
    )
    parser.add_argument("--max-side", type=int, default=None, help="Optional max canvas long side in pixels")
    args = parser.parse_args(argv)

    result = export_run_directory(args.run_dir, args.out_dir, demo=args.demo, max_side=args.max_side)
    model = result["model"]
    mb = result["total_bytes"] / (1024 * 1024)
    print(
        f"Exported {len(model['parts'])} parts ({model['canvas']['width']}x{model['canvas']['height']}) "
        f"to {args.out_dir} ({mb:.2f} MB)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
