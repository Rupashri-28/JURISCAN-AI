#!/usr/bin/env python3
"""TF-IDF + Logistic Regression baseline for JurisScan-AI clause classification.

Uses exactly the same dataset filtering, leakage-safe split and report format
as ``train_inlegalbert.py``, so InLegalBERT can be compared against a simple,
fast model on identical data. InLegalBERT is only worth deploying if it beats
this baseline on the held-out test split.

The regularisation strength ``C`` is chosen on the validation split (never on
test). Logistic regression with the lbfgs solver is deterministic, so repeat
seeds are expected to give identical numbers; they are still run to keep the
output layout identical to the InLegalBERT runs.

Usage
-----
    .venv/Scripts/python.exe scripts/baseline_tfidf.py --task risk \
        --data data/<dataset>.jsonl --seeds 13 42 77
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SCRIPT_DIR.parent
sys.path.insert(0, str(_REPO_ROOT / "backend"))

from app.ml.data import DatasetError  # noqa: E402
from app.ml.experiment import (  # noqa: E402
    ExperimentError,
    default_run_name,
    describe_split,
    load_dataset,
    make_split,
    new_run_dir,
)
from app.ml.labels import LABEL_FIELDS, TEXT_FIELD, task_labels  # noqa: E402
from app.ml.metrics import aggregate_runs, compute_classification_metrics, write_json  # noqa: E402
from app.ml.reporting import write_evaluation_report  # noqa: E402

DEFAULT_DATA = _REPO_ROOT / "data" / "jurisscan_pilot_v0.1.jsonl"
DEFAULT_OUTPUT_ROOT = _REPO_ROOT / "models" / "experiments"
MODEL_KIND = "tfidf-logistic-regression"


def build_pipeline(c_value: float, seed: int):
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline

    return Pipeline(
        [
            (
                "tfidf",
                TfidfVectorizer(
                    lowercase=True,
                    ngram_range=(1, 2),
                    sublinear_tf=True,
                    min_df=1,
                    strip_accents="unicode",
                ),
            ),
            (
                "clf",
                LogisticRegression(
                    C=c_value,
                    class_weight="balanced",
                    max_iter=5000,
                    random_state=seed,
                ),
            ),
        ]
    )


def _predict(pipeline, texts, labels):
    import numpy as np

    probabilities = pipeline.predict_proba(texts)
    classes = list(pipeline.classes_)
    rows = []
    for row in probabilities:
        best = int(np.argmax(row))
        scores = {label: 0.0 for label in labels}
        for column, cls in enumerate(classes):
            scores[cls] = float(row[column])
        rows.append((classes[best], float(row[best]), scores))
    return rows


def evaluate_split(pipeline, records, indices, labels, label_field):
    l2i = {label: i for i, label in enumerate(labels)}
    texts = [str(records[i][TEXT_FIELD]) for i in indices]
    predictions = _predict(pipeline, texts, labels) if texts else []
    y_true = [l2i[str(records[i][label_field])] for i in indices]
    y_pred = [l2i[label] for label, _, _ in predictions]
    confidences = [conf for _, conf, _ in predictions]
    rows = []
    for index, (label, conf, scores), true_id in zip(indices, predictions, y_true):
        top = sorted(scores.items(), key=lambda item: item[1], reverse=True)[:3]
        rows.append(
            {
                "id": records[index]["id"],
                "true_label": labels[true_id],
                "pred_label": label,
                "confidence": round(conf, 6),
                "correct": int(label == labels[true_id]),
                "top3": "; ".join(f"{k}={v:.4f}" for k, v in top),
            }
        )
    metrics = compute_classification_metrics(y_true, y_pred, labels, confidences)
    return metrics, rows, y_true, y_pred


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--task", choices=("category", "risk"), required=True)
    parser.add_argument("--data", default=str(DEFAULT_DATA))
    parser.add_argument("--dataset-version", default=None)
    parser.add_argument("--include-unreviewed", action="store_true",
                        help="Allow v0.1 / UNREVIEWED labels (smoke tests only).")
    parser.add_argument("--split-seed", type=int, default=42)
    parser.add_argument("--split-file", default=None, help="Reuse a saved split.json (verified by dataset SHA-256).")
    parser.add_argument("--seeds", type=int, nargs="+", default=[13, 42, 77])
    parser.add_argument("--c-grid", type=float, nargs="+", default=[0.1, 1.0, 10.0])
    parser.add_argument("--output-root", default=str(DEFAULT_OUTPUT_ROOT))
    parser.add_argument("--run-name", default=None)
    args = parser.parse_args(argv)

    labels = list(task_labels(args.task))
    label_field = LABEL_FIELDS[args.task]

    try:
        records, fingerprint, selection = load_dataset(
            args.data, include_unreviewed=args.include_unreviewed, dataset_version=args.dataset_version
        )
        splits, split_info = make_split(records, fingerprint, seed=args.split_seed, split_file=args.split_file)
        if len({str(records[i][label_field]) for i in splits["train"]}) < 2:
            raise ExperimentError("The training split needs at least two classes.")
        run_dir = new_run_dir(args.output_root, args.task, args.run_name or default_run_name("baseline"))
    except (DatasetError, ExperimentError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    write_json(run_dir / "split.json", split_info)
    print(f"Task: {args.task}   records used: {selection['records_used']}/{selection['records_total']}")
    print(f"Dataset: {fingerprint['dataset_version']} sha256={fingerprint['sha256'][:16]}...")
    print(f"Split: {describe_split(records, splits, label_field)}")

    train_texts = [str(records[i][TEXT_FIELD]) for i in splits["train"]]
    train_y = [str(records[i][label_field]) for i in splits["train"]]

    test_runs = []
    for seed in args.seeds:
        selection_log = []
        best = None
        for c_value in args.c_grid:
            pipeline = build_pipeline(c_value, seed).fit(train_texts, train_y)
            val_metrics, *_ = evaluate_split(pipeline, records, splits["val"], labels, label_field)
            selection_log.append({"C": c_value, "val_macro_f1": val_metrics["macro_f1"]})
            if best is None or val_metrics["macro_f1"] > best[0]:
                best = (val_metrics["macro_f1"], c_value, pipeline)
        best_val, best_c, pipeline = best

        seed_dir = run_dir / f"seed_{seed}"
        context_base = {
            "task": args.task,
            "seed": seed,
            "model": {"kind": MODEL_KIND, "name": MODEL_KIND, "C": best_c, "c_selection": selection_log},
            "dataset": fingerprint,
            "data_selection": selection,
            "split_seed": split_info["split"].get("seed"),
            "split_algorithm": split_info["split"].get("algorithm"),
            "n_train": len(splits["train"]),
            "n_val": len(splits["val"]),
            "n_test": len(splits["test"]),
            "best_val_macro_f1": best_val,
        }
        for split_name in ("val", "test"):
            metrics, rows, y_true, y_pred = evaluate_split(
                pipeline, records, splits[split_name], labels, label_field
            )
            saved = write_evaluation_report(
                seed_dir,
                metrics=metrics,
                rows=rows,
                y_true=y_true,
                y_pred=y_pred,
                labels=labels,
                context={**context_base, "split_name": split_name},
                prefix=f"{split_name}_",
            )
            if split_name == "test":
                test_runs.append(saved)
        print(f"seed {seed}: C={best_c} val_macro_f1={best_val:.4f} test_macro_f1={test_runs[-1]['macro_f1']:.4f}")

    summary = {
        "task": args.task,
        "model": {"kind": MODEL_KIND},
        "dataset": fingerprint,
        "data_selection": selection,
        "seeds": args.seeds,
        "test_aggregate": aggregate_runs(test_runs),
        "note": "lbfgs logistic regression is deterministic; identical results across seeds are expected.",
    }
    write_json(run_dir / "summary.json", summary)
    print(f"\nOutputs: {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
