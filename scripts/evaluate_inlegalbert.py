#!/usr/bin/env python3
"""Evaluate a fine-tuned InLegalBERT checkpoint on a held-out split.

Works with both
* v0.2 runs from ``train_inlegalbert.py`` (``<run>/best`` + ``<run>/split.json``,
  record ids + dataset SHA-256, verified before evaluating), and
* the legacy v0.1 pilot checkpoints (``models/inlegalbert_<task>/best`` +
  position-based ``split.json``; reported as unverifiable).

Fixes over v0.1:
* Macro-F1 averages over labels that occur in the split's ground truth or
  predictions; v0.1 averaged over all 25 categories, scoring every category
  missing from a 14-record split as 0. Both values are reported.
* Reports are written to a new directory (default
  ``models/evaluations/<task>/...``), never into the checkpoint folder.
* The dataset used must match the hash recorded with the split.
* Every report includes dataset version/hash, checkpoint fingerprint,
  confidence intervals, calibration (ECE), per-class support, labels absent or
  never predicted, top-3 probabilities per record and a Markdown summary.

Usage
-----
    .venv/Scripts/python.exe scripts/evaluate_inlegalbert.py --task category
    .venv/Scripts/python.exe scripts/evaluate_inlegalbert.py --task risk \
        --model-dir models/experiments/risk/<run>/best --data data/<v0.2>.jsonl
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SCRIPT_DIR.parent
sys.path.insert(0, str(_REPO_ROOT / "backend"))

from app.ml.data import DatasetError, load_jsonl  # noqa: E402
from app.ml.experiment import ExperimentError, verify_split_dataset  # noqa: E402
from app.ml.inference import checkpoint_fingerprint  # noqa: E402
from app.ml.labels import LABEL_FIELDS, TEXT_FIELD  # noqa: E402
from app.ml.metrics import compute_classification_metrics  # noqa: E402
from app.ml.reporting import write_evaluation_report  # noqa: E402
from app.ml.splits import dataset_fingerprint, resolve_split_indices  # noqa: E402

DEFAULT_DATA = _REPO_ROOT / "data" / "jurisscan_pilot_v0.1.jsonl"
DEFAULT_MODELS_ROOT = _REPO_ROOT / "models"


def _default_model_dir(task: str, models_root: Path) -> Path:
    return models_root / f"inlegalbert_{task}" / "best"


def _output_dir(args, task: str, checkpoint_id: str) -> Path:
    if args.output_dir:
        out = Path(args.output_dir).resolve()
    else:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out = (DEFAULT_MODELS_ROOT / "evaluations" / task / f"{args.split}-{checkpoint_id}-{stamp}").resolve()
    if any(part.startswith("inlegalbert_") for part in out.parts):
        raise ExperimentError(f"Refusing to write evaluation output inside a checkpoint folder: {out}")
    if out.exists() and any(out.iterdir()):
        raise ExperimentError(f"Output directory is not empty: {out}")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--task", choices=("category", "risk"), default="category")
    parser.add_argument("--data", default=str(DEFAULT_DATA))
    parser.add_argument("--dataset-version", default=None)
    parser.add_argument("--models-root", default=str(DEFAULT_MODELS_ROOT),
                        help="Holds legacy inlegalbert_<task>/ checkpoints (used when --model-dir is omitted).")
    parser.add_argument("--model-dir", default=None, help="Checkpoint directory (e.g. <run>/best).")
    parser.add_argument("--split-file", default=None,
                        help="split.json to use (default: next to the checkpoint's parent).")
    parser.add_argument("--split", choices=("train", "val", "test"), default="test")
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--max-length", type=int, default=256)
    args = parser.parse_args(argv)

    model_dir = Path(args.model_dir) if args.model_dir else _default_model_dir(args.task, Path(args.models_root))
    split_path = Path(args.split_file) if args.split_file else model_dir.parent / "split.json"
    for path, what in ((model_dir, "checkpoint"), (split_path, "split file")):
        if not path.exists():
            print(f"ERROR: {what} not found: {path}", file=sys.stderr)
            return 2

    try:
        records = load_jsonl(args.data)
        fingerprint = dataset_fingerprint(args.data, records, dataset_version=args.dataset_version)
        payload = json.loads(split_path.read_text(encoding="utf-8"))
        warnings = verify_split_dataset(payload, fingerprint, records)
        indices = resolve_split_indices(records, payload, args.split)
        checkpoint_id = checkpoint_fingerprint(model_dir)
        out_dir = _output_dir(args, args.task, checkpoint_id)
    except (DatasetError, ExperimentError, KeyError, ValueError, IndexError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if not indices:
        print(f"ERROR: split {args.split!r} is empty.", file=sys.stderr)
        return 2

    from app.ml.predictor import load_predictor

    predictor = load_predictor(args.task, model_dir, device=args.device, max_length=args.max_length)
    labels = list(predictor.labels)
    label_field = LABEL_FIELDS[args.task]
    unknown = sorted({str(records[i][label_field]) for i in indices} - set(labels))
    if unknown:
        print(f"ERROR: dataset labels not in the checkpoint's label set: {unknown}", file=sys.stderr)
        return 2

    print(f"Task:       {args.task}")
    print(f"Split:      {args.split} ({len(indices)} records) from {split_path}")
    print(f"Checkpoint: {model_dir} ({checkpoint_id})")
    print(f"Dataset:    {fingerprint['dataset_version']} sha256={fingerprint['sha256'][:16]}...")
    for warning in warnings:
        print(f"WARNING:    {warning}")

    predictions = predictor.predict([str(records[i][TEXT_FIELD]) for i in indices], batch_size=args.batch_size)
    l2i = {label: i for i, label in enumerate(labels)}
    y_true = [l2i[str(records[i][label_field])] for i in indices]
    y_pred = [l2i[p.label] for p in predictions]
    confidences = [p.confidence for p in predictions]
    rows = []
    for index, prediction, true_id in zip(indices, predictions, y_true):
        top = sorted(prediction.scores.items(), key=lambda item: item[1], reverse=True)[:3]
        rows.append(
            {
                "id": records[index]["id"],
                "true_label": labels[true_id],
                "pred_label": prediction.label,
                "confidence": prediction.confidence,
                "correct": int(prediction.label == labels[true_id]),
                "top3": "; ".join(f"{k}={v:.4f}" for k, v in top),
            }
        )

    metrics = compute_classification_metrics(y_true, y_pred, labels, confidences)
    context = {
        "task": args.task,
        "split_name": args.split,
        "model": {
            "kind": "inlegalbert-finetuned",
            "name": str(model_dir),
            "checkpoint_id": checkpoint_id,
        },
        "dataset": fingerprint,
        "split_file": str(split_path.resolve()),
        "split_format": payload.get("format", "legacy-v0.1"),
        "split_verification_warnings": warnings,
        "n_test" if args.split == "test" else f"n_{args.split}": len(indices),
    }
    saved = write_evaluation_report(
        out_dir, metrics=metrics, rows=rows, y_true=y_true, y_pred=y_pred, labels=labels, context=context
    )

    print(f"\n=== {args.task} / {args.split} ===")
    print(f"accuracy        : {saved['accuracy']:.4f}  (95% CI {saved['accuracy_ci95']})")
    print(f"macro-F1        : {saved['macro_f1']:.4f}  ({saved['macro_f1_scope']})")
    print(f"macro-F1 (all)  : {saved['macro_f1_all_labels']:.4f}")
    print(f"weighted-F1     : {saved['weighted_f1']:.4f}")
    print(f"ECE (10 bins)   : {saved['ece_10_bins']}")
    for warning in saved["warnings"]:
        print(f"WARNING: {warning}")
    print(f"\nReport: {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
