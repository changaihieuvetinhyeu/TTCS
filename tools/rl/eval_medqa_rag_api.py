#!/usr/bin/env python3
"""Evaluate the running GraphRAG /chat API on the MedQA validation split."""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from eval_medqa_adapter import extract_answer_letter


DEFAULT_EVAL_FILE = Path("data/benchmarks/med_qa/rl/sft_val.jsonl")
DEFAULT_API_URL = "http://127.0.0.1:8090/chat"

RAG_PREFIX = (
    "USMLE medical exam diagnosis treatment disease symptom. "
    "Đây là câu hỏi benchmark y khoa. "
    "Trả lời bằng tiếng Việt, bắt đầu bằng đúng mẫu 'Đáp án X', trong đó X là chữ cái lựa chọn."
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--eval-file", type=Path, default=DEFAULT_EVAL_FILE)
    parser.add_argument("--api-url", default=DEFAULT_API_URL)
    parser.add_argument("--output-jsonl", type=Path, required=True)
    parser.add_argument("--summary-json", type=Path, default=None)
    parser.add_argument("--limit", type=int, default=0, help="0 means all rows")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--max-question-chars", type=int, default=3990)
    return parser.parse_args()


def read_jsonl(path: Path, limit: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
            if limit and len(rows) >= limit:
                break
    return rows


def compact_question(prompt: str, max_chars: int) -> str:
    marker = "Câu hỏi tiếng Anh:"
    body = prompt[prompt.find(marker) :] if marker in prompt else prompt
    question = f"{RAG_PREFIX}\n\n{body.strip()}"
    if len(question) <= max_chars:
        return question

    keep = max_chars - len(RAG_PREFIX) - 32
    head_len = max(1000, int(keep * 0.72))
    tail_len = max(500, keep - head_len)
    body = f"{body[:head_len].rstrip()}\n\n[...]\n\n{body[-tail_len:].lstrip()}"
    return f"{RAG_PREFIX}\n\n{body}"[:max_chars]


def post_chat(api_url: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        api_url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def evaluate_row(
    *,
    api_url: str,
    row: dict[str, Any],
    index: int,
    run_id: str,
    timeout: float,
    max_question_chars: int,
) -> dict[str, Any]:
    started = time.monotonic()
    gold = str(row.get("gold_answer_idx") or "").strip().upper() or None
    question = compact_question(str(row["prompt"]), max_question_chars)
    payload = {
        "question": question,
        "session_id": f"medqa_rag_{run_id}_{index:04d}",
        "language": "vi",
        "tts_enabled": False,
        "top_k": 5,
    }
    try:
        response = post_chat(api_url, payload, timeout)
        answer = str(response.get("answer") or "")
        pred = extract_answer_letter(answer)
        return {
            "id": row.get("id"),
            "gold_answer_idx": gold,
            "pred_answer_idx": pred,
            "is_correct": bool(pred and gold and pred == gold),
            "latency_ms": int((time.monotonic() - started) * 1000),
            "answer": answer,
            "citations": response.get("citations") or [],
            "retrieval_meta": response.get("retrieval_meta") or {},
            "error": None,
        }
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        error = f"HTTPError({exc.code}): {detail[:1000]}"
    except Exception as exc:  # noqa: BLE001 - CLI evaluator should record per-row errors.
        error = f"{type(exc).__name__}: {exc}"
    return {
        "id": row.get("id"),
        "gold_answer_idx": gold,
        "pred_answer_idx": None,
        "is_correct": False,
        "latency_ms": int((time.monotonic() - started) * 1000),
        "answer": "",
        "citations": [],
        "retrieval_meta": {},
        "error": error,
    }


def main() -> None:
    args = parse_args()
    rows = read_jsonl(args.eval_file, args.limit)
    args.output_jsonl.parent.mkdir(parents=True, exist_ok=True)
    summary_path = args.summary_json or args.output_jsonl.with_suffix(".summary.json")
    run_id = uuid.uuid4().hex[:8]

    total = correct = parsed = errors = 0
    latencies: list[int] = []

    with args.output_jsonl.open("w", encoding="utf-8") as out:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as executor:
            futures = [
                executor.submit(
                    evaluate_row,
                    api_url=args.api_url,
                    row=row,
                    index=index,
                    run_id=run_id,
                    timeout=args.timeout,
                    max_question_chars=args.max_question_chars,
                )
                for index, row in enumerate(rows)
            ]
            for future in concurrent.futures.as_completed(futures):
                result = future.result()
                total += 1
                correct += int(result["is_correct"])
                parsed += int(bool(result.get("pred_answer_idx")))
                errors += int(bool(result.get("error")))
                latencies.append(int(result.get("latency_ms") or 0))
                out.write(json.dumps(result, ensure_ascii=False) + "\n")
                out.flush()
                if total % 10 == 0 or total == len(rows):
                    print(
                        json.dumps(
                            {
                                "seen": total,
                                "accuracy": round(correct / total, 4) if total else 0.0,
                                "parse_rate": round(parsed / total, 4) if total else 0.0,
                                "errors": errors,
                                "avg_latency_ms": round(sum(latencies) / len(latencies), 1) if latencies else 0.0,
                            },
                            ensure_ascii=False,
                        ),
                        flush=True,
                    )

    summary = {
        "eval_file": str(args.eval_file),
        "api_url": args.api_url,
        "output_jsonl": str(args.output_jsonl),
        "total": total,
        "correct": correct,
        "parsed": parsed,
        "errors": errors,
        "accuracy": correct / total if total else 0.0,
        "parse_rate": parsed / total if total else 0.0,
        "avg_latency_ms": sum(latencies) / len(latencies) if latencies else 0.0,
    }
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
