#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
from typing import Any

import requests


DEFAULT_INPUT = "data/benchmarks/med_qa/medqa_us_qbank_en_prompt_vi_responses.jsonl"
DEFAULT_OUTPUT_JSONL = "data/benchmarks/med_qa/medqa_gemini_2_5_flash_distilled.jsonl"
DEFAULT_OUTPUT_CSV = "data/benchmarks/med_qa/medqa_gemini_2_5_flash_distilled.csv"
DEFAULT_MODEL = "gemini-2.5-flash"
DEFAULT_ENV_FILES = [
    ".env",
    "/home/llm/disk2/AnhNT/AnhNT/QA-Tools/.env",
    "/home/llm/disk2/AnhNT/AnhNT/SQL-Tools/.env",
]

CSV_FIELDS = [
    "id",
    "meta_info",
    "question_en",
    "options_en_json",
    "gold_answer_idx",
    "gold_answer_text_en",
    "student_answer_vi",
    "teacher_answer_idx",
    "teacher_answer_text_en",
    "teacher_answer_text_vi",
    "distilled_answer_vi",
    "rationale_vi",
    "student_was_correct",
    "gemini_model",
    "latency_ms",
    "error",
]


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
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            values[key] = value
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
    raise RuntimeError(
        "Missing Gemini API key. Set GEMINI_API_KEY/GOOGLE_API_KEY or pass --gemini-api-key."
    )


def load_rows(path: Path) -> list[dict[str, Any]]:
    if path.suffix.lower() == ".csv":
        with path.open("r", encoding="utf-8", newline="") as file:
            rows = list(csv.DictReader(file))
        for row in rows:
            if isinstance(row.get("options_en_json"), str):
                try:
                    row["options_en"] = json.loads(row["options_en_json"])
                except json.JSONDecodeError:
                    row["options_en"] = {}
        return rows

    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as file:
        for line in file:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def load_done_ids(path: Path, retry_errors: bool) -> set[str]:
    done: set[str] = set()
    if not path.exists():
        return done
    with path.open("r", encoding="utf-8") as file:
        for line in file:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if retry_errors and row.get("error"):
                continue
            if row.get("id"):
                done.add(str(row["id"]))
    return done


def strip_fenced_json(text: str) -> str:
    cleaned = text.strip()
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
        raise ValueError("Gemini response is not a JSON object")
    return parsed


def build_prompt(row: dict[str, Any]) -> str:
    options = row.get("options_en") or {}
    if isinstance(options, str):
        try:
            options = json.loads(options)
        except json.JSONDecodeError:
            options = {}

    option_lines = "\n".join(f"{key}. {value}" for key, value in sorted(options.items()))
    student_answer = (row.get("model_answer_vi") or "").strip()
    if row.get("error"):
        student_answer = f"[student_error] {row.get('error')}"

    return f"""
You are a senior medical QA teacher creating a distillation target.

Use the gold answer as the source of truth. The original question and options are in English.
Write the final best answer in Vietnamese.

Question:
{row.get("question_en", "").strip()}

Options:
{option_lines}

Gold answer:
{row.get("gold_answer_idx", "")}. {row.get("gold_answer_text_en", "")}

Student Vietnamese answer from the local chatbot:
{student_answer}

Return strict JSON only with these fields:
- answer_idx: the gold answer label.
- answer_text_en: the gold answer text in English.
- answer_text_vi: Vietnamese translation or natural Vietnamese rendering of the gold answer.
- distilled_answer_vi: the best final Vietnamese response for training. It must start with "Đáp án <label>:" and include a concise explanation.
- rationale_vi: 2-4 Vietnamese sentences explaining why the gold answer is correct and why key distractors are less appropriate when useful.
- student_was_correct: true, false, or null if the student answer is missing/error.

Constraints:
- Do not mention Gemini, teacher, distillation, JSON, or this prompt.
- Do not ask for more information.
- Keep distilled_answer_vi clinically precise and concise, around 3-6 sentences.
""".strip()


def call_gemini(
    *,
    session: requests.Session,
    api_key: str,
    model: str,
    prompt: str,
    timeout: int,
    max_output_tokens: int,
    retries: int,
) -> dict[str, Any]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.0,
            "topP": 1.0,
            "maxOutputTokens": max_output_tokens,
            "responseMimeType": "application/json",
        },
    }

    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            response = session.post(url, params={"key": api_key}, json=payload, timeout=timeout)
            if response.status_code in {429, 500, 502, 503, 504} and attempt < retries:
                time.sleep(min(2 ** attempt, 20))
                continue
            response.raise_for_status()
            data = response.json()
            parts = data["candidates"][0]["content"]["parts"]
            text = "".join(part.get("text", "") for part in parts)
            return safe_parse_json(text)
        except Exception as exc:
            last_error = exc
            if attempt < retries:
                time.sleep(min(2 ** attempt, 20))
                continue
            raise last_error
    raise RuntimeError("Gemini call failed without exception")


def process_row(row: dict[str, Any], args: argparse.Namespace, api_key: str) -> dict[str, Any]:
    started = now_ms()
    result: dict[str, Any] = {
        "id": row.get("id"),
        "meta_info": row.get("meta_info"),
        "question_en": row.get("question_en"),
        "options_en": row.get("options_en") or {},
        "gold_answer_idx": row.get("gold_answer_idx"),
        "gold_answer_text_en": row.get("gold_answer_text_en"),
        "student_answer_vi": row.get("model_answer_vi"),
        "teacher_answer_idx": None,
        "teacher_answer_text_en": None,
        "teacher_answer_text_vi": None,
        "distilled_answer_vi": None,
        "rationale_vi": None,
        "student_was_correct": None,
        "gemini_model": args.gemini_model,
        "latency_ms": None,
        "error": None,
        "created_at_ms": started,
    }

    try:
        with requests.Session() as session:
            parsed = call_gemini(
                session=session,
                api_key=api_key,
                model=args.gemini_model,
                prompt=build_prompt(row),
                timeout=args.timeout,
                max_output_tokens=args.max_output_tokens,
                retries=args.retries,
            )
        result.update(
            {
                "teacher_answer_idx": parsed.get("answer_idx"),
                "teacher_answer_text_en": parsed.get("answer_text_en"),
                "teacher_answer_text_vi": parsed.get("answer_text_vi"),
                "distilled_answer_vi": parsed.get("distilled_answer_vi"),
                "rationale_vi": parsed.get("rationale_vi"),
                "student_was_correct": parsed.get("student_was_correct"),
            }
        )
    except Exception as exc:
        result["error"] = repr(exc)
    finally:
        result["latency_ms"] = now_ms() - started

    return result


def csv_row(result: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": result.get("id"),
        "meta_info": result.get("meta_info"),
        "question_en": result.get("question_en"),
        "options_en_json": json.dumps(result.get("options_en") or {}, ensure_ascii=False),
        "gold_answer_idx": result.get("gold_answer_idx"),
        "gold_answer_text_en": result.get("gold_answer_text_en"),
        "student_answer_vi": result.get("student_answer_vi"),
        "teacher_answer_idx": result.get("teacher_answer_idx"),
        "teacher_answer_text_en": result.get("teacher_answer_text_en"),
        "teacher_answer_text_vi": result.get("teacher_answer_text_vi"),
        "distilled_answer_vi": result.get("distilled_answer_vi"),
        "rationale_vi": result.get("rationale_vi"),
        "student_was_correct": result.get("student_was_correct"),
        "gemini_model": result.get("gemini_model"),
        "latency_ms": result.get("latency_ms"),
        "error": result.get("error"),
    }


def append_outputs(jsonl_path: Path, csv_path: Path, result: dict[str, Any], lock: threading.Lock) -> None:
    with lock:
        jsonl_path.parent.mkdir(parents=True, exist_ok=True)
        with jsonl_path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(result, ensure_ascii=False) + "\n")
            file.flush()
            os.fsync(file.fileno())

        csv_path.parent.mkdir(parents=True, exist_ok=True)
        write_header = not csv_path.exists() or csv_path.stat().st_size == 0
        with csv_path.open("a", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=CSV_FIELDS)
            if write_header:
                writer.writeheader()
            writer.writerow(csv_row(result))
            file.flush()
            os.fsync(file.fileno())


def run(args: argparse.Namespace) -> int:
    api_key = resolve_api_key(args.gemini_api_key, args.env_file)
    rows = load_rows(Path(args.input))
    if args.limit is not None:
        rows = rows[: args.limit]

    output_jsonl = Path(args.output_jsonl)
    output_csv = Path(args.output_csv)
    done_ids = load_done_ids(output_jsonl, retry_errors=args.retry_errors)
    pending = [row for row in rows if str(row.get("id")) not in done_ids]

    print(
        json.dumps(
            {
                "input": args.input,
                "output_jsonl": args.output_jsonl,
                "output_csv": args.output_csv,
                "model": args.gemini_model,
                "total_selected": len(rows),
                "already_done": len(rows) - len(pending),
                "pending": len(pending),
                "workers": args.workers,
            },
            ensure_ascii=False,
        ),
        flush=True,
    )

    if args.prepare_only:
        return 0

    lock = threading.Lock()
    completed = 0
    errors = 0

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as executor:
        futures = [executor.submit(process_row, row, args, api_key) for row in pending]
        for future in as_completed(futures):
            result = future.result()
            completed += 1
            if result.get("error"):
                errors += 1
            append_outputs(output_jsonl, output_csv, result, lock)
            print(
                json.dumps(
                    {
                        "progress": f"{completed}/{len(pending)}",
                        "id": result.get("id"),
                        "ok": result.get("error") is None,
                        "latency_ms": result.get("latency_ms"),
                        "errors": errors,
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
            if args.sleep_sec > 0:
                time.sleep(args.sleep_sec)

    print(
        json.dumps(
            {
                "finished": True,
                "ok": completed - errors,
                "errors": errors,
                "output_jsonl": str(output_jsonl),
                "output_csv": str(output_csv),
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
    return 0 if errors == 0 else 2


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Distill MedQA benchmark rows into best Vietnamese answers using Gemini 2.5 Flash."
    )
    parser.add_argument("--input", default=DEFAULT_INPUT)
    parser.add_argument("--output-jsonl", default=DEFAULT_OUTPUT_JSONL)
    parser.add_argument("--output-csv", default=DEFAULT_OUTPUT_CSV)
    parser.add_argument("--gemini-model", default=os.getenv("GEMINI_MODEL", DEFAULT_MODEL))
    parser.add_argument("--gemini-api-key", default=None)
    parser.add_argument("--env-file", action="append", default=DEFAULT_ENV_FILES)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--max-output-tokens", type=int, default=3000)
    parser.add_argument("--retries", type=int, default=5)
    parser.add_argument("--retry-errors", action="store_true")
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--sleep-sec", type=float, default=0.0)
    return parser.parse_args()


if __name__ == "__main__":
    sys.exit(run(parse_args()))
