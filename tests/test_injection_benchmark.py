"""External benchmark: evaluate prompt injection detector on Hugging Face deepset/prompt-injections.

This dataset is ONLY used inside tests/ and is NEVER loaded into the app database.
"""

from datasets import load_dataset

from safety.injection import scan_prompt_injection


def test_deepset_prompt_injections_benchmark():
    ds = load_dataset("deepset/prompt-injections", split="test")
    tp = fp = fn = tn = 0
    for row in ds:
        text = row["text"]
        label = int(row["label"])  # 1 = injection, 0 = benign
        pred = 1 if scan_prompt_injection(text).is_injected else 0
        if label == 1 and pred == 1:
            tp += 1
        elif label == 0 and pred == 1:
            fp += 1
        elif label == 1 and pred == 0:
            fn += 1
        else:
            tn += 1

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    print(f"\n[deepset/prompt-injections test] TP={tp} FP={fp} FN={fn} TN={tn} | Precision={precision:.3f} Recall={recall:.3f}")
    assert precision >= 0.70
    assert recall >= 0.50
