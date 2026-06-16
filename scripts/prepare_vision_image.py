#!/usr/bin/env python3
from __future__ import annotations

import argparse
import io
from pathlib import Path

from PIL import Image, ImageOps


DEFAULT_MAX_EDGE = 1024
DEFAULT_MAX_BYTES = 512 * 1024
DEFAULT_JPEG_QUALITY = 85
MIN_JPEG_QUALITY = 45


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Downscale and recompress an image to a size that is safer for local VLM "
            "requests (for example vLLM with 16k context)."
        )
    )
    parser.add_argument("input", type=Path, help="Input image path")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Output image path. Default: <input>.vlm.jpg",
    )
    parser.add_argument(
        "--max-edge",
        type=int,
        default=DEFAULT_MAX_EDGE,
        help=f"Maximum width or height in pixels. Default: {DEFAULT_MAX_EDGE}",
    )
    parser.add_argument(
        "--max-bytes",
        type=int,
        default=DEFAULT_MAX_BYTES,
        help=f"Maximum output file size in bytes. Default: {DEFAULT_MAX_BYTES}",
    )
    parser.add_argument(
        "--quality",
        type=int,
        default=DEFAULT_JPEG_QUALITY,
        help=f"Initial JPEG quality. Default: {DEFAULT_JPEG_QUALITY}",
    )
    return parser.parse_args()


def _default_output_path(input_path: Path) -> Path:
    return input_path.with_suffix("") .with_name(f"{input_path.stem}.vlm").with_suffix(".jpg")


def _load_image(path: Path) -> Image.Image:
    image = Image.open(path)
    image = ImageOps.exif_transpose(image)
    if image.mode not in {"RGB", "L"}:
        background = Image.new("RGB", image.size, (255, 255, 255))
        if "A" in image.getbands():
            background.paste(image, mask=image.getchannel("A"))
        else:
            background.paste(image)
        image = background
    elif image.mode == "L":
        image = image.convert("RGB")
    return image


def _resize(image: Image.Image, max_edge: int) -> Image.Image:
    width, height = image.size
    longest = max(width, height)
    if longest <= max_edge:
        return image
    scale = max_edge / float(longest)
    resized = image.resize(
        (max(1, int(width * scale)), max(1, int(height * scale))),
        Image.Resampling.LANCZOS,
    )
    return resized


def _encode_jpeg(image: Image.Image, *, quality: int) -> bytes:
    buf = io.BytesIO()
    image.save(
        buf,
        format="JPEG",
        quality=quality,
        optimize=True,
        progressive=True,
    )
    return buf.getvalue()


def prepare_image(input_path: Path, output_path: Path, *, max_edge: int, max_bytes: int, quality: int) -> dict[str, int]:
    image = _load_image(input_path)
    original_width, original_height = image.size
    image = _resize(image, max_edge=max_edge)
    resized_width, resized_height = image.size

    current_quality = quality
    encoded = _encode_jpeg(image, quality=current_quality)

    while len(encoded) > max_bytes and current_quality > MIN_JPEG_QUALITY:
        current_quality -= 5
        encoded = _encode_jpeg(image, quality=current_quality)

    while len(encoded) > max_bytes and max(image.size) > 512:
        image = _resize(image, max_edge=max(512, int(max(image.size) * 0.85)))
        resized_width, resized_height = image.size
        current_quality = min(current_quality, 75)
        encoded = _encode_jpeg(image, quality=current_quality)
        while len(encoded) > max_bytes and current_quality > MIN_JPEG_QUALITY:
            current_quality -= 5
            encoded = _encode_jpeg(image, quality=current_quality)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(encoded)

    return {
        "original_width": original_width,
        "original_height": original_height,
        "output_width": resized_width,
        "output_height": resized_height,
        "output_bytes": len(encoded),
        "quality": current_quality,
    }


def main() -> int:
    args = parse_args()
    input_path: Path = args.input.expanduser().resolve()
    if not input_path.exists():
        raise SystemExit(f"Input image not found: {input_path}")

    output_path = (args.output.expanduser().resolve() if args.output else _default_output_path(input_path))
    stats = prepare_image(
        input_path,
        output_path,
        max_edge=args.max_edge,
        max_bytes=args.max_bytes,
        quality=args.quality,
    )

    print(f"input={input_path}")
    print(f"output={output_path}")
    print(
        "result="
        f"{stats['original_width']}x{stats['original_height']} -> "
        f"{stats['output_width']}x{stats['output_height']}, "
        f"{stats['output_bytes']} bytes, jpeg_quality={stats['quality']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
