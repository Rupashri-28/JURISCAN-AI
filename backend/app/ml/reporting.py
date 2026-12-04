"""Write complete, self-describing evaluation reports.

Used by the InLegalBERT training and evaluation scripts and by the TF-IDF
baseline, so every model is reported in the same format:

``<prefix>metrics.json``              metrics + dataset/split/model provenance
``<prefix>confusion_matrix.csv``      full label x label matrix
``<prefix>predictions.csv``           one row per evaluated record
``<prefix>classification_report.txt`` scikit-learn text report
``<prefix>report.md``                 human summary with reliability warnings

Every number written here is computed from the predictions passed in; nothing
is estimated or filled in.
"""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

from app.ml.metrics import (
    classification_report_text,
    write_confusion_matrix_csv,
    write_json,
    write_predictions_csv,
)

SMALL_SPLIT = 30  # below this, the report flags metrics as unreliable


def reliability_warnings(metrics: dict, *, min_per_class: int = 5) -> list[str]:
    warnings: list[str] = []
    n = metrics.get("n_samples", 0)
    if n < SMALL_SPLIT:
        ci = metrics.get("accuracy_ci95")
        warnings.append(
            f"Only {n} evaluated records; accuracy 95% CI {ci}. Treat all figures as noisy."
        )
    thin = [
        label
        for label, row in metrics.get("per_class", {}).items()
        if 0 < row["support"] < min_per_class
    ]
    if thin:
        warnings.append(
            f"{len(thin)} label(s) have fewer than {min_per_class} examples; their "
            "per-class scores are not meaningful."
        )
    absent = metrics.get("labels_absent_from_split") or []
    if absent:
        warnings.append(f"{len(absent)} label(s) do not occur in this split and were not evaluated.")
    never = metrics.get("labels_never_predicted") or []
    if never:
        warnings.append(f"{len(never)} label(s) present in the split were never predicted: {', '.join(never[:8])}.")
    return warnings


def write_evaluation_report(
    out_dir: str | Path,
    *,
    metrics: dict,
    rows: Sequence[dict],
    y_true: Sequence[int],
    y_pred: Sequence[int],
    labels: Sequence[str],
    context: dict,
    prefix: str = "",
) -> dict:
    """Write all report files and return the metrics payload that was saved.

    ``context`` must describe the run (task, split, dataset fingerprint, model)
    and is merged into ``metrics.json`` under top-level keys.
    """

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    warnings = reliability_warnings(metrics)
    payload = {**metrics, **context, "warnings": warnings}

    write_json(out / f"{prefix}metrics.json", payload)
    write_confusion_matrix_csv(out / f"{prefix}confusion_matrix.csv", metrics["confusion_matrix"], labels)
    write_predictions_csv(out / f"{prefix}predictions.csv", list(rows))
    (out / f"{prefix}classification_report.txt").write_text(
        classification_report_text(y_true, y_pred, labels), encoding="utf-8"
    )
    (out / f"{prefix}report.md").write_text(_markdown(payload, labels), encoding="utf-8")
    return payload


def _markdown(payload: dict, labels: Sequence[str]) -> str:
    dataset = payload.get("dataset") or {}
    lines = [
        f"# Evaluation report - {payload.get('task', '?')} / {payload.get('split_name', '?')}",
        "",
        f"- Model: {payload.get('model', {}).get('name', '?')} ({payload.get('model', {}).get('kind', '?')})",
        f"- Dataset: {dataset.get('dataset_version', '?')} (`{dataset.get('file_name', '?')}`)",
        f"- Dataset SHA-256: `{dataset.get('sha256', '?')}`",
        f"- Evaluated records: {payload['n_samples']}",
    ]
    if payload.get("seed") is not None:
        lines.append(f"- Seed: {payload['seed']}")
    lines += [
        "",
        "## Overall",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Accuracy | {payload['accuracy']} (95% CI {payload.get('accuracy_ci95')}) |",
        f"| Macro-F1 ({payload.get('macro_f1_scope', '')}) | {payload['macro_f1']} |",
        f"| Macro-F1 (all {len(labels)} labels) | {payload.get('macro_f1_all_labels')} |",
        f"| Weighted-F1 | {payload['weighted_f1']} |",
    ]
    if "ece_10_bins" in payload:
        lines.append(f"| Mean confidence | {payload.get('mean_confidence')} |")
        lines.append(f"| ECE (10 bins) | {payload.get('ece_10_bins')} |")
    lines += ["", "## Per class", "", "| Label | Support | Predicted | Precision | Recall | F1 |", "|---|---|---|---|---|---|"]
    for label in labels:
        row = payload["per_class"][label]
        lines.append(
            f"| {label} | {row['support']} | {row['predicted']} | {row['precision']} | {row['recall']} | {row['f1']} |"
        )
    lines += ["", "## Warnings", ""]
    lines += [f"- {w}" for w in payload["warnings"]] or ["- None."]
    lines.append("")
    return "\n".join(lines)


__all__ = ["reliability_warnings", "write_evaluation_report"]
