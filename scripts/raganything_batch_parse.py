from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from raganything.batch_parser import BatchParser


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Batch parse documents with RAG-Anything")
    parser.add_argument("paths", nargs="+", help="Input files or directories to parse")
    parser.add_argument("--output", "-o", required=True, help="Output directory")
    parser.add_argument("--parser", default="mineru", help="Parser: mineru, docling, or paddleocr")
    parser.add_argument("--method", choices=["auto", "txt", "ocr"], default="auto", help="Parse method")
    parser.add_argument("--workers", type=int, default=2, help="Parallel workers")
    parser.add_argument("--timeout", type=int, default=600, help="Timeout per file in seconds")
    parser.add_argument("--no-progress", action="store_true", help="Disable progress bar")
    parser.add_argument("--non-recursive", action="store_true", help="Do not recurse into directories")
    parser.add_argument("--dry-run", action="store_true", help="List files without parsing")
    parser.add_argument("--skip-installation-check", action="store_true", help="Skip parser installation check")
    parser.add_argument("--lang", help="OCR language hint, e.g. vi, en")
    parser.add_argument(
        "--backend",
        choices=[
            "pipeline",
            "hybrid-auto-engine",
            "hybrid-http-client",
            "vlm-auto-engine",
            "vlm-http-client",
        ],
        help="MinerU backend",
    )
    parser.add_argument("--device", help="Inference device, e.g. cpu, cuda, cuda:0")
    parser.add_argument("--source", choices=["huggingface", "modelscope", "local"], help="Model source")
    parser.add_argument("--start-page", type=int, help="Start page for PDF parsing (0-based)")
    parser.add_argument("--end-page", type=int, help="End page for PDF parsing (0-based)")
    parser.add_argument("--no-formula", action="store_true", help="Disable formula parsing")
    parser.add_argument("--no-table", action="store_true", help="Disable table parsing")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )

    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    batch_parser = BatchParser(
        parser_type=args.parser,
        max_workers=args.workers,
        show_progress=not args.no_progress,
        timeout_per_file=args.timeout,
        skip_installation_check=args.skip_installation_check,
    )

    extra_kwargs: dict[str, object] = {
        "formula": not args.no_formula,
        "table": not args.no_table,
    }
    if args.lang:
        extra_kwargs["lang"] = args.lang
    if args.backend:
        extra_kwargs["backend"] = args.backend
    if args.device:
        extra_kwargs["device"] = args.device
    if args.source:
        extra_kwargs["source"] = args.source
    if args.start_page is not None:
        extra_kwargs["start_page"] = args.start_page
    if args.end_page is not None:
        extra_kwargs["end_page"] = args.end_page

    result = batch_parser.process_batch(
        file_paths=args.paths,
        output_dir=str(output_dir),
        parse_method=args.method,
        recursive=not args.non_recursive,
        dry_run=args.dry_run,
        **extra_kwargs,
    )

    print()
    print(result.summary())

    if result.failed_files:
        print("\nFailed files:")
        for path in result.failed_files[:20]:
            print(f"  - {path}")
        if len(result.failed_files) > 20:
            print(f"  ... and {len(result.failed_files) - 20} more")

    if result.errors:
        print("\nSample errors:")
        for path, message in list(result.errors.items())[:10]:
            print(f"  - {path}: {message}")

    return 1 if result.failed_files and not args.dry_run else 0


if __name__ == "__main__":
    sys.exit(main())
