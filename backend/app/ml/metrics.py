"""Classification metric helpers shared by the training and evaluation scripts.

scikit-learn is imported lazily inside :func:`compute_classification_metrics` so
that importing the ``app.ml`` package never requires the ML extras.
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Sequence


def wilson_interval(successes: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """95% Wilson score interval for a proportion (None when n == 0)."""

    if n <= 0:
        return None
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4))


def expected_calibration_error(
    correct: Sequence[int], confidences: Sequence[float], n_bins: int = 10
) -> float | None:
    """Expected calibration error with equal-width confidence bins."""

    if not confidences:
        return None
    bins: list[list[tuple[int, float]]] = [[] for _ in range(n_bins)]
    for ok, conf in zip(correct, confidences):
        index = min(n_bins - 1, int(float(conf) * n_bins))
        bins[index].append((int(ok), float(conf)))
    total = len(confidences)
    ece = 0.0
    for members in bins:
        if members:
            accuracy = sum(ok for ok, _ in members) / len(members)
            mean_conf = sum(conf for _, conf in members) / len(members)
            ece += len(members) / total * abs(accuracy - mean_conf)
    return round(ece, 4)


def compute_classification_metrics(
    y_true: Sequence[int],
    y_pred: Sequence[int],
    labels: Sequence[str],
    confidences: Sequence[float] | None = None,
) -> dict:
    """Accuracy, macro/weighted F1, per-class metrics and a confusion matrix.

    ``labels`` is the full ordered output label set, so per-class rows and the
    confusion matrix always cover every class.

    ``macro_f1`` averages over the labels that occur in the split's ground
    truth or predictions (scikit-learn's default). Averaging over all labels
    instead (``macro_f1_all_labels``) would count every class absent from a
    small split as F1 = 0 and understate performance; it is kept for
    comparison with v0.1 reports, which used it.
    """

    from sklearn.metrics import (
        accuracy_score,
        confusion_matrix,
        f1_score,
        precision_recall_fscore_support,
    )

    label_ids = list(range(len(labels)))
    y_true = [int(v) for v in y_true]
    y_pred = [int(v) for v in y_pred]
    precision, recall, f1, support = precision_recall_fscore_support(
        y_true, y_pred, labels=label_ids, zero_division=0
    )
    matrix = confusion_matrix(y_true, y_pred, labels=label_ids).tolist()
    evaluated = sorted(set(y_true) | set(y_pred))

    per_class = {
        labels[i]: {
            "precision": round(float(precision[i]), 4),
            "recall": round(float(recall[i]), 4),
            "f1": round(float(f1[i]), 4),
            "support": int(support[i]),
            "predicted": int(sum(1 for p in y_pred if p == i)),
        }
        for i in range(len(labels))
    }
    correct = [int(t == p) for t, p in zip(y_true, y_pred)]
    accuracy = float(accuracy_score(y_true, y_pred)) if y_true else 0.0
    present = sorted({labels[i] for i in set(y_true)})
    predicted = sorted({labels[i] for i in set(y_pred)})

    result = {
        "accuracy": round(accuracy, 4),
        "accuracy_ci95": wilson_interval(sum(correct), len(correct)),
        "macro_f1": round(float(f1_score(y_true, y_pred, labels=evaluated, average="macro", zero_division=0)), 4) if evaluated else 0.0,
        "macro_f1_scope": "labels in ground truth or predictions",
        "macro_f1_all_labels": round(float(f1_score(y_true, y_pred, labels=label_ids, average="macro", zero_division=0)), 4),
        "weighted_f1": round(float(f1_score(y_true, y_pred, labels=label_ids, average="weighted", zero_division=0)), 4),
        "per_class": per_class,
        "confusion_matrix": matrix,
        "labels": list(labels),
        "n_samples": len(y_true),
        "labels_present": present,
        "labels_predicted": predicted,
        "labels_absent_from_split": sorted(set(labels) - set(present)),
        "labels_never_predicted": sorted(set(present) - set(predicted)),
    }
    if confidences is not None:
        result["mean_confidence"] = (
            round(sum(map(float, confidences)) / len(confidences), 4) if confidences else None
        )
        result["ece_10_bins"] = expected_calibration_error(correct, confidences)
    return result


def aggregate_runs(runs: Sequence[dict], keys: Sequence[str] = ("accuracy", "macro_f1", "weighted_f1")) -> dict:
    """Mean, sample standard deviation, min and max of metrics across seeds."""

    summary: dict = {"n_runs": len(runs)}
    for key in keys:
        values = [float(run[key]) for run in runs if run.get(key) is not None]
        if not values:
            continue
        mean = sum(values) / len(values)
        std = (
            math.sqrt(sum((v - mean) ** 2 for v in values) / (len(values) - 1))
            if len(values) > 1
            else 0.0
        )
        summary[key] = {
            "mean": round(mean, 4),
            "std": round(std, 4),
            "min": round(min(values), 4),
            "max": round(max(values), 4),
            "values": [round(v, 4) for v in values],
        }
    return summary


def write_json(path: str | Path, payload: dict) -> None:
    Path(path).write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_confusion_matrix_csv(path: str | Path, matrix: Sequence[Sequence[int]], labels: Sequence[str]) -> None:
    with Path(path).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["true\\pred", *labels])
        for label, row in zip(labels, matrix):
            writer.writerow([label, *row])


def write_predictions_csv(
    path: str | Path,
    predictions: Sequence[dict],
) -> None:
    fieldnames = ["id", "true_label", "pred_label", "confidence", "correct"]
    extra = [k for row in predictions[:1] for k in row if k not in fieldnames]
    fieldnames += extra
    with Path(path).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in predictions:
            writer.writerow(row)


def classification_report_text(y_true: Sequence[int], y_pred: Sequence[int], labels: Sequence[str]) -> str:
    from sklearn.metrics import classification_report

    return classification_report(
        y_true,
        y_pred,
        labels=list(range(len(labels))),
        target_names=list(labels),
        zero_division=0,
    )


__all__ = [
    "aggregate_runs",
    "compute_classification_metrics",
    "expected_calibration_error",
    "wilson_interval",
    "classification_report_text",
    "write_json",
    "write_confusion_matrix_csv",
    "write_predictions_csv",
]
