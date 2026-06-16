#!/usr/bin/env python3
import json
import random
import argparse
from pathlib import Path

def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--train-jsonl", type=Path, default="data/benchmarks/biohopr/train.jsonl")
    parser.add_argument("--preds-jsonl", type=Path, default="outputs/biohopr_eval/train_predictions.llm.jsonl")
    parser.add_argument("--out-dir", type=Path, default="data/benchmarks/biohopr/rl")
    parser.add_argument("--val-ratio", type=float, default=0.1)
    parser.add_argument("--seed", type=int, default=42)
    return parser.parse_args()

def main():
    args = parse_args()
    
    # Load ground truth
    gt_data = {}
    with open(args.train_jsonl, 'r', encoding='utf-8') as f:
        for line in f:
            row = json.loads(line)
            gt_data[row['id']] = row
            
    # Load predictions and build DPO pairs
    dpo_pairs = []
    correct_count = 0
    hallucinated_count = 0
    
    with open(args.preds_jsonl, 'r', encoding='utf-8') as f:
        for line in f:
            pred = json.loads(line)
            q_id = pred['id']
            generated = pred['generated'].strip()
            
            if q_id not in gt_data:
                continue
                
            row = gt_data[q_id]
            answers = row['answer']
            prompt = row.get('prompt_single') or row.get('prompt_hf')
            
            if not prompt:
                continue
                
            # Check if generated is correct
            gen_lower = generated.lower()
            is_correct = any(gen_lower == ans.lower().strip() for ans in answers)
            
            if is_correct:
                correct_count += 1
            else:
                hallucinated_count += 1
                # chosen is a valid answer, rejected is the hallucination
                chosen = answers[0] # Pick the first valid answer
                rejected = generated
                
                # Make sure the rejected answer isn't empty, otherwise it's not a hallucination but a failure to answer
                if not rejected:
                    continue
                    
                dpo_pairs.append({
                    "prompt": prompt,
                    "chosen": chosen,
                    "rejected": rejected
                })
                
    print(f"Total predictions checked: {correct_count + hallucinated_count}")
    print(f"Correct: {correct_count}, Hallucinated/Incorrect: {hallucinated_count}")
    print(f"Usable DPO pairs: {len(dpo_pairs)}")
    
    # Split train/val
    random.seed(args.seed)
    random.shuffle(dpo_pairs)
    val_size = max(1, int(len(dpo_pairs) * args.val_ratio))
    val_data = dpo_pairs[:val_size]
    train_data = dpo_pairs[val_size:]
    
    args.out_dir.mkdir(parents=True, exist_ok=True)
    
    with open(args.out_dir / "preference_train.jsonl", 'w', encoding='utf-8') as f:
        for row in train_data:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
            
    with open(args.out_dir / "preference_test.jsonl", 'w', encoding='utf-8') as f:
        for row in val_data:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
            
    print(f"Saved {len(train_data)} train and {len(val_data)} val pairs to {args.out_dir}")

if __name__ == "__main__":
    main()
