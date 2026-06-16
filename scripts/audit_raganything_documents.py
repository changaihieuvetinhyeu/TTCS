#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import time
from collections import Counter
from pathlib import Path
from typing import Any


DEFAULT_REPORTS_DIR = Path("data/reports/raganything")
DEFAULT_OUTPUT_DIR = Path("data/reports/raganything_audit")
DEFAULT_SUMMARY_JSON = DEFAULT_OUTPUT_DIR / "summary.json"
DEFAULT_SUMMARY_CSV = DEFAULT_OUTPUT_DIR / "summary.csv"

SUSPICIOUS_OCR_PATTERNS = (
    "�",
    "Ƣ",
    "ƣ",
    "□",
    "■",
    "●●",
    "\uf0b7",
)
MEDICAL_ANCHORS = (
    "chẩn đoán",
    "điều trị",
    "triệu chứng",
    "xét nghiệm",
    "thuốc",
    "bệnh",
    "phác đồ",
    "chống chỉ định",
    "biến chứng",
    "dự phòng",
)
LOW_VALUE_TYPES = {"page_number", "footer", "header", "page_footnote", "ref_text"}


def normalize_space(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def safe_json_loads(text: str) -> Any | None:
    candidates = [text.strip()]
    fence = re.search(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fence:
        candidates.append(fence.group(1).strip())
    for start_char, end_char in (("{", "}"), ("[", "]")):
        start = text.find(start_char)
        end = text.rfind(end_char)
        if start >= 0 and end > start:
            candidates.append(text[start : end + 1])

    for candidate in candidates:
        if not candidate:
            continue
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
    return None


def load_content_list(path: Path) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError(f"{path}: expected JSON list")
    return [item for item in payload if isinstance(item, dict)]


def item_text(item: dict[str, Any]) -> str:
    item_type = item.get("type")
    if item_type in {"text", "header", "footer", "page_number", "aside_text", "ref_text", "page_footnote"}:
        return normalize_space(item.get("text"))
    if item_type == "list":
        values = item.get("list_items") or []
        if isinstance(values, list):
            return normalize_space("; ".join(str(value) for value in values))
        return normalize_space(values)
    if item_type == "table":
        return normalize_space(
            " ".join(
                str(value)
                for value in [
                    item.get("table_caption"),
                    item.get("table_body"),
                    item.get("table_footnote"),
                ]
                if value
            )
        )
    if item_type == "image":
        return normalize_space(
            " ".join(
                str(value)
                for value in [
                    item.get("image_caption"),
                    item.get("image_footnote"),
                    item.get("img_path"),
                ]
                if value
            )
        )
    return normalize_space(item.get("text") or item.get("content"))


def find_doc_outputs(reports_dir: Path) -> list[dict[str, Path]]:
    outputs: list[dict[str, Path]] = []
    for content_list in sorted(reports_dir.rglob("*_content_list.json")):
        stem = content_list.name.replace("_content_list.json", "")
        base = content_list.parent / stem
        outputs.append(
            {
                "content_list": content_list,
                "markdown": base.with_suffix(".md"),
                "model": content_list.parent / f"{stem}_model.json",
                "middle": content_list.parent / f"{stem}_middle.json",
            }
        )
    return outputs


def summarize_content(items: list[dict[str, Any]], markdown: str) -> dict[str, Any]:
    type_counts = Counter(str(item.get("type") or "unknown") for item in items)
    texts = [item_text(item) for item in items]
    joined = "\n".join(text for text in texts if text)
    non_low_value = sum(1 for item in items if str(item.get("type") or "") not in LOW_VALUE_TYPES)
    pages = {
        int(item["page_idx"])
        for item in items
        if isinstance(item.get("page_idx"), int)
    }
    headings = [
        normalize_space(item.get("text"))
        for item in items
        if item.get("type") == "text" and isinstance(item.get("text_level"), int)
    ]
    tables = [item for item in items if item.get("type") == "table"]
    table_text_count = sum(1 for item in tables if len(item_text(item)) >= 20)
    image_count = type_counts.get("image", 0)
    anchor_hits = sum(1 for anchor in MEDICAL_ANCHORS if anchor in joined.lower())
    suspicious_hits = sum(joined.count(pattern) for pattern in SUSPICIOUS_OCR_PATTERNS)
    weird_token_hits = len(re.findall(r"\b[A-ZƢƣ]{2,}[a-zà-ỹ]{2,}", joined))
    chars = len(joined)
    markdown_chars = len(markdown or "")
    repeated_line_ratio = estimate_repeated_line_ratio(markdown)

    return {
        "elements": len(items),
        "type_counts": dict(type_counts),
        "non_low_value_ratio": round(non_low_value / max(len(items), 1), 4),
        "pages_estimated": len(pages),
        "chars": chars,
        "markdown_chars": markdown_chars,
        "heading_count": len(headings),
        "table_count": len(tables),
        "table_text_count": table_text_count,
        "image_count": image_count,
        "medical_anchor_hits": anchor_hits,
        "suspicious_ocr_hits": suspicious_hits,
        "weird_token_hits": weird_token_hits,
        "repeated_line_ratio": repeated_line_ratio,
        "sample_headings": headings[:12],
        "sample_text": joined[:5000],
    }


def estimate_repeated_line_ratio(markdown: str) -> float:
    lines = [normalize_space(line).lower() for line in (markdown or "").splitlines()]
    lines = [line for line in lines if len(line) >= 8]
    if not lines:
        return 0.0
    counts = Counter(lines)
    repeated = sum(count for count in counts.values() if count >= 3)
    return round(repeated / max(len(lines), 1), 4)


def clamp01(value: float) -> float:
    return round(max(0.0, min(1.0, value)), 4)


def heuristic_audit(stats: dict[str, Any], doc_label: str) -> dict[str, Any]:
    chars = int(stats["chars"])
    elements = int(stats["elements"])
    pages = int(stats["pages_estimated"])
    table_count = int(stats["table_count"])
    table_text_count = int(stats["table_text_count"])
    heading_count = int(stats["heading_count"])
    anchor_hits = int(stats["medical_anchor_hits"])
    suspicious_hits = int(stats["suspicious_ocr_hits"])
    weird_token_hits = int(stats["weird_token_hits"])
    repeated_line_ratio = float(stats["repeated_line_ratio"])

    chars_per_page = chars / max(pages, 1)
    coverage_score = clamp01(
        0.35 * min(chars_per_page / 1400, 1.0)
        + 0.25 * min(elements / max(pages * 8, 1), 1.0)
        + 0.20 * float(stats["non_low_value_ratio"])
        + 0.20 * min(anchor_hits / 5, 1.0)
    )
    heading_quality = clamp01(
        0.60 * min(heading_count / max(pages * 0.45, 1), 1.0)
        + 0.25 * min(anchor_hits / 5, 1.0)
        + 0.15 * (1.0 - min(repeated_line_ratio * 3, 1.0))
    )
    table_preservation = 1.0 if table_count == 0 else clamp01(table_text_count / max(table_count, 1))
    ocr_noise = clamp01(
        min((suspicious_hits + weird_token_hits) / max(chars / 700, 1), 1.0) * 0.75
        + min(repeated_line_ratio * 2, 1.0) * 0.25
    )
    medical_term_errors = int(suspicious_hits + weird_token_hits)

    needs_reparse = (
        coverage_score < 0.50
        or heading_quality < 0.35
        or table_preservation < 0.60
        or ocr_noise > 0.35
        or chars < 800
    )
    safe_to_ingest = (
        coverage_score >= 0.45
        and heading_quality >= 0.25
        and ocr_noise <= 0.50
    )
    if coverage_score < 0.25 or chars < 300:
        decision = "drop"
    elif needs_reparse or not safe_to_ingest:
        decision = "reparse"
    else:
        decision = "approve"

    return {
        "auditor": "heuristic",
        "doc_label": doc_label,
        "coverage_score": coverage_score,
        "heading_quality": heading_quality,
        "table_preservation": table_preservation,
        "ocr_noise": ocr_noise,
        "medical_term_errors": medical_term_errors,
        "needs_reparse": needs_reparse,
        "safe_to_ingest": safe_to_ingest,
        "decision": decision,
        "issues": infer_issues(
            coverage_score=coverage_score,
            heading_quality=heading_quality,
            table_preservation=table_preservation,
            ocr_noise=ocr_noise,
            chars=chars,
        ),
        "recommended_actions": infer_actions(
            decision=decision,
            table_preservation=table_preservation,
            ocr_noise=ocr_noise,
            heading_quality=heading_quality,
        ),
    }


def infer_issues(
    *,
    coverage_score: float,
    heading_quality: float,
    table_preservation: float,
    ocr_noise: float,
    chars: int,
) -> list[str]:
    issues: list[str] = []
    if chars < 800:
        issues.append("very_low_extracted_text")
    if coverage_score < 0.50:
        issues.append("low_document_coverage")
    if heading_quality < 0.35:
        issues.append("weak_heading_structure")
    if table_preservation < 0.60:
        issues.append("tables_not_preserved")
    if ocr_noise > 0.35:
        issues.append("high_ocr_noise")
    return issues


def infer_actions(
    *,
    decision: str,
    table_preservation: float,
    ocr_noise: float,
    heading_quality: float,
) -> list[str]:
    if decision == "approve":
        return ["ingest_as_layout_aware_corpus"]
    actions: list[str] = []
    if ocr_noise > 0.35:
        actions.append("rerun_raganything_with_ocr_or_higher_dpi")
    if table_preservation < 0.60:
        actions.append("rerun_with_table_extraction_or_gemini_table_check")
    if heading_quality < 0.35:
        actions.append("repair_heading_hierarchy_before_chunking")
    if decision == "drop":
        actions.append("exclude_from_customer_retrieval_until_manual_review")
    return actions or ["manual_review"]


def gemini_audit(
    *,
    api_key: str,
    model: str,
    stats: dict[str, Any],
    doc_label: str,
) -> dict[str, Any] | None:
    try:
        from google import genai
        from google.genai import types
    except Exception:
        return None

    prompt = f"""
You are auditing a Vietnamese medical guideline parsed by RAG-Anything.
Return strict JSON only.

Document: {doc_label}
Parse statistics:
{json.dumps({k: v for k, v in stats.items() if k not in {"sample_text"}}, ensure_ascii=False, indent=2)}

Sample parsed text:
{stats.get("sample_text", "")[:5000]}

Score fields:
- coverage_score: 0.0-1.0, how much useful document content appears preserved.
- heading_quality: 0.0-1.0, whether hierarchy and section headings are usable for chunking.
- table_preservation: 0.0-1.0, whether tables/captions are preserved.
- ocr_noise: 0.0-1.0, higher means worse OCR/layout noise.
- medical_term_errors: integer estimate of visible medical term/OCR errors.
- needs_reparse: boolean.
- safe_to_ingest: boolean for retrieval after metadata approval.
- decision: one of approve, reparse, drop.
- issues: concise strings.
- recommended_actions: concise strings.
"""
    started = time.perf_counter()
    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model,
        contents=[prompt],
        config=types.GenerateContentConfig(
            temperature=0.0,
            max_output_tokens=1200,
            response_mime_type="application/json",
        ),
    )
    parsed = safe_json_loads(response.text or "")
    if not isinstance(parsed, dict):
        return None
    parsed["auditor"] = "gemini"
    parsed["gemini_model"] = model
    parsed["audit_latency_ms"] = round((time.perf_counter() - started) * 1000, 2)
    parsed["doc_label"] = doc_label
    return normalize_audit(parsed, doc_label)


def normalize_audit(payload: dict[str, Any], doc_label: str) -> dict[str, Any]:
    fallback = heuristic_audit(
        {
            "chars": 0,
            "elements": 0,
            "pages_estimated": 0,
            "table_count": 0,
            "table_text_count": 0,
            "heading_count": 0,
            "medical_anchor_hits": 0,
            "suspicious_ocr_hits": 0,
            "weird_token_hits": 0,
            "repeated_line_ratio": 0,
            "non_low_value_ratio": 0,
        },
        doc_label,
    )
    normalized = dict(fallback)
    normalized.update(payload)
    for key in ("coverage_score", "heading_quality", "table_preservation", "ocr_noise"):
        normalized[key] = clamp01(float(normalized.get(key) or 0.0))
    normalized["medical_term_errors"] = int(float(normalized.get("medical_term_errors") or 0))
    normalized["needs_reparse"] = bool(normalized.get("needs_reparse"))
    normalized["safe_to_ingest"] = bool(normalized.get("safe_to_ingest"))
    decision = str(normalized.get("decision") or "").lower()
    if decision not in {"approve", "reparse", "drop"}:
        decision = "reparse" if normalized["needs_reparse"] else "approve"
    normalized["decision"] = decision
    if not isinstance(normalized.get("issues"), list):
        normalized["issues"] = []
    if not isinstance(normalized.get("recommended_actions"), list):
        normalized["recommended_actions"] = []
    return normalized


def audit_document(
    output_paths: dict[str, Path],
    reports_dir: Path,
    provider: str,
    gemini_api_key: str | None,
    gemini_model: str,
) -> dict[str, Any]:
    content_list = output_paths["content_list"]
    markdown_path = output_paths["markdown"]
    items = load_content_list(content_list)
    markdown = markdown_path.read_text(encoding="utf-8") if markdown_path.exists() else ""
    stats = summarize_content(items, markdown)
    doc_label = str(content_list.relative_to(reports_dir))

    audit: dict[str, Any] | None = None
    if provider in {"auto", "gemini"} and gemini_api_key:
        try:
            audit = gemini_audit(
                api_key=gemini_api_key,
                model=gemini_model,
                stats=stats,
                doc_label=doc_label,
            )
        except Exception as exc:
            if provider == "gemini":
                raise RuntimeError(f"Gemini audit failed for {doc_label}: {exc}") from exc

    if audit is None:
        audit = heuristic_audit(stats, doc_label)

    return {
        "doc_label": doc_label,
        "content_list": str(content_list.relative_to(reports_dir)),
        "markdown": str(markdown_path.relative_to(reports_dir)) if markdown_path.exists() else None,
        "stats": {k: v for k, v in stats.items() if k != "sample_text"},
        "audit": audit,
    }


def write_summary(rows: list[dict[str, Any]], summary_json: Path, summary_csv: Path) -> None:
    summary_json.parent.mkdir(parents=True, exist_ok=True)
    decision_counts = Counter(row["audit"]["decision"] for row in rows)
    aggregate = {
        "documents": len(rows),
        "decision_counts": dict(decision_counts),
        "needs_reparse": sum(1 for row in rows if row["audit"]["needs_reparse"]),
        "safe_to_ingest": sum(1 for row in rows if row["audit"]["safe_to_ingest"]),
        "avg_coverage_score": average(row["audit"]["coverage_score"] for row in rows),
        "avg_heading_quality": average(row["audit"]["heading_quality"] for row in rows),
        "avg_table_preservation": average(row["audit"]["table_preservation"] for row in rows),
        "avg_ocr_noise": average(row["audit"]["ocr_noise"] for row in rows),
        "rows": rows,
    }
    summary_json.write_text(json.dumps(aggregate, ensure_ascii=False, indent=2), encoding="utf-8")

    with summary_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "doc_label",
                "auditor",
                "decision",
                "safe_to_ingest",
                "needs_reparse",
                "coverage_score",
                "heading_quality",
                "table_preservation",
                "ocr_noise",
                "medical_term_errors",
                "elements",
                "pages_estimated",
                "chars",
                "table_count",
                "image_count",
                "heading_count",
                "issues",
            ],
        )
        writer.writeheader()
        for row in rows:
            audit = row["audit"]
            stats = row["stats"]
            writer.writerow(
                {
                    "doc_label": row["doc_label"],
                    "auditor": audit.get("auditor"),
                    "decision": audit.get("decision"),
                    "safe_to_ingest": audit.get("safe_to_ingest"),
                    "needs_reparse": audit.get("needs_reparse"),
                    "coverage_score": audit.get("coverage_score"),
                    "heading_quality": audit.get("heading_quality"),
                    "table_preservation": audit.get("table_preservation"),
                    "ocr_noise": audit.get("ocr_noise"),
                    "medical_term_errors": audit.get("medical_term_errors"),
                    "elements": stats.get("elements"),
                    "pages_estimated": stats.get("pages_estimated"),
                    "chars": stats.get("chars"),
                    "table_count": stats.get("table_count"),
                    "image_count": stats.get("image_count"),
                    "heading_count": stats.get("heading_count"),
                    "issues": ";".join(str(item) for item in audit.get("issues", [])),
                }
            )


def average(values: Any) -> float:
    items = [float(value) for value in values]
    return round(sum(items) / max(len(items), 1), 4)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Audit RAG-Anything parsed Vietnamese medical documents with Gemini or heuristic fallback."
    )
    parser.add_argument("--reports-dir", type=Path, default=DEFAULT_REPORTS_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--summary-json", type=Path, default=DEFAULT_SUMMARY_JSON)
    parser.add_argument("--summary-csv", type=Path, default=DEFAULT_SUMMARY_CSV)
    parser.add_argument("--provider", choices=["auto", "gemini", "heuristic"], default="auto")
    parser.add_argument("--gemini-api-key", default=os.getenv("GEMINI_API_KEY"))
    parser.add_argument("--gemini-model", default=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"))
    parser.add_argument("--limit", type=int)
    parser.add_argument("--fail-on-reparse", action="store_true")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []

    outputs = find_doc_outputs(args.reports_dir)
    if args.limit is not None:
        outputs = outputs[: args.limit]

    for output_paths in outputs:
        row = audit_document(
            output_paths=output_paths,
            reports_dir=args.reports_dir,
            provider=args.provider,
            gemini_api_key=args.gemini_api_key,
            gemini_model=args.gemini_model,
        )
        rows.append(row)
        safe_name = re.sub(r"[^a-zA-Z0-9_.-]+", "_", row["doc_label"])[:120]
        safe_hash = hashlib.sha1(row["doc_label"].encode("utf-8")).hexdigest()[:10]
        safe_name = f"{safe_name}_{safe_hash}"
        (args.output_dir / f"{safe_name}.audit.json").write_text(
            json.dumps(row, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(
            f"{row['audit']['decision']:>7} "
            f"coverage={row['audit']['coverage_score']:.2f} "
            f"heading={row['audit']['heading_quality']:.2f} "
            f"table={row['audit']['table_preservation']:.2f} "
            f"ocr_noise={row['audit']['ocr_noise']:.2f} "
            f"{row['doc_label']}"
        )

    write_summary(rows, args.summary_json, args.summary_csv)
    print(f"Wrote {args.summary_json}")
    print(f"Wrote {args.summary_csv}")

    if args.fail_on_reparse and any(row["audit"]["needs_reparse"] for row in rows):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
