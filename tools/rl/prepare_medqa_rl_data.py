#!/usr/bin/env python3
"""Build SFT and preference datasets from the Gemini-distilled MedQA output."""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path
from typing import Any


DEFAULT_INPUT = Path("data/benchmarks/med_qa/medqa_gemini_2_5_flash_distilled.jsonl")
DEFAULT_OUT_DIR = Path("data/benchmarks/med_qa/rl")


SYSTEM_INSTRUCTION = (
    "Bạn là trợ lý y khoa. Hãy trả lời bằng tiếng Việt, chọn đáp án đúng "
    "và giải thích ngắn gọn, rõ ràng. Không dùng thinking tags."
)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line_no, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON at {path}:{line_no}: {exc}") from exc
    return rows


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def format_options(options: dict[str, Any] | None) -> str:
    if not options:
        return ""
    lines = []
    for key in sorted(options):
        value = str(options[key]).strip()
        lines.append(f"{key}. {value}")
    return "\n".join(lines)


def build_prompt(row: dict[str, Any]) -> str:
    question = str(row.get("question_en") or "").strip()
    options = format_options(row.get("options_en"))
    parts = [
        SYSTEM_INSTRUCTION,
        "",
        "Câu hỏi tiếng Anh:",
        question,
    ]
    if options:
        parts.extend(["", "Các lựa chọn:", options])
    parts.extend(
        [
            "",
            "Yêu cầu: trả lời bằng tiếng Việt, bắt đầu bằng đáp án đã chọn "
            "rồi giải thích lý do.",
        ]
    )
    return "\n".join(parts).strip()


def is_usable(row: dict[str, Any]) -> bool:
    return not row.get("error") and bool(str(row.get("distilled_answer_vi") or "").strip())


def split_rows(
    rows: list[dict[str, Any]],
    *,
    val_ratio: float,
    seed: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    shuffled = list(rows)
    random.Random(seed).shuffle(shuffled)
    val_size = max(1, int(round(len(shuffled) * val_ratio))) if shuffled else 0
    return shuffled[val_size:], shuffled[:val_size]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--val-ratio", type=float, default=0.1)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--preference-scope",
        choices=["incorrect", "all"],
        default="incorrect",
        help=(
            "Use only rows where the old chatbot answer was wrong, or all rows "
            "with a non-empty rejected answer."
        ),
    )
    args = parser.parse_args()

    source_rows = read_jsonl(args.input)
    sft_rows: list[dict[str, Any]] = []
    pref_rows: list[dict[str, Any]] = []
    skipped = {"error_or_missing_chosen": 0, "missing_rejected": 0, "correct_filtered": 0}

    for row in source_rows:
        if not is_usable(row):
            skipped["error_or_missing_chosen"] += 1
            continue

        prompt = build_prompt(row)
        chosen = str(row.get("distilled_answer_vi") or "").strip()
        rejected = str(row.get("student_answer_vi") or "").strip()
        row_id = row.get("id")

        sft_rows.append(
            {
                "id": row_id,
                "messages": [
                    {"role": "user", "content": prompt},
                    {"role": "assistant", "content": chosen},
                ],
                "prompt": prompt,
                "completion": chosen,
                "gold_answer_idx": row.get("gold_answer_idx"),
                "gold_answer_text_en": row.get("gold_answer_text_en"),
            }
        )

        if not rejected:
            skipped["missing_rejected"] += 1
            continue
        if args.preference_scope == "incorrect" and row.get("student_was_correct") is True:
            skipped["correct_filtered"] += 1
            continue
        if rejected == chosen:
            skipped["missing_rejected"] += 1
            continue

        pref_rows.append(
            {
                "id": row_id,
                "prompt": prompt,
                "chosen": chosen,
                "rejected": rejected,
                "gold_answer_idx": row.get("gold_answer_idx"),
                "gold_answer_text_en": row.get("gold_answer_text_en"),
                "student_was_correct": row.get("student_was_correct"),
            }
        )

    sft_train, sft_val = split_rows(sft_rows, val_ratio=args.val_ratio, seed=args.seed)
    pref_train, pref_val = split_rows(pref_rows, val_ratio=args.val_ratio, seed=args.seed)

    write_jsonl(args.out_dir / "sft_train.jsonl", sft_train)
    write_jsonl(args.out_dir / "sft_val.jsonl", sft_val)
    write_jsonl(args.out_dir / "preference_train.jsonl", pref_train)
    write_jsonl(args.out_dir / "preference_val.jsonl", pref_val)

    summary = {
        "input": str(args.input),
        "out_dir": str(args.out_dir),
        "source_rows": len(source_rows),
        "sft_rows": len(sft_rows),
        "sft_train_rows": len(sft_train),
        "sft_val_rows": len(sft_val),
        "preference_rows": len(pref_rows),
        "preference_train_rows": len(pref_train),
        "preference_val_rows": len(pref_val),
        "preference_scope": args.preference_scope,
        "skipped": skipped,
    }
    (args.out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
