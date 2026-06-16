#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from typing import Any


DEFAULT_REPORTS_DIR = Path("data/reports/raganything")
DEFAULT_OUTPUT = Path("data/reports/raganything_corpus.jsonl")
DEFAULT_METRICS_OUTPUT = Path("data/reports/raganything_corpus_metrics.json")

LOW_VALUE_TYPES = {
    "page_number",
    "footer",
    "page_footnote",
    "ref_text",
}
STRUCTURAL_TYPES = {
    "text",
    "list",
    "table",
    "image",
    "chart",
    "equation",
    "aside_text",
    "header",
}


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        if data and data.strip():
            self.parts.append(data.strip())

    def text(self) -> str:
        return normalize_space(" ".join(self.parts))


def normalize_space(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def slugify(value: str, fallback: str = "doc") -> str:
    text = re.sub(r"[^a-zA-Z0-9]+", "-", value.lower()).strip("-")
    return text or fallback


def html_to_text(value: str | None) -> str:
    if not value:
        return ""
    parser = _HTMLTextExtractor()
    parser.feed(value)
    return parser.text()


def load_content_list(path: Path) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError(f"{path}: expected JSON list")
    return [item for item in payload if isinstance(item, dict)]


def extract_item_text(item: dict[str, Any]) -> str:
    item_type = str(item.get("type") or "")
    if item_type in {"text", "header", "footer", "page_number", "aside_text", "ref_text", "page_footnote"}:
        return normalize_space(item.get("text"))

    if item_type == "list":
        values = item.get("list_items") or item.get("text") or []
        if isinstance(values, list):
            return normalize_space("; ".join(str(value) for value in values))
        return normalize_space(values)

    if item_type == "table":
        parts: list[str] = []
        caption = item.get("table_caption") or []
        footnote = item.get("table_footnote") or []
        if isinstance(caption, list):
            parts.extend(str(value) for value in caption)
        elif caption:
            parts.append(str(caption))
        body = html_to_text(item.get("table_body"))
        if body:
            parts.append(body)
        if isinstance(footnote, list):
            parts.extend(str(value) for value in footnote)
        elif footnote:
            parts.append(str(footnote))
        return normalize_space(" ".join(parts))

    if item_type == "image":
        parts = []
        caption = item.get("image_caption") or []
        footnote = item.get("image_footnote") or []
        if isinstance(caption, list):
            parts.extend(str(value) for value in caption)
        elif caption:
            parts.append(str(caption))
        if isinstance(footnote, list):
            parts.extend(str(value) for value in footnote)
        elif footnote:
            parts.append(str(footnote))
        if not parts and item.get("img_path"):
            parts.append(f"Image: {item['img_path']}")
        return normalize_space(" ".join(parts))

    return normalize_space(item.get("text") or item.get("content") or "")


def find_content_lists(reports_dir: Path) -> list[Path]:
    return sorted(reports_dir.rglob("*_content_list.json"))


def infer_doc_title(items: list[dict[str, Any]], path: Path) -> str:
    for item in items:
        if item.get("type") == "text" and item.get("text_level") == 1:
            text = normalize_space(item.get("text"))
            if text:
                return text
    return path.stem.replace("_content_list", "").replace("-", " ").strip()


def update_heading_stack(stack: list[str], item: dict[str, Any], text: str) -> list[str]:
    level = item.get("text_level")
    if not isinstance(level, int) or level < 1 or not text:
        return stack
    next_stack = stack[: max(level - 1, 0)]
    next_stack.append(text)
    return next_stack


def record_is_low_value(item: dict[str, Any], text: str) -> bool:
    item_type = str(item.get("type") or "")
    if item_type in LOW_VALUE_TYPES:
        return True
    if item_type == "text" and len(text) <= 2:
        return True
    if item_type == "header" and len(text) < 20:
        return True
    return False


def build_records_for_doc(
    path: Path,
    reports_dir: Path,
    min_text_chars: int,
    include_low_value: bool,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    items = load_content_list(path)
    doc_title = infer_doc_title(items, path)
    doc_slug = slugify(path.parent.parent.name or path.stem)
    source_doc = path.name.replace("_content_list.json", "")
    heading_stack: list[str] = []
    records: list[dict[str, Any]] = []
    type_counts = Counter(str(item.get("type") or "unknown") for item in items)
    pages = {
        int(item["page_idx"])
        for item in items
        if isinstance(item.get("page_idx"), int)
    }
    skipped_low_value = 0
    skipped_short = 0

    for idx, item in enumerate(items):
        item_type = str(item.get("type") or "unknown")
        text = extract_item_text(item)
        heading_stack = update_heading_stack(heading_stack, item, text)
        is_low_value = record_is_low_value(item, text)

        if item_type not in STRUCTURAL_TYPES and not include_low_value:
            skipped_low_value += 1
            continue
        if is_low_value and not include_low_value:
            skipped_low_value += 1
            continue
        if len(text) < min_text_chars and item_type not in {"image", "table", "chart", "equation"}:
            skipped_short += 1
            continue

        record = {
            "record_id": f"{doc_slug}:{idx}",
            "doc_id": doc_slug,
            "doc_title": doc_title,
            "source_doc": source_doc,
            "source_path": str(path.relative_to(reports_dir)),
            "item_index": idx,
            "item_type": item_type,
            "page_idx": item.get("page_idx"),
            "heading_path": heading_stack,
            "heading": heading_stack[-1] if heading_stack else None,
            "text": text,
            "text_chars": len(text),
            "is_low_value": is_low_value,
            "metadata": {
                key: item.get(key)
                for key in (
                    "text_level",
                    "img_path",
                    "table_caption",
                    "image_caption",
                    "table_footnote",
                    "image_footnote",
                )
                if key in item
            },
        }
        records.append(record)

    metrics = {
        "doc_id": doc_slug,
        "doc_title": doc_title,
        "source_path": str(path.relative_to(reports_dir)),
        "elements_seen": len(items),
        "records_written": len(records),
        "pages_estimated": len(pages),
        "type_counts_seen": dict(type_counts),
        "type_counts_written": dict(Counter(record["item_type"] for record in records)),
        "chars_written": sum(record["text_chars"] for record in records),
        "heading_elements": sum(1 for item in items if isinstance(item.get("text_level"), int)),
        "table_elements": type_counts.get("table", 0),
        "image_elements": type_counts.get("image", 0),
        "skipped_low_value": skipped_low_value,
        "skipped_short": skipped_short,
    }
    return records, metrics


def build_corpus(
    reports_dir: Path,
    output: Path,
    metrics_output: Path,
    min_text_chars: int,
    include_low_value: bool,
) -> dict[str, Any]:
    content_lists = find_content_lists(reports_dir)
    output.parent.mkdir(parents=True, exist_ok=True)
    metrics_output.parent.mkdir(parents=True, exist_ok=True)

    all_metrics: list[dict[str, Any]] = []
    total_type_counts_seen: Counter[str] = Counter()
    total_type_counts_written: Counter[str] = Counter()
    records_written = 0

    with output.open("w", encoding="utf-8") as handle:
        for path in content_lists:
            records, doc_metrics = build_records_for_doc(
                path=path,
                reports_dir=reports_dir,
                min_text_chars=min_text_chars,
                include_low_value=include_low_value,
            )
            all_metrics.append(doc_metrics)
            total_type_counts_seen.update(doc_metrics["type_counts_seen"])
            total_type_counts_written.update(doc_metrics["type_counts_written"])
            records_written += len(records)
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    elements_seen = sum(item["elements_seen"] for item in all_metrics)
    table_elements = sum(item["table_elements"] for item in all_metrics)
    image_elements = sum(item["image_elements"] for item in all_metrics)
    heading_elements = sum(item["heading_elements"] for item in all_metrics)
    layout_elements = table_elements + image_elements + heading_elements + total_type_counts_seen.get("list", 0)
    summary = {
        "reports_dir": str(reports_dir),
        "output": str(output),
        "content_list_files": len(content_lists),
        "documents_written": len(all_metrics),
        "elements_seen": elements_seen,
        "records_written": records_written,
        "chars_written": sum(item["chars_written"] for item in all_metrics),
        "pages_estimated": sum(item["pages_estimated"] for item in all_metrics),
        "type_counts_seen": dict(total_type_counts_seen),
        "type_counts_written": dict(total_type_counts_written),
        "table_elements": table_elements,
        "image_elements": image_elements,
        "heading_elements": heading_elements,
        "layout_richness_ratio": round(layout_elements / max(elements_seen, 1), 4),
        "min_text_chars": min_text_chars,
        "include_low_value": include_low_value,
        "documents": all_metrics,
    }
    metrics_output.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build a layout-aware JSONL corpus from RAG-Anything content_list outputs."
    )
    parser.add_argument("--reports-dir", type=Path, default=DEFAULT_REPORTS_DIR)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--metrics-output", type=Path, default=DEFAULT_METRICS_OUTPUT)
    parser.add_argument("--min-text-chars", type=int, default=12)
    parser.add_argument("--include-low-value", action="store_true")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    summary = build_corpus(
        reports_dir=args.reports_dir,
        output=args.output,
        metrics_output=args.metrics_output,
        min_text_chars=args.min_text_chars,
        include_low_value=args.include_low_value,
    )
    print(json.dumps({k: v for k, v in summary.items() if k != "documents"}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
