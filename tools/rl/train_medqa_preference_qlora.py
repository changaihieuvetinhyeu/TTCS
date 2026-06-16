#!/usr/bin/env python3
"""Train a QLoRA preference adapter with TRL ORPO or DPO."""

from __future__ import annotations

import argparse
import inspect
from pathlib import Path

import torch
from datasets import load_dataset
from peft import LoraConfig, PeftModel, prepare_model_for_kbit_training
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--method", choices=["orpo", "dpo"], default="orpo")
    parser.add_argument("--model", required=True, help="Trainable HF model path or id, e.g. Qwen/Qwen3.5-9B")
    parser.add_argument(
        "--adapter-path",
        type=Path,
        default=None,
        help="Optional SFT LoRA adapter to continue training. For DPO this adapter is copied as the frozen reference.",
    )
    parser.add_argument("--train-file", type=Path, required=True)
    parser.add_argument("--eval-file", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--max-length", type=int, default=3072)
    parser.add_argument("--max-prompt-length", type=int, default=2048)
    parser.add_argument("--epochs", type=float, default=1.0)
    parser.add_argument("--learning-rate", type=float, default=None)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--grad-accum", type=int, default=16)
    parser.add_argument("--lora-r", type=int, default=32)
    parser.add_argument("--lora-alpha", type=int, default=64)
    parser.add_argument("--lora-dropout", type=float, default=0.05)
    parser.add_argument("--beta", type=float, default=0.1)
    parser.add_argument("--save-steps", type=int, default=50)
    parser.add_argument("--eval-steps", type=int, default=50)
    parser.add_argument("--logging-steps", type=int, default=5)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--attn-implementation", default="sdpa")
    return parser.parse_args()


def qwen_chat_prompt(prompt: str) -> str:
    return f"<|im_start|>user\n{prompt.strip()}<|im_end|>\n<|im_start|>assistant\n"


def qwen_chat_completion(completion: str) -> str:
    return f"{completion.strip()}<|im_end|>\n"


def make_training_args(config_cls, args: argparse.Namespace):
    lr = args.learning_rate
    if lr is None:
        lr = 8e-6 if args.method == "orpo" else 5e-6

    common = dict(
        output_dir=str(args.output_dir),
        overwrite_output_dir=True,
        num_train_epochs=args.epochs,
        per_device_train_batch_size=args.batch_size,
        per_device_eval_batch_size=1,
        gradient_accumulation_steps=args.grad_accum,
        learning_rate=lr,
        warmup_ratio=0.05,
        logging_steps=args.logging_steps,
        save_steps=args.save_steps,
        eval_steps=args.eval_steps,
        save_total_limit=3,
        bf16=True,
        tf32=True,
        gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
        optim="paged_adamw_8bit",
        lr_scheduler_type="cosine",
        report_to="none",
        remove_unused_columns=False,
        max_length=args.max_length,
        max_prompt_length=args.max_prompt_length,
        beta=args.beta,
        seed=args.seed,
    )

    accepted = set(inspect.signature(config_cls.__init__).parameters)
    common = {key: value for key, value in common.items() if key in accepted}

    try:
        return config_cls(eval_strategy="steps", **common)
    except TypeError:
        return config_cls(evaluation_strategy="steps", **common)


def trainer_with_tokenizer(trainer_cls, tokenizer, **kwargs):
    params = inspect.signature(trainer_cls.__init__).parameters
    if "processing_class" in params:
        kwargs["processing_class"] = tokenizer
    else:
        kwargs["tokenizer"] = tokenizer
    return trainer_cls(**kwargs)


def main() -> None:
    args = parse_args()

    if args.method == "orpo":
        try:
            from trl import ORPOConfig as PreferenceConfig
            from trl import ORPOTrainer as PreferenceTrainer
        except ImportError as exc:
            raise RuntimeError(
                "The installed TRL package does not provide ORPOTrainer. "
                "Use --method dpo in this environment, or install a TRL build that still exposes ORPOTrainer."
            ) from exc
    else:
        from trl import DPOConfig as PreferenceConfig
        from trl import DPOTrainer as PreferenceTrainer

    dataset = load_dataset(
        "json",
        data_files={
            "train": str(args.train_file),
            "validation": str(args.eval_file),
        },
    )

    def wrap_chat(example):
        return {
            "prompt": qwen_chat_prompt(example["prompt"]),
            "chosen": qwen_chat_completion(example["chosen"]),
            "rejected": qwen_chat_completion(example["rejected"]),
        }

    dataset = dataset.map(wrap_chat, remove_columns=dataset["train"].column_names)

    tokenizer = AutoTokenizer.from_pretrained(args.model, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    tokenizer.padding_side = "right"

    quantization_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.bfloat16,
    )

    model = AutoModelForCausalLM.from_pretrained(
        args.model,
        trust_remote_code=True,
        torch_dtype=torch.bfloat16,
        quantization_config=quantization_config,
        device_map={"": 0},
        attn_implementation=args.attn_implementation,
    )
    model.config.use_cache = False
    model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)

    if args.adapter_path is not None:
        model = PeftModel.from_pretrained(model, str(args.adapter_path), is_trainable=True)
        peft_config = None
    else:
        peft_config = LoraConfig(
            r=args.lora_r,
            lora_alpha=args.lora_alpha,
            lora_dropout=args.lora_dropout,
            bias="none",
            task_type="CAUSAL_LM",
            target_modules="all-linear",
        )

    training_args = make_training_args(PreferenceConfig, args)
    trainer = trainer_with_tokenizer(
        PreferenceTrainer,
        tokenizer,
        model=model,
        args=training_args,
        train_dataset=dataset["train"],
        eval_dataset=dataset["validation"],
        peft_config=peft_config,
    )

    trainer.train()
    trainer.save_model(str(args.output_dir))
    tokenizer.save_pretrained(str(args.output_dir))


if __name__ == "__main__":
    main()
