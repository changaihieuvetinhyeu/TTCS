#!/usr/bin/env python3
"""Generate validation answers and score answer-letter accuracy for MedQA."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig


ANSWER_RE = re.compile(
    r"(?:đáp\s*án|dap\s*an|answer|option|lựa\s*chọn|lua\s*chon)\s*[:：]?\s*[*_`]*\s*[\(\[]?\s*([A-J])\s*[\)\]]?\s*(?=$|[\s\.\):：-])",
    re.IGNORECASE,
)
LEADING_ANSWER_RE = re.compile(r"^\s*[*_`]*\s*[\(\[]?\s*([A-J])\s*[\)\]]?\s*(?=$|[\s\.\):：-])", re.IGNORECASE)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="/home/llm/models/Qwen3.5-9B")
    parser.add_argument("--adapter-path", type=Path, required=True)
    parser.add_argument("--eval-file", type=Path, default=Path("data/benchmarks/med_qa/rl/sft_val.jsonl"))
    parser.add_argument("--output-jsonl", type=Path, required=True)
    parser.add_argument("--summary-json", type=Path, default=None)
    parser.add_argument("--limit", type=int, default=0, help="0 means all rows")
    parser.add_argument("--max-new-tokens", type=int, default=384)
    parser.add_argument("--max-input-tokens", type=int, default=3072)
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--attn-implementation", default="sdpa")
    return parser.parse_args()


def qwen_chat_prompt(prompt: str) -> str:
    return f"<|im_start|>user\n{prompt.strip()}<|im_end|>\n<|im_start|>assistant\n"


def read_jsonl(path: Path, limit: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
            if limit and len(rows) >= limit:
                break
    return rows


def extract_answer_letter(text: str) -> str | None:
    match = ANSWER_RE.search(text.strip())
    if not match:
        match = LEADING_ANSWER_RE.search(text.strip())
    if not match:
        return None
    return match.group(1).upper()


def main() -> None:
    args = parse_args()

    tokenizer = AutoTokenizer.from_pretrained(args.model, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    tokenizer.padding_side = "left"

    quantization_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.bfloat16,
    )
    base_model = AutoModelForCausalLM.from_pretrained(
        args.model,
        trust_remote_code=True,
        torch_dtype=torch.bfloat16,
        quantization_config=quantization_config,
        device_map={"": 0},
        attn_implementation=args.attn_implementation,
    )
    model = PeftModel.from_pretrained(base_model, str(args.adapter_path))
    model.eval()

    rows = read_jsonl(args.eval_file, args.limit)
    args.output_jsonl.parent.mkdir(parents=True, exist_ok=True)
    summary_path = args.summary_json or args.output_jsonl.with_suffix(".summary.json")

    total = 0
    correct = 0
    parsed = 0

    with args.output_jsonl.open("w", encoding="utf-8") as out:
        for row in rows:
            total += 1
            prompt = qwen_chat_prompt(str(row["prompt"]))
            inputs = tokenizer(
                prompt,
                return_tensors="pt",
                truncation=True,
                max_length=args.max_input_tokens,
            ).to(model.device)
            input_len = inputs["input_ids"].shape[-1]
            generation_kwargs = {
                "max_new_tokens": args.max_new_tokens,
                "pad_token_id": tokenizer.pad_token_id,
                "eos_token_id": tokenizer.eos_token_id,
            }
            if args.temperature > 0:
                generation_kwargs.update({"do_sample": True, "temperature": args.temperature})
            else:
                generation_kwargs.update({"do_sample": False})

            with torch.inference_mode():
                output_ids = model.generate(**inputs, **generation_kwargs)
            generated_ids = output_ids[0, input_len:]
            generated = tokenizer.decode(generated_ids, skip_special_tokens=False)
            generated = generated.split("<|im_end|>", 1)[0].strip()

            pred = extract_answer_letter(generated)
            gold = str(row.get("gold_answer_idx") or "").strip().upper() or None
            is_correct = bool(pred and gold and pred == gold)
            parsed += int(pred is not None)
            correct += int(is_correct)

            out.write(
                json.dumps(
                    {
                        "id": row.get("id"),
                        "gold_answer_idx": gold,
                        "pred_answer_idx": pred,
                        "is_correct": is_correct,
                        "generated": generated,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            if total % 10 == 0:
                accuracy = correct / total if total else 0.0
                parse_rate = parsed / total if total else 0.0
                print(
                    json.dumps(
                        {
                            "seen": total,
                            "accuracy": round(accuracy, 4),
                            "parse_rate": round(parse_rate, 4),
                        },
                        ensure_ascii=False,
                    ),
                    flush=True,
                )

    summary = {
        "eval_file": str(args.eval_file),
        "adapter_path": str(args.adapter_path),
        "output_jsonl": str(args.output_jsonl),
        "total": total,
        "correct": correct,
        "parsed": parsed,
        "accuracy": correct / total if total else 0.0,
        "parse_rate": parsed / total if total else 0.0,
    }
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
