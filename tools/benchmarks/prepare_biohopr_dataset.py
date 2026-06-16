#!/usr/bin/env python3
"""Prepare BioHopR from the Hugging Face JSON snapshot.

BioHopR ships as a single JSON file with one HF split.  This converter writes a
stable JSONL benchmark format plus deterministic train/val/test splits while
preserving the original prompts and answer entity lists.
"""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter
from pathlib import Path
from typing import Any


DEFAULT_INPUT = Path("data/benchmarks/biohopr/raw_hf/BioHopR.json")
DEFAULT_OUT_DIR = Path("data/benchmarks/biohopr")


def load_rows(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"Expected a JSON list in {path}")
    rows: list[dict[str, Any]] = []
    for item in data:
        if isinstance(item, dict):
            rows.append(item)
    return rows


def build_single_prompt(system: str, question: str) -> str:
    return (
        f"{system.strip()}\n"
        f"{question.strip()}\n"
        "Just give me the answer without any explanations.\n"
        "Answer:\n"
    )


def build_multi_prompt(system: str, question: str) -> str:
    return (
        f"{system.strip()}\n"
        f"{question.strip()}\n"
        "Just give me the answers without any explanations in a bullet-pointed list.\n"
        "Answer:\n"
    )


def normalize_record(row: dict[str, Any], idx: int) -> dict[str, Any]:
    system = str(row.get("system") or "You are an expert biomedical researcher.").strip()
    single_question = str(row.get("hop2_question") or "").strip()
    multi_question = str(row.get("hop2_question_multi") or "").strip()
    answers = row.get("answer") or []
    if not isinstance(answers, list):
        answers = [answers]
    answers = [str(answer).strip() for answer in answers if str(answer).strip()]

    return {
        "id": f"biohopr_{idx:06d}",
        "source_index": idx,
        "dataset": "BioHopR",
        "relation_hop1": row.get("relation_hop1"),
        "relation_hop2": row.get("relation_hop2"),
        "hop1": row.get("hop1"),
        "hop1_type": row.get("hop1_type"),
        "hop2": row.get("hop2"),
        "hop2_type": row.get("hop2_type"),
        "target_type": row.get("target_type"),
        "system": system,
        "question_single": single_question,
        "question_multi": multi_question,
        "prompt_hf": row.get("prompt"),
        "prompt_single": build_single_prompt(system, single_question),
        "prompt_multi": build_multi_prompt(system, multi_question),
        "answer": answers,
        "answer_count": len(answers),
        "evaluation": {
            "single_answer_correct_if_output_matches_any_answer_entity": True,
            "recommended_matching": ["normalized_text", "umls_entity_linking", "llm_as_judge_on_miss"],
        },
    }


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare BioHopR benchmark JSONL files.")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--train-ratio", type=float, default=0.8)
    parser.add_argument("--val-ratio", type=float, default=0.1)
    parser.add_argument(
        "--sample-frac",
        type=float,
        default=1.0,
        help="Optional deterministic subset fraction for smoke runs.",
    )
    args = parser.parse_args()

    raw_rows = load_rows(args.input)
    records = [normalize_record(row, idx) for idx, row in enumerate(raw_rows)]
    records = [record for record in records if record["answer"] and record["question_single"]]

    rng = random.Random(args.seed)
    rng.shuffle(records)
    if args.sample_frac < 1.0:
        keep = max(1, int(len(records) * args.sample_frac))
        records = records[:keep]

    train_n = int(len(records) * args.train_ratio)
    val_n = int(len(records) * args.val_ratio)
    train_rows = records[:train_n]
    val_rows = records[train_n : train_n + val_n]
    test_rows = records[train_n + val_n :]

    args.out_dir.mkdir(parents=True, exist_ok=True)
    all_path = args.out_dir / "biohopr_all.jsonl"
    train_path = args.out_dir / "train.jsonl"
    val_path = args.out_dir / "val.jsonl"
    test_path = args.out_dir / "test.jsonl"
    write_jsonl(all_path, records)
    write_jsonl(train_path, train_rows)
    write_jsonl(val_path, val_rows)
    write_jsonl(test_path, test_rows)

    relation_counts = Counter(str(row["relation_hop2"]) for row in records)
    target_counts = Counter(str(row["target_type"]) for row in records)
    summary = {
        "input": str(args.input),
        "out_dir": str(args.out_dir),
        "seed": args.seed,
        "rows": len(records),
        "splits": {
            "train": len(train_rows),
            "val": len(val_rows),
            "test": len(test_rows),
        },
        "files": {
            "all": str(all_path),
            "train": str(train_path),
            "val": str(val_path),
            "test": str(test_path),
        },
        "relation_hop2_top": relation_counts.most_common(20),
        "target_type_counts": target_counts,
        "notes": [
            "Use prompt_single for single-answer generation and prompt_multi for bullet-list generation.",
            "The answer field is a list of valid biomedical answer entities.",
            "Evaluation should not rely on strict exact match only; use entity linking or LLM-as-a-judge for synonyms.",
        ],
    }
    (args.out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
