#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import time
from typing import Any

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer


def load_done_ids(path: Path) -> set[str]:
    if not path.exists():
        return set()
    done: set[str] = set()
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("id"):
                done.add(str(row["id"]))
    return done


def strip_thinking(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.split(r"<think>", text, maxsplit=1, flags=re.IGNORECASE)[0]
    return text.strip()


def build_prompt(tokenizer: Any, row: dict[str, Any]) -> str:
    system = str(row.get("system") or "You are an expert biomedical researcher.").strip()
    question = str(row.get("question_single") or "").strip()
    user = (
        f"{question}\n"
        "Just give me the answer without any explanations.\n"
        "Do not use chain-of-thought, reasoning, or <think> tags.\n"
        "Answer:"
    )
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    try:
        return tokenizer.apply_chat_template(
            messages,
            tokenize=False,
            add_generation_prompt=True,
            enable_thinking=False,
        )
    except TypeError:
        return tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)


def generate_one(tokenizer: Any, model: Any, row: dict[str, Any], *, max_new_tokens: int) -> str:
    prompt = build_prompt(tokenizer, row)
    inputs = tokenizer(prompt, return_tensors="pt").to(model.device)
    with torch.no_grad():
        output = model.generate(
            **inputs,
            do_sample=False,
            max_new_tokens=max_new_tokens,
            pad_token_id=tokenizer.eos_token_id,
            eos_token_id=tokenizer.eos_token_id,
        )
    text = tokenizer.decode(output[0][inputs["input_ids"].shape[-1] :], skip_special_tokens=True)
    return strip_thinking(text)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate BioHopR predictions with Qwen non-thinking mode.")
    parser.add_argument("--model", default="/home/llm/models/Qwen3.5-9B")
    parser.add_argument("--benchmark-jsonl", default="data/benchmarks/biohopr/test.jsonl")
    parser.add_argument("--output-jsonl", default="outputs/biohopr_eval/predictions.jsonl")
    parser.add_argument("--max-new-tokens", type=int, default=64)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--progress-every", type=int, default=20)
    args = parser.parse_args()

    benchmark_path = Path(args.benchmark_jsonl)
    output_path = Path(args.output_jsonl)
    rows = [json.loads(line) for line in benchmark_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if args.limit is not None:
        rows = rows[: args.limit]

    done_ids = load_done_ids(output_path) if args.resume else set()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    mode = "a" if args.resume else "w"

    tokenizer = AutoTokenizer.from_pretrained(args.model, trust_remote_code=True)
    model = AutoModelForCausalLM.from_pretrained(
        args.model,
        torch_dtype=torch.float16,
        device_map="auto",
        trust_remote_code=True,
    )
    model.eval()

    started = time.time()
    seen = 0
    written = 0
    with output_path.open(mode, encoding="utf-8") as handle:
        for row in rows:
            seen += 1
            row_id = str(row["id"])
            if row_id in done_ids:
                continue
            generated = generate_one(tokenizer, model, row, max_new_tokens=args.max_new_tokens)
            handle.write(json.dumps({"id": row_id, "generated": generated}, ensure_ascii=False) + "\n")
            handle.flush()
            written += 1
            if args.progress_every and written % args.progress_every == 0:
                elapsed = time.time() - started
                print({"seen": seen, "written": written, "elapsed_sec": round(elapsed, 1)}, flush=True)

    print({"done": True, "rows": len(rows), "written": written, "output": str(output_path)}, flush=True)


if __name__ == "__main__":
    main()
