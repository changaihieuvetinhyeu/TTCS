#!/usr/bin/env python3
"""Evaluate BioHopR model outputs against answer entity lists.

The main metric is whether the model output names at least one biomedical
entity equivalent to an item in the row's `answer` list.  Matching is done in
tiers:

1. Normalized lexical matching, including simple parenthetical variants.
2. Optional UMLS entity linking via the local `clinic-neo4j-umls` HTTP endpoint.
3. Optional Gemini LLM-as-a-judge only for rows still unmatched.

This intentionally avoids relying on strict raw-string exact match.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
from collections import Counter
from pathlib import Path
import re
import time
from typing import Any
import unicodedata

import requests


DEFAULT_BENCHMARK = Path("data/benchmarks/biohopr/test.jsonl")
DEFAULT_OUTPUT = Path("outputs/biohopr_eval/eval.jsonl")
DEFAULT_ENV_FILES = [
    ".env",
    "/home/llm/disk2/AnhNT/AnhNT/QA-Tools/.env",
    "/home/llm/disk2/AnhNT/AnhNT/SQL-Tools/.env",
]
PREDICTION_FIELDS = ["generated", "output", "response", "model_answer", "prediction", "answer_text"]
GENERIC_PARENTHESES = {
    "disease",
    "disorder",
    "finding",
    "gene",
    "protein",
    "substance",
    "body structure",
    "qualifier value",
    "organism",
}


def now_ms() -> int:
    return int(time.time() * 1000)


def read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def resolve_api_key(explicit_key: str | None, env_files: list[str]) -> str:
    if explicit_key:
        return explicit_key
    for key in ["GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GENAI_API_KEY"]:
        if os.getenv(key):
            return os.environ[key]
    for env_file in env_files:
        values = read_env_file(Path(env_file))
        for key in ["GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GENAI_API_KEY"]:
            if values.get(key):
                return values[key]
    raise RuntimeError("Missing Gemini API key. Set GEMINI_API_KEY/GOOGLE_API_KEY or pass --gemini-api-key.")


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def load_rows(path: Path) -> list[dict[str, Any]]:
    if path.suffix.lower() == ".csv":
        with path.open("r", encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle))
    return load_jsonl(path)


def normalize_text(value: str) -> str:
    text = unicodedata.normalize("NFKC", str(value)).casefold()
    text = text.replace("&", " and ")
    text = re.sub(r"[\u2010-\u2015]", "-", text)
    text = re.sub(r"[^0-9a-zA-Z\u0370-\u03ff\u0400-\u04ff]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def strip_generic_parenthetical(value: str) -> str:
    text = str(value).strip()
    match = re.search(r"\(([^()]*)\)\s*$", text)
    if match and match.group(1).strip().casefold() in GENERIC_PARENTHESES:
        return text[: match.start()].strip()
    return text


def normalized_variants(value: str) -> set[str]:
    variants = {str(value).strip(), strip_generic_parenthetical(value)}
    out = {normalize_text(item) for item in variants if str(item).strip()}
    return {item for item in out if item}


def strip_code_fence(text: str) -> str:
    cleaned = str(text).strip()
    cleaned = re.sub(r"^```(?:json|text)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def parse_json_prediction(text: str) -> list[str]:
    cleaned = strip_code_fence(text)
    try:
        parsed = json.loads(cleaned)
    except Exception:
        return []
    if isinstance(parsed, list):
        return [str(item).strip() for item in parsed if str(item).strip()]
    if isinstance(parsed, dict):
        for key in ["answer", "answers", "entities", "prediction", "output"]:
            value = parsed.get(key)
            if isinstance(value, list):
                return [str(item).strip() for item in value if str(item).strip()]
            if isinstance(value, str) and value.strip():
                return [value.strip()]
    return []


def extract_prediction_candidates(text: str, max_candidates: int = 40) -> list[str]:
    cleaned = strip_code_fence(text)
    json_items = parse_json_prediction(cleaned)
    pieces: list[str] = []
    if json_items:
        pieces.extend(json_items)
    cleaned = re.sub(r"(?i)^\s*(answer|answers|the answer is)\s*:\s*", "", cleaned)
    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        line = re.sub(r"^\s*[-*•]\s*", "", line)
        line = re.sub(r"^\s*\d+[\.)]\s*", "", line)
        if not line:
            continue
        pieces.extend(part.strip() for part in line.split(";") if part.strip())
    if cleaned and len(cleaned) <= 400:
        pieces.append(cleaned)

    blocked = {
        "none",
        "no answer",
        "not sure",
        "unknown",
        "n/a",
        "not available",
        "i don't know",
    }
    deduped: list[str] = []
    seen: set[str] = set()
    for piece in pieces:
        piece = piece.strip().strip(" .,\t\r\n")
        if not piece:
            continue
        norm = normalize_text(piece)
        if not norm or norm in blocked or norm in seen:
            continue
        seen.add(norm)
        deduped.append(piece)
        if len(deduped) >= max_candidates:
            break
    return deduped


def lexical_match(candidate: str, answers: list[str]) -> str | None:
    cand_variants = normalized_variants(candidate)
    for answer in answers:
        answer_variants = normalized_variants(answer)
        if cand_variants & answer_variants:
            return answer
        for cand_norm in cand_variants:
            for answer_norm in answer_variants:
                if len(answer_norm) >= 5 and re.search(rf"\b{re.escape(answer_norm)}\b", cand_norm):
                    return answer
                if len(cand_norm) >= 5 and re.search(rf"\b{re.escape(cand_norm)}\b", answer_norm):
                    return answer
    return None


class UmlsLinker:
    def __init__(
        self,
        *,
        endpoint: str,
        username: str,
        password: str,
        limit: int,
        min_score: float,
        cache_path: Path | None,
        timeout: int,
    ) -> None:
        self.endpoint = endpoint
        self.username = username
        self.password = password
        self.limit = limit
        self.min_score = min_score
        self.cache_path = cache_path
        self.timeout = timeout
        self.cache: dict[str, list[dict[str, Any]]] = {}
        if cache_path and cache_path.exists():
            self.cache = json.loads(cache_path.read_text(encoding="utf-8"))

    def save_cache(self) -> None:
        if not self.cache_path:
            return
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(json.dumps(self.cache, ensure_ascii=False, indent=2), encoding="utf-8")

    def cypher(self, statement: str, parameters: dict[str, Any]) -> list[dict[str, Any]]:
        payload = {"statements": [{"statement": statement, "parameters": parameters}]}
        response = requests.post(
            self.endpoint,
            json=payload,
            auth=(self.username, self.password),
            timeout=self.timeout,
        )
        response.raise_for_status()
        body = response.json()
        if body.get("errors"):
            raise RuntimeError(body["errors"])
        result = body["results"][0]
        columns = result["columns"]
        return [dict(zip(columns, item["row"])) for item in result["data"]]

    def link(self, text: str) -> list[dict[str, Any]]:
        key = normalize_text(text)
        if not key:
            return []
        if key in self.cache:
            return self.cache[key]

        exact_query = """
        MATCH (t:UmlsTerm {str_lc: $name_lc})<-[:HAS_TERM]-(c:UmlsConcept)
        RETURN DISTINCT c.cui AS cui, c.preferred_name AS preferred_name, t.str AS term, 100.0 AS score
        UNION
        MATCH (c:UmlsConcept {preferred_name_lc: $name_lc})
        OPTIONAL MATCH (c)-[:HAS_TERM]->(t:UmlsTerm)
        RETURN DISTINCT c.cui AS cui, c.preferred_name AS preferred_name, coalesce(t.str, c.preferred_name) AS term, 100.0 AS score
        LIMIT $limit
        """
        fulltext_query = """
        CALL db.index.fulltext.queryNodes('umls_term_ft', $query) YIELD node, score
        MATCH (c:UmlsConcept)-[:HAS_TERM]->(node)
        WHERE score >= $min_score
        RETURN DISTINCT c.cui AS cui, c.preferred_name AS preferred_name, node.str AS term, score
        ORDER BY score DESC
        LIMIT $limit
        """
        links: list[dict[str, Any]] = []
        try:
            links.extend(self.cypher(exact_query, {"name_lc": key, "limit": self.limit}))
            if not links:
                links.extend(
                    self.cypher(
                        fulltext_query,
                        {"query": key, "limit": self.limit, "min_score": self.min_score},
                    )
                )
        except Exception as exc:
            links = [{"error": repr(exc)}]

        self.cache[key] = links
        return links


def cui_set(links: list[dict[str, Any]]) -> set[str]:
    return {str(item.get("cui")) for item in links if item.get("cui")}


def umls_match(candidate: str, answers: list[str], linker: UmlsLinker) -> tuple[str | None, dict[str, Any]]:
    candidate_links = linker.link(candidate)
    candidate_cuis = cui_set(candidate_links)
    if not candidate_cuis:
        return None, {"candidate_links": candidate_links, "answer_links": []}
    answer_link_payloads: list[dict[str, Any]] = []
    for answer in answers:
        answer_links = linker.link(answer)
        answer_link_payloads.append({"answer": answer, "links": answer_links})
        shared = candidate_cuis & cui_set(answer_links)
        if shared:
            return answer, {
                "candidate_links": candidate_links,
                "answer_links": answer_links,
                "shared_cuis": sorted(shared),
            }
    return None, {"candidate_links": candidate_links, "answer_links": answer_link_payloads[:5]}


def strip_fenced_json(text: str) -> str:
    cleaned = str(text).strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def safe_parse_json(text: str) -> dict[str, Any]:
    cleaned = strip_fenced_json(text)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            raise
        parsed = json.loads(match.group(0))
    if not isinstance(parsed, dict):
        raise ValueError("Judge response is not a JSON object")
    return parsed


class GeminiJudge:
    def __init__(self, *, api_key: str, model: str, timeout: int, max_answers: int) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.max_answers = max_answers

    def judge(self, question: str, prediction: str, answers: list[str]) -> dict[str, Any]:
        clipped_answers = answers[: self.max_answers]
        omitted = max(0, len(answers) - len(clipped_answers))
        prompt = f"""
You are a strict biomedical entity equivalence judge.

Task: decide whether the model answer names any entity that is equivalent to,
a synonym of, abbreviation of, or lexical variant of one entity in the gold
answer list. Do not reward broader related concepts.

Question:
{question}

Model answer:
{prediction}

Gold answer entities:
{json.dumps(clipped_answers, ensure_ascii=False)}

Gold answers omitted because of length: {omitted}

Return only JSON with this schema:
{{
  "is_correct": true or false,
  "matched_answer": string or null,
  "reason": "short reason"
}}
""".strip()

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        payload = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0,
                "maxOutputTokens": 512,
                "responseMimeType": "application/json",
            },
        }
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                response = requests.post(
                    url,
                    params={"key": self.api_key},
                    json=payload,
                    timeout=self.timeout,
                )
                response.raise_for_status()
                body = response.json()
                text = body["candidates"][0]["content"]["parts"][0]["text"]
                parsed = safe_parse_json(text)
                return {
                    "is_correct": bool(parsed.get("is_correct")),
                    "matched_answer": parsed.get("matched_answer"),
                    "reason": parsed.get("reason"),
                    "raw": parsed,
                }
            except Exception as exc:
                last_error = exc
                time.sleep(1.5 * (attempt + 1))
        return {"is_correct": False, "matched_answer": None, "reason": repr(last_error), "error": repr(last_error)}


def get_prediction_text(row: dict[str, Any], fields: list[str]) -> str:
    for field in fields:
        value = row.get(field)
        if value is not None and str(value).strip():
            return str(value)
    return ""


def find_prediction(
    benchmark_row: dict[str, Any],
    prediction_by_id: dict[str, dict[str, Any]],
    predictions: list[dict[str, Any]],
    idx: int,
    align_by_order: bool,
) -> dict[str, Any] | None:
    row_id = str(benchmark_row.get("id", ""))
    if row_id and row_id in prediction_by_id:
        return prediction_by_id[row_id]
    if align_by_order and idx < len(predictions):
        return predictions[idx]
    return None


def evaluate_row(
    benchmark_row: dict[str, Any],
    prediction_text: str,
    *,
    prediction_fields: list[str],
    linker: UmlsLinker | None,
    judge: GeminiJudge | None,
    max_candidates: int,
) -> dict[str, Any]:
    answers = [str(item).strip() for item in benchmark_row.get("answer", []) if str(item).strip()]
    candidates = extract_prediction_candidates(prediction_text, max_candidates=max_candidates)
    matches: list[dict[str, Any]] = []

    for candidate in candidates:
        matched = lexical_match(candidate, answers)
        if matched:
            matches.append({"method": "lexical", "candidate": candidate, "matched_answer": matched})
            continue
        if linker:
            matched, details = umls_match(candidate, answers, linker)
            if matched:
                matches.append(
                    {
                        "method": "umls",
                        "candidate": candidate,
                        "matched_answer": matched,
                        "details": details,
                    }
                )

    judge_result = None
    if not matches and judge and prediction_text.strip():
        question = str(benchmark_row.get("question_single") or benchmark_row.get("prompt_single") or "")
        judge_result = judge.judge(question, prediction_text, answers)
        if judge_result.get("is_correct"):
            matches.append(
                {
                    "method": "llm_judge",
                    "candidate": prediction_text,
                    "matched_answer": judge_result.get("matched_answer"),
                    "details": judge_result,
                }
            )

    matched_answers = sorted({str(match.get("matched_answer")) for match in matches if match.get("matched_answer")})
    return {
        "id": benchmark_row.get("id"),
        "source_index": benchmark_row.get("source_index"),
        "question_single": benchmark_row.get("question_single"),
        "target_type": benchmark_row.get("target_type"),
        "gold_answers": answers,
        "prediction": prediction_text,
        "prediction_fields": prediction_fields,
        "prediction_candidates": candidates,
        "matches": matches,
        "matched_answers": matched_answers,
        "is_correct": bool(matches),
        "judge_result": judge_result,
        "answer_count": len(answers),
        "candidate_count": len(candidates),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate BioHopR model outputs with synonym-aware matching.")
    parser.add_argument("--benchmark-jsonl", type=Path, default=DEFAULT_BENCHMARK)
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--output-jsonl", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--prediction-field", action="append", default=None)
    parser.add_argument("--align-by-order", action="store_true")
    parser.add_argument("--max-candidates", type=int, default=40)
    parser.add_argument("--progress-every", type=int, default=50)

    parser.add_argument("--use-umls", action="store_true")
    parser.add_argument("--umls-endpoint", default="http://127.0.0.1:7475/db/neo4j/tx/commit")
    parser.add_argument("--umls-user", default="neo4j")
    parser.add_argument("--umls-password", default="clinic-neo4j-umls")
    parser.add_argument("--umls-limit", type=int, default=5)
    parser.add_argument("--umls-min-score", type=float, default=8.0)
    parser.add_argument("--umls-cache", type=Path, default=Path("data/benchmarks/biohopr/umls_link_cache.json"))
    parser.add_argument("--umls-timeout", type=int, default=30)

    parser.add_argument("--use-llm-judge", action="store_true")
    parser.add_argument("--gemini-model", default=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"))
    parser.add_argument("--gemini-api-key", default=None)
    parser.add_argument("--env-file", action="append", default=DEFAULT_ENV_FILES)
    parser.add_argument("--judge-timeout", type=int, default=60)
    parser.add_argument("--judge-max-answers", type=int, default=120)
    args = parser.parse_args()

    benchmark_rows = load_jsonl(args.benchmark_jsonl)
    predictions = load_rows(args.predictions)
    prediction_fields = args.prediction_field or PREDICTION_FIELDS
    prediction_by_id = {str(row.get("id")): row for row in predictions if row.get("id") is not None}

    linker = None
    if args.use_umls:
        linker = UmlsLinker(
            endpoint=args.umls_endpoint,
            username=args.umls_user,
            password=args.umls_password,
            limit=args.umls_limit,
            min_score=args.umls_min_score,
            cache_path=args.umls_cache,
            timeout=args.umls_timeout,
        )

    judge = None
    if args.use_llm_judge:
        judge = GeminiJudge(
            api_key=resolve_api_key(args.gemini_api_key, args.env_file),
            model=args.gemini_model,
            timeout=args.judge_timeout,
            max_answers=args.judge_max_answers,
        )

    args.output_jsonl.parent.mkdir(parents=True, exist_ok=True)
    method_counts: Counter[str] = Counter()
    evaluated = 0
    missing_prediction = 0
    correct = 0
    answer_counts: list[int] = []
    candidate_counts: list[int] = []
    started_ms = now_ms()

    with args.output_jsonl.open("w", encoding="utf-8") as handle:
        for idx, benchmark_row in enumerate(benchmark_rows):
            pred_row = find_prediction(
                benchmark_row,
                prediction_by_id,
                predictions,
                idx,
                args.align_by_order,
            )
            if pred_row is None:
                missing_prediction += 1
                continue
            prediction_text = get_prediction_text(pred_row, prediction_fields)
            result = evaluate_row(
                benchmark_row,
                prediction_text,
                prediction_fields=prediction_fields,
                linker=linker,
                judge=judge,
                max_candidates=args.max_candidates,
            )
            evaluated += 1
            correct += int(result["is_correct"])
            answer_counts.append(int(result["answer_count"]))
            candidate_counts.append(int(result["candidate_count"]))
            if result["matches"]:
                method_counts[str(result["matches"][0]["method"])] += 1
            handle.write(json.dumps(result, ensure_ascii=False) + "\n")
            handle.flush()
            if args.progress_every and evaluated % args.progress_every == 0:
                elapsed_ms = now_ms() - started_ms
                print(
                    json.dumps(
                        {
                            "evaluated": evaluated,
                            "correct": correct,
                            "accuracy": correct / evaluated if evaluated else 0.0,
                            "elapsed_sec": round(elapsed_ms / 1000, 1),
                        },
                        ensure_ascii=False,
                    ),
                    flush=True,
                )

    if linker:
        linker.save_cache()

    summary = {
        "benchmark_jsonl": str(args.benchmark_jsonl),
        "predictions": str(args.predictions),
        "output_jsonl": str(args.output_jsonl),
        "total_benchmark_rows": len(benchmark_rows),
        "prediction_rows": len(predictions),
        "evaluated": evaluated,
        "missing_prediction": missing_prediction,
        "correct": correct,
        "accuracy": correct / evaluated if evaluated else 0.0,
        "method_counts": dict(method_counts),
        "use_umls": args.use_umls,
        "use_llm_judge": args.use_llm_judge,
        "avg_answer_count": sum(answer_counts) / len(answer_counts) if answer_counts else 0.0,
        "avg_candidate_count": sum(candidate_counts) / len(candidate_counts) if candidate_counts else 0.0,
        "latency_ms": now_ms() - started_ms,
    }
    summary_path = args.output_jsonl.with_name(args.output_jsonl.stem + ".summary.json")
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
