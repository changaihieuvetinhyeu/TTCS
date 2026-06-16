import json
import argparse
from pathlib import Path

def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--test-jsonl", type=Path, default="data/benchmarks/biohopr/test.jsonl")
    parser.add_argument("--preds-jsonl", type=Path, default="outputs/biohopr_eval/test_predictions.dpo.jsonl")
    return parser.parse_args()

def main():
    args = parse_args()
    
    gt_data = {}
    with open(args.test_jsonl, 'r', encoding='utf-8') as f:
        for line in f:
            row = json.loads(line)
            gt_data[row['id']] = row
            
    correct = 0
    total = 0
    
    with open(args.preds_jsonl, 'r', encoding='utf-8') as f:
        for line in f:
            pred = json.loads(line)
            q_id = pred['id']
            generated = pred['generated'].strip()
            
            if q_id not in gt_data:
                continue
                
            row = gt_data[q_id]
            answers = row['answer']
            
            gen_lower = generated.lower()
            is_correct = any(gen_lower == ans.lower().strip() for ans in answers)
            
            if is_correct:
                correct += 1
            total += 1
            
    if total > 0:
        acc = correct / total * 100
        print(f"Total evaluated: {total}")
        print(f"Correct: {correct}")
        print(f"Accuracy: {acc:.2f}%")
    else:
        print("No predictions found or matched with ground truth.")

if __name__ == "__main__":
    main()
