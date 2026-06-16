#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import time
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

try:
    import requests
except Exception:  # pragma: no cover - requests exists in the service image.
    requests = None


DEFAULT_RAGANYTHING_REPORTS = Path("data/reports/raganything")
DEFAULT_RAGANYTHING_CORPUS = Path("data/reports/raganything_corpus.jsonl")
DEFAULT_KB_DIR = Path("data/kb/clean")
DEFAULT_GRAPHRAG_EVAL = Path("tests/evals/graphrag_eval.json")
DEFAULT_RETRIEVAL_EVAL = Path("tests/evals/retrieval_eval.json")
DEFAULT_OUTPUT_JSON = Path("data/reports/research_eval_metrics.json")
DEFAULT_OUTPUT_CSV = Path("data/reports/research_eval_details.csv")

LOW_VALUE_SECTIONS = {"mục lục", "lời giới thiệu", "lời nói đầu", "general"}
LOW_VALUE_TYPES = {"page_number", "footer", "header", "page_footnote", "ref_text"}
VI_STOPWORDS = {
    "của",
    "cho",
    "với",
    "những",
    "các",
    "một",
    "này",
    "trong",
    "ngoài",
    "được",
    "không",
    "như",
    "thế",
    "nào",
    "gì",
    "và",
    "hoặc",
    "the",
    "for",
    "and",
    "with",
}
GENERIC_MEDICAL_QUERY_TOKENS = {
    "hướng",
    "dẫn",
    "điều",
    "trị",
    "chẩn",
    "đoán",
    "bệnh",
    "các",
    "guideline",
    "treatment",
    "diagnosis",
}


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        if data and data.strip():
            self.parts.append(data.strip())

    def text(self) -> str:
        return normalize(" ".join(self.parts))


@dataclass
class Case:
    name: str
    query: str
    top_k: int
    expected_titles_any: list[str]
    expected_terms_any: list[str]


@dataclass
class Hit:
    title: str
    section_title: str
    content: str
    score: float
    source: str
    item_type: str | None = None


def normalize(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def tokenize(value: object) -> list[str]:
    text = normalize(value)
    return [
        token
        for token in re.findall(r"[\wÀ-Ỵà-ỹ]+", text)
        if len(token) >= 3 and token not in VI_STOPWORDS
    ]


def html_to_text(value: str | None) -> str:
    if not value:
        return ""
    parser = _HTMLTextExtractor()
    parser.feed(value)
    return parser.text()


def lexical_score(query: str, title: str, content: str, section_title: str = "") -> float:
    q_tokens = tokenize(query)
    if not q_tokens:
        return 0.0
    title_text = normalize(title)
    section_text = normalize(section_title)
    content_text = normalize(content)
    score = 0.0
    q_phrases = [
        " ".join(q_tokens[idx : idx + width])
        for width in (2, 3)
        for idx in range(0, max(len(q_tokens) - width + 1, 0))
        if any(token not in GENERIC_MEDICAL_QUERY_TOKENS for token in q_tokens[idx : idx + width])
    ]
    for phrase in q_phrases:
        if phrase in title_text:
            score += 18.0
        if phrase in section_text:
            score += 8.0
        if phrase in content_text:
            score += 5.0
    for token in q_tokens:
        if token in GENERIC_MEDICAL_QUERY_TOKENS:
            if token in content_text:
                score += 0.15
            continue
        if token in title_text:
            score += 4.0
        if token in section_text:
            score += 2.0
        if token in content_text:
            score += 1.0 + min(content_text.count(token), 4) * 0.2
    score += 0.2 * len(set(q_tokens) & set(tokenize(content)))
    return score / math.sqrt(max(len(tokenize(content)), 1))


def split_text(text: str, max_chars: int = 1200, overlap: int = 120) -> list[str]:
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    if not cleaned:
        return []
    chunks: list[str] = []
    start = 0
    while start < len(cleaned):
        end = min(start + max_chars, len(cleaned))
        chunks.append(cleaned[start:end].strip())
        if end == len(cleaned):
            break
        start = max(0, end - overlap)
    return chunks


def parse_simple_yaml(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    if not path.exists():
        return data
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        match = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if match:
            data[match.group(1)] = match.group(2).strip().strip("'\"")
    return data


def find_sidecar(path: Path) -> Path | None:
    candidates = [
        path.with_suffix(path.suffix + ".meta.yaml"),
        path.with_suffix(path.suffix + ".meta.auto.yaml"),
        path.with_suffix(".meta.yaml"),
        path.with_suffix(".meta.auto.yaml"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def read_text_document(path: Path) -> str:
    suffix = path.suffix.lower()
    try:
        if suffix in {".md", ".markdown", ".txt"}:
            return path.read_text(encoding="utf-8", errors="ignore")
        if suffix in {".html", ".htm"}:
            return html_to_text(path.read_text(encoding="utf-8", errors="ignore"))
        if suffix == ".pdf":
            try:
                from pypdf import PdfReader
            except Exception:
                return ""
            reader = PdfReader(str(path))
            return "\n".join(page.extract_text() or "" for page in reader.pages)
        if suffix == ".docx":
            try:
                from docx import Document
            except Exception:
                return ""
            document = Document(str(path))
            return "\n".join(paragraph.text for paragraph in document.paragraphs)
    except Exception:
        return ""
    return ""


def load_text_only_hits(kb_dir: Path) -> list[Hit]:
    hits: list[Hit] = []
    for path in sorted(kb_dir.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in {".md", ".markdown", ".txt", ".html", ".htm", ".pdf", ".docx"}:
            continue
        sidecar = find_sidecar(path)
        meta = parse_simple_yaml(sidecar) if sidecar else {}
        title = meta.get("title") or path.stem.replace("-", " ")
        text = read_text_document(path)
        if not text:
            text = title
        for idx, chunk in enumerate(split_text(text), start=1):
            hits.append(
                Hit(
                    title=title,
                    section_title=f"chunk {idx}",
                    content=chunk,
                    score=0.0,
                    source=str(path),
                    item_type="text",
                )
            )
    return hits


def load_raganything_hits(corpus_path: Path, reports_dir: Path) -> list[Hit]:
    if corpus_path.exists():
        hits: list[Hit] = []
        with corpus_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                row = json.loads(line)
                hits.append(
                    Hit(
                        title=row.get("doc_title") or row.get("source_doc") or "",
                        section_title=row.get("heading") or "",
                        content=row.get("text") or "",
                        score=0.0,
                        source=row.get("source_path") or "",
                        item_type=row.get("item_type"),
                    )
                )
        return hits

    hits = []
    for content_list in sorted(reports_dir.rglob("*_content_list.json")):
        payload = json.loads(content_list.read_text(encoding="utf-8"))
        if not isinstance(payload, list):
            continue
        title = content_list.name.replace("_content_list.json", "").replace("-", " ")
        current_heading = ""
        for item in payload:
            if not isinstance(item, dict):
                continue
            item_type = str(item.get("type") or "")
            if item_type in LOW_VALUE_TYPES:
                continue
            text = item_to_text(item)
            if item_type == "text" and isinstance(item.get("text_level"), int):
                current_heading = text
            if len(text) < 12 and item_type not in {"table", "image"}:
                continue
            hits.append(
                Hit(
                    title=title,
                    section_title=current_heading,
                    content=text,
                    score=0.0,
                    source=str(content_list.relative_to(reports_dir)),
                    item_type=item_type,
                )
            )
    return hits


def item_to_text(item: dict[str, Any]) -> str:
    item_type = item.get("type")
    if item_type in {"text", "header", "footer", "page_number", "aside_text", "ref_text"}:
        return normalize(item.get("text"))
    if item_type == "list":
        values = item.get("list_items") or []
        return normalize("; ".join(str(value) for value in values) if isinstance(values, list) else values)
    if item_type == "table":
        return normalize(
            " ".join(str(value) for value in [item.get("table_caption"), item.get("table_body")] if value)
        )
    if item_type == "image":
        return normalize(
            " ".join(str(value) for value in [item.get("image_caption"), item.get("img_path")] if value)
        )
    return normalize(item.get("text") or item.get("content"))


def retrieve_local(candidates: list[Hit], query: str, top_k: int) -> tuple[list[Hit], float]:
    started = time.perf_counter()
    scored: list[Hit] = []
    for hit in candidates:
        score = lexical_score(query, hit.title, hit.content, hit.section_title)
        if score <= 0:
            continue
        scored.append(
            Hit(
                title=hit.title,
                section_title=hit.section_title,
                content=hit.content,
                score=score,
                source=hit.source,
                item_type=hit.item_type,
            )
        )
    scored.sort(key=lambda item: item.score, reverse=True)
    return scored[:top_k], round((time.perf_counter() - started) * 1000, 2)


def retrieve_graphrag(api_url: str, query: str, top_k: int) -> tuple[list[Hit], float, str | None]:
    if requests is None:
        return [], 0.0, "requests_not_installed"
    started = time.perf_counter()
    try:
        response = requests.post(
            api_url.rstrip("/") + "/retrieve",
            json={"query": query, "top_k": top_k},
            timeout=120,
        )
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        response.raise_for_status()
        data = response.json()
    except Exception as exc:
        return [], round((time.perf_counter() - started) * 1000, 2), repr(exc)

    hits = [
        Hit(
            title=item.get("title", ""),
            section_title=item.get("section_title") or "",
            content=item.get("content") or "",
            score=float(item.get("score") or 0.0),
            source=str(item.get("chunk_id") or ""),
            item_type=item.get("section_type"),
        )
        for item in data.get("results", [])
    ]
    return hits[:top_k], latency_ms, None


def load_cases(graphrag_eval: Path, retrieval_eval: Path | None) -> list[Case]:
    cases: list[Case] = []
    if graphrag_eval.exists():
        payload = json.loads(graphrag_eval.read_text(encoding="utf-8"))
        for item in payload:
            retrieve = item.get("retrieve")
            if not isinstance(retrieve, dict):
                continue
            cases.append(
                Case(
                    name=item.get("name") or retrieve["query"],
                    query=retrieve["query"],
                    top_k=int(retrieve.get("top_k") or 5),
                    expected_titles_any=list(retrieve.get("expected_titles_any") or []),
                    expected_terms_any=list(retrieve.get("expected_terms_top_any") or []),
                )
            )
    if retrieval_eval is not None and retrieval_eval.exists():
        payload = json.loads(retrieval_eval.read_text(encoding="utf-8"))
        for item in payload:
            title = item.get("must_have_title")
            cases.append(
                Case(
                    name=f"kb_{item['query']}",
                    query=item["query"],
                    top_k=5,
                    expected_titles_any=[title] if title else [],
                    expected_terms_any=[],
                )
            )
    dedup: dict[str, Case] = {}
    for case in cases:
        dedup[case.name + case.query] = case
    return list(dedup.values())


def hit_matches(case: Case, hit: Hit) -> bool:
    haystack = normalize(" ".join([hit.title, hit.section_title, hit.content]))
    for title in case.expected_titles_any:
        if normalize(title) and normalize(title) in normalize(hit.title):
            return True
    for term in case.expected_terms_any:
        if normalize(term) and normalize(term) in haystack:
            return True
    return False


def is_low_value_hit(hit: Hit) -> bool:
    section = normalize(hit.section_title)
    title = normalize(hit.title)
    content = normalize(hit.content)
    if section in LOW_VALUE_SECTIONS:
        return True
    if hit.item_type in LOW_VALUE_TYPES:
        return True
    if title in {"bộ y tế", "quyết định"}:
        return True
    if content.count("(trang") >= 3:
        return True
    return False


def evaluate_mode(mode: str, cases: list[Case], retriever: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    details: list[dict[str, Any]] = []
    reciprocal_ranks: list[float] = []
    recall_at_1 = 0
    recall_at_3 = 0
    recall_at_5 = 0
    non_junk_at_3: list[float] = []
    latencies: list[float] = []
    errors = 0

    for case in cases:
        result = retriever(case.query, case.top_k)
        if len(result) == 3:
            hits, latency_ms, error = result
        else:
            hits, latency_ms = result
            error = None
        latencies.append(float(latency_ms or 0.0))
        if error:
            errors += 1
            first_rank = 0
        else:
            first_rank = 0
            for idx, hit in enumerate(hits, start=1):
                if hit_matches(case, hit):
                    first_rank = idx
                    break

        if first_rank:
            reciprocal_ranks.append(1.0 / first_rank)
            if first_rank <= 1:
                recall_at_1 += 1
            if first_rank <= 3:
                recall_at_3 += 1
            if first_rank <= 5:
                recall_at_5 += 1
        else:
            reciprocal_ranks.append(0.0)

        top3 = hits[:3]
        non_junk_at_3.append(sum(1 for hit in top3 if not is_low_value_hit(hit)) / max(len(top3), 1))
        details.append(
            {
                "mode": mode,
                "case": case.name,
                "query": case.query,
                "first_relevant_rank": first_rank,
                "latency_ms": latency_ms,
                "error": error,
                "top_titles": [hit.title for hit in hits[:5]],
                "top_sections": [hit.section_title for hit in hits[:5]],
                "top_scores": [round(hit.score, 4) for hit in hits[:5]],
            }
        )

    n = max(len(cases), 1)
    metrics = {
        "mode": mode,
        "cases": len(cases),
        "errors": errors,
        "recall@1": round(recall_at_1 / n, 4),
        "recall@3": round(recall_at_3 / n, 4),
        "recall@5": round(recall_at_5 / n, 4),
        "mrr": round(sum(reciprocal_ranks) / n, 4),
        "mean_non_junk@3": round(sum(non_junk_at_3) / max(len(non_junk_at_3), 1), 4),
        "mean_latency_ms": round(sum(latencies) / max(len(latencies), 1), 2),
    }
    return metrics, details


def write_outputs(metrics: list[dict[str, Any]], details: list[dict[str, Any]], output_json: Path, output_csv: Path) -> None:
    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(
        json.dumps({"metrics": metrics, "details": details}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    with output_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "mode",
                "case",
                "query",
                "first_relevant_rank",
                "latency_ms",
                "error",
                "top_titles",
                "top_sections",
                "top_scores",
            ],
        )
        writer.writeheader()
        for row in details:
            encoded = dict(row)
            for key in ("top_titles", "top_sections", "top_scores"):
                encoded[key] = json.dumps(encoded[key], ensure_ascii=False)
            writer.writerow(encoded)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run retrieval metrics for text-only, RAGAnything, and GraphRAG variants."
    )
    parser.add_argument("--kb-dir", type=Path, default=DEFAULT_KB_DIR)
    parser.add_argument("--raganything-reports", type=Path, default=DEFAULT_RAGANYTHING_REPORTS)
    parser.add_argument("--raganything-corpus", type=Path, default=DEFAULT_RAGANYTHING_CORPUS)
    parser.add_argument("--graphrag-api", default="http://localhost:8090")
    parser.add_argument("--graphrag-eval", type=Path, default=DEFAULT_GRAPHRAG_EVAL)
    parser.add_argument("--retrieval-eval", type=Path, default=DEFAULT_RETRIEVAL_EVAL)
    parser.add_argument("--include-kb-eval", action="store_true")
    parser.add_argument("--output-json", type=Path, default=DEFAULT_OUTPUT_JSON)
    parser.add_argument("--output-csv", type=Path, default=DEFAULT_OUTPUT_CSV)
    parser.add_argument(
        "--modes",
        default="text_only,raganything,graphrag_api",
        help="Comma-separated modes: text_only, raganything, graphrag_api",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    cases = load_cases(args.graphrag_eval, args.retrieval_eval if args.include_kb_eval else None)
    if not cases:
        raise SystemExit("No eval cases found")

    modes = {mode.strip() for mode in args.modes.split(",") if mode.strip()}
    metrics: list[dict[str, Any]] = []
    details: list[dict[str, Any]] = []

    if "text_only" in modes:
        candidates = load_text_only_hits(args.kb_dir)
        mode_metrics, mode_details = evaluate_mode(
            "text_only",
            cases,
            lambda query, top_k: retrieve_local(candidates, query, top_k),
        )
        metrics.append(mode_metrics)
        details.extend(mode_details)

    if "raganything" in modes:
        candidates = load_raganything_hits(args.raganything_corpus, args.raganything_reports)
        mode_metrics, mode_details = evaluate_mode(
            "raganything",
            cases,
            lambda query, top_k: retrieve_local(candidates, query, top_k),
        )
        metrics.append(mode_metrics)
        details.extend(mode_details)

    if "graphrag_api" in modes:
        mode_metrics, mode_details = evaluate_mode(
            "graphrag_api",
            cases,
            lambda query, top_k: retrieve_graphrag(args.graphrag_api, query, top_k),
        )
        metrics.append(mode_metrics)
        details.extend(mode_details)

    write_outputs(metrics, details, args.output_json, args.output_csv)
    print(json.dumps({"metrics": metrics, "output_json": str(args.output_json), "output_csv": str(args.output_csv)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
