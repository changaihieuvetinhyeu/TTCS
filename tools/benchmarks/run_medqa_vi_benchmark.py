#!/usr/bin/env python3
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any


DEFAULT_ZIP_PATH = "data/benchmarks/med_qa/data_clean.zip"
DEFAULT_OUTPUT_PATH = "data/benchmarks/med_qa/medqa_us_qbank_en_prompt_vi_responses.jsonl"
DEFAULT_CHAT_URL = "http://127.0.0.1:8090/chat"
US_QBANK_MEMBER = "data_clean/questions/US/US_qbank.jsonl"


def now_ms() -> int:
    return int(time.time() * 1000)


def post_json(url: str, payload: dict[str, Any], headers: dict[str, str] | None = None, timeout: int = 180) -> dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            **(headers or {}),
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} from {url}: {detail}") from exc


def download_medqa_zip(zip_path: Path) -> Path:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    if zip_path.exists() and zip_path.stat().st_size > 0:
        return zip_path

    try:
        from huggingface_hub import hf_hub_download
    except Exception as exc:
        raise RuntimeError(
            "huggingface_hub is required to download bigbio/med_qa. "
            "Install it or pass --zip-path to an existing data_clean.zip."
        ) from exc

    cached = Path(hf_hub_download("bigbio/med_qa", "data_clean.zip", repo_type="dataset"))
    zip_path.write_bytes(cached.read_bytes())
    return zip_path


def assert_us_qbank(zip_path: Path) -> None:
    with zipfile.ZipFile(zip_path) as zf:
        names = set(zf.namelist())
    if US_QBANK_MEMBER not in names:
        raise RuntimeError(f"{US_QBANK_MEMBER} not found in {zip_path}")


def load_us_qbank(zip_path: Path, *, limit: int, offset: int, seed: int | None, shuffle: bool) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with zipfile.ZipFile(zip_path) as zf, zf.open(US_QBANK_MEMBER) as file:
        for line_number, raw_line in enumerate(file):
            payload = json.loads(raw_line)
            options = payload.get("options") or {}
            answer_idx = str(payload.get("answer") or "").strip()
            answer_text = options.get(answer_idx, "")
            rows.append(
                {
                    "id": f"us_qbank_{line_number:05d}",
                    "source_member": US_QBANK_MEMBER,
                    "line_number": line_number,
                    "question_en": payload.get("question", "").strip(),
                    "options_en": options,
                    "gold_answer_idx": answer_idx,
                    "gold_answer_text_en": answer_text,
                    "meta_info": payload.get("meta_info"),
                }
            )

    if shuffle:
        rng = random.Random(seed)
        rng.shuffle(rows)

    return rows[offset : offset + limit]


def format_question(question: str, options: dict[str, str]) -> str:
    parts = [question.strip(), "", "Options:"]
    for key in sorted(options):
        parts.append(f"{key}. {options[key]}")
    return "\n".join(parts).strip()


def strip_thinking(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    return text.strip()


def sanitize_for_chat_retrieval(text: str) -> str:
    # Neo4j/Lucene fulltext search treats "/" as query syntax and can 500 on terms like "lần/phút".
    return re.sub(r"\s+", " ", text.replace("/", " per ")).strip()


def ask_clinic_chat(
    question_en_with_options: str,
    *,
    sample_id: str,
    chat_url: str,
    top_k: int,
    timeout: int,
) -> dict[str, Any]:
    prompt = (
        "Đây là câu hỏi trắc nghiệm y khoa giả định trong bộ benchmark MedQA, "
        "không phải tư vấn cho bệnh nhân thật. Câu hỏi và đáp án bên dưới giữ nguyên tiếng Anh; "
        "hãy đọc hiểu tiếng Anh và trả lời bằng tiếng Việt.\n\n"
        f"{sanitize_for_chat_retrieval(question_en_with_options)}\n\n"
        "Chọn một đáp án đúng nhất. Trả lời bằng tiếng Việt, ghi rõ nhãn đáp án, tên đáp án và giải thích ngắn gọn. "
        "Không yêu cầu thêm thông tin từ người dùng."
    )
    payload = {
        "question": prompt,
        "session_id": f"medqa-vi-benchmark-{sample_id}",
        "top_k": top_k,
        "language": "vi",
        "tts_enabled": False,
    }
    return post_json(chat_url, payload, timeout=timeout)


def load_done_ids(output_path: Path, retry_errors: bool) -> set[str]:
    done: set[str] = set()
    if not output_path.exists():
        return done

    with output_path.open("r", encoding="utf-8") as file:
        for line in file:
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if retry_errors and item.get("error"):
                continue
            sample_id = item.get("id")
            if sample_id:
                done.add(sample_id)
    return done


def append_jsonl(path: Path, item: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(item, ensure_ascii=False) + "\n")
        file.flush()
        os.fsync(file.fileno())


def process_row(row: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    started_ms = now_ms()
    result: dict[str, Any] = {
        **row,
        "question_en_with_options": None,
        "model_answer_vi": None,
        "chat_session_id": None,
        "chat_latency_ms": None,
        "error": None,
        "translation_enabled": False,
        "created_at_ms": started_ms,
    }

    try:
        question_en_with_options = format_question(row["question_en"], row["options_en"])
        result["question_en_with_options"] = question_en_with_options

        t1 = now_ms()
        chat = ask_clinic_chat(
            question_en_with_options,
            sample_id=row["id"],
            chat_url=args.chat_url,
            top_k=args.top_k,
            timeout=args.chat_timeout,
        )
        result["chat_latency_ms"] = now_ms() - t1
        result["model_answer_vi"] = strip_thinking(chat.get("answer", ""))
        result["chat_session_id"] = chat.get("session_id")
        result["chat_mode"] = chat.get("mode")
    except Exception as exc:
        result["error"] = repr(exc)

    return result


def run(args: argparse.Namespace) -> int:
    zip_path = download_medqa_zip(Path(args.zip_path))
    assert_us_qbank(zip_path)

    rows = load_us_qbank(
        zip_path,
        limit=args.limit,
        offset=args.offset,
        seed=args.seed,
        shuffle=args.shuffle,
    )
    output_path = Path(args.output)
    done_ids = load_done_ids(output_path, retry_errors=args.retry_errors)
    pending = [row for row in rows if row["id"] not in done_ids]

    print(
        json.dumps(
            {
                "dataset": "bigbio/med_qa",
                "source_member": US_QBANK_MEMBER,
                "zip_path": str(zip_path),
                "total_selected": len(rows),
                "already_done": len(rows) - len(pending),
                "pending": len(pending),
                "output": str(output_path),
                "chat_url": args.chat_url,
                "tts_enabled": False,
                "translation_enabled": False,
                "workers": args.workers,
                "top_k": args.top_k,
            },
            ensure_ascii=False,
        ),
        flush=True,
    )

    if args.prepare_only:
        return 0

    completed = 0
    errors = 0

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as executor:
        futures = [executor.submit(process_row, row, args) for row in pending]
        for future in as_completed(futures):
            result = future.result()
            completed += 1
            if result["error"] is not None:
                errors += 1

            append_jsonl(output_path, result)
            print(
                json.dumps(
                    {
                        "progress": f"{completed}/{len(pending)}",
                        "id": result["id"],
                        "ok": result["error"] is None,
                        "chat_ms": result["chat_latency_ms"],
                        "errors": errors,
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )

            if args.sleep_sec > 0:
                time.sleep(args.sleep_sec)

    ok = completed - errors
    print(json.dumps({"finished": True, "ok": ok, "errors": errors, "output": str(output_path)}, ensure_ascii=False))
    return 0 if errors == 0 else 2


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Download bigbio/med_qa English US_qbank and collect Vietnamese text answers from Clinic GraphRAG."
    )
    parser.add_argument("--zip-path", default=DEFAULT_ZIP_PATH)
    parser.add_argument("--output", default=DEFAULT_OUTPUT_PATH)
    parser.add_argument("--limit", type=int, default=1500)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--shuffle", action="store_true", help="Shuffle US_qbank before selecting --limit rows.")
    parser.add_argument("--seed", type=int, default=20260429)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--retry-errors", action="store_true", help="Do not treat previous error rows as done.")
    parser.add_argument("--chat-url", default=DEFAULT_CHAT_URL)
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--chat-timeout", type=int, default=240)
    parser.add_argument("--sleep-sec", type=float, default=0.0)
    return parser.parse_args()


if __name__ == "__main__":
    sys.exit(run(parse_args()))
