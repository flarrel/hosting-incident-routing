import argparse
import json
from pathlib import Path

import torch

from .alerts import QUEUES, baseline, features
from .fixtures import dataset
from .model import MODEL_FORMAT, network


def tensors(rows):
    return (
        torch.tensor([features(alert) for alert, _ in rows], dtype=torch.float32),
        torch.tensor([QUEUES.index(label) for _, label in rows]),
    )


def metrics(actual, predictions):
    matrix = {label: dict.fromkeys((*QUEUES, "manual_review"), 0) for label in QUEUES}
    for label, predicted in zip(actual, predictions, strict=True):
        matrix[label][predicted or "manual_review"] += 1
    f1 = {}
    for label in QUEUES:
        true = matrix[label][label]
        proposed = sum(values[label] for values in matrix.values())
        observed = sum(matrix[label].values())
        f1[label] = round(2 * true / (proposed + observed), 4)
    assigned = sum(prediction is not None for prediction in predictions)
    correct = sum(label == prediction for label, prediction in zip(actual, predictions, strict=True))
    return {
        "cases": len(actual),
        "macro_f1": round(sum(f1.values()) / len(f1), 4),
        "assigned": assigned,
        "manual_review": len(actual) - assigned,
        "incorrect_assignments": assigned - correct,
        "assigned_accuracy": round(correct / assigned, 4) if assigned else None,
        "confusion": matrix,
    }


@torch.inference_mode()
def predictions(model, rows):
    inputs, _ = tensors(rows)
    scores, indices = model(inputs).softmax(dim=1).max(dim=1)
    return list(zip(scores.tolist(), (QUEUES[index] for index in indices.tolist()), strict=True))


def evaluate(rows, scored, threshold):
    return metrics([label for _, label in rows], [queue if score >= threshold else None for score, queue in scored])


def train(output, report):
    torch.manual_seed(50)
    torch.set_num_threads(1)
    inputs, labels = tensors(dataset("train"))
    model = network()
    optimizer = torch.optim.Adam(model.parameters(), lr=0.025)
    for _ in range(240):
        optimizer.zero_grad()
        loss = torch.nn.functional.cross_entropy(model(inputs), labels)
        loss.backward()
        optimizer.step()
    model.eval()
    validation = dataset("validation")
    scored_validation = predictions(model, validation)
    candidates = {threshold: evaluate(validation, scored_validation, threshold)
                  for threshold in (0.0, 0.55, 0.65, 0.75, 0.85)}
    # A wrong queue costs five times as much as asking an operator to review.
    threshold = min(
        (value for value in candidates if value > 0),
        key=lambda value: (
            5 * candidates[value]["incorrect_assignments"] + candidates[value]["manual_review"],
            value,
        ),
    )
    test = dataset("test")
    scored_test = predictions(model, test)
    result = {
        "dataset": "Synthetic monitoring scenarios",
        "training_cases": len(inputs),
        "validation_threshold": threshold,
        "validation": candidates,
        "test_rule_baseline": metrics([label for _, label in test], [baseline(alert) for alert, _ in test]),
        "test_model_forced_route": evaluate(test, scored_test, 0),
        "test_model_with_review": evaluate(test, scored_test, threshold),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    torch.save({"format": MODEL_FORMAT, "threshold": threshold, "parameters": model.state_dict()}, output)
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"threshold": threshold, "test": result["test_model_with_review"]}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Train and evaluate the incident router.")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    train(args.output, args.report)
