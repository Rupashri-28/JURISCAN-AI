#!/usr/bin/env python3
"""Fine-tune ``law-ai/InLegalBERT`` for one JurisScan-AI classification task.

Two independent experiments are supported via ``--task``:

* ``category`` - classify clause text into 25 clause categories.
* ``risk``     - classify clause text into LOW / MEDIUM / HIGH risk.

Only ``clause_text`` is used as input. Answer-derived fields (``risk_reason``,
``legal_reference``, ``risk_type``, ``notes``, annotations...) are never used
as features.

Data and splits (v0.2)
----------------------
* Only records whose labels are trainable (``adjudication.status`` in
  SINGLE_ANNOTATED / AGREED / ADJUDICATED) are used. v0.1 pilot data and
  UNREVIEWED records need ``--include-unreviewed`` and are for smoke tests only.
* One leakage-safe, label-aware split is shared by both tasks: clauses from the
  same ``source_document_id``, the same ``split_group_id`` or with identical
  text always land in the same split (``app/ml/splits.py``).
* ``split.json`` stores record ids plus the dataset SHA-256, so the split can
  be re-used and verified by ``evaluate_inlegalbert.py``.

Runs
----
* ``--seeds`` repeats training with several seeds on the same split; each epoch
  uses a different, reproducible example order.
* Each run writes to a new ``<output-root>/<task>/<run-name>/`` and never
  touches ``models/inlegalbert_<task>/`` (the deployed checkpoint).
* The seed with the best *validation* macro-F1 is copied to ``best/`` with its
  test ``metrics.json``; test results never influence selection.

Usage
-----
    .venv/Scripts/python.exe scripts/train_inlegalbert.py --task risk --data data/<v0.2>.jsonl --seeds 13 42 77

    # Plan only: load, filter, split and print coverage; writes nothing.
    .venv/Scripts/python.exe scripts/train_inlegalbert.py --task risk --validate-only
"""

from __future__ import annotations

import argparse
import copy
import importlib
import shutil
import sys
from collections import Counter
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
from app.ml.inference import checkpoint_fingerprint  # noqa: E402
from app.ml.labels import (  # noqa: E402
    LABEL_FIELDS,
    MODEL_NAME,
    TEXT_FIELD,
    label2id,
    task_labels,
)
from app.ml.metrics import (  # noqa: E402
    aggregate_runs,
    compute_classification_metrics,
    write_json,
)
from app.ml.reporting import write_evaluation_report  # noqa: E402
from app.ml.splits import epoch_order  # noqa: E402

DEFAULT_DATA = _REPO_ROOT / "data" / "jurisscan_pilot_v0.1.jsonl"
DEFAULT_OUTPUT_ROOT = _REPO_ROOT / "models" / "experiments"


def _torch():
    return importlib.import_module("torch")


def _transformers():
    return importlib.import_module("transformers")


def set_seed(seed: int) -> None:
    torch = _torch()
    import random

    import numpy as np

    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)
        torch.backends.cudnn.deterministic = True
        torch.backends.cudnn.benchmark = False


def resolve_device(preference: str):
    torch = _torch()
    preference = (preference or "auto").lower()
    if preference == "auto":
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    elif preference == "cuda":
        if not torch.cuda.is_available():
            raise RuntimeError("--device cuda requested but CUDA is not available.")
        device = torch.device("cuda")
    elif preference == "cpu":
        device = torch.device("cpu")
    else:
        raise ValueError(f"Unsupported device: {preference!r}")
    print(f"Device: {device}" + (f" ({torch.cuda.get_device_name(0)})" if device.type == "cuda" else ""))
    return device


def class_weight_vector(train_labels, n_classes: int, mode: str):
    """Return a per-class loss weight tensor, or None when mode == 'none'.

    * ``inverse``       - w_c = N / (n_classes * count_c)
    * ``sqrt_inverse``  - w_c = sqrt(N / (n_classes * count_c))

    Both equal 1.0 when classes are perfectly uniform and reduce the pull of
    over-represented classes. Classes with zero training examples get weight 0
    removed-pull semantics replaced by a neutral 1.0 (safe: their loss term is
    never selected as the target).
    """

    if mode == "none":
        return None
    torch = _torch()
    counts = Counter(train_labels)
    total = len(train_labels)
    weights = []
    for index in range(n_classes):
        count = counts.get(index, 0)
        if count == 0:
            weights.append(1.0)
        elif mode == "inverse":
            weights.append(total / (n_classes * count))
        elif mode == "sqrt_inverse":
            weights.append((total / (n_classes * count)) ** 0.5)
        else:
            raise ValueError(f"Unsupported class-weight mode: {mode!r}")
    return torch.tensor(weights, dtype=torch.float32)


def tokenize_split(tokenizer, records, indices, text_field, max_length):
    texts = [str(records[i][text_field]) for i in indices]
    return tokenizer(
        texts,
        truncation=True,
        padding="max_length",
        max_length=max_length,
        return_tensors="pt",
    )


def run_epoch(
    model,
    optimizer,
    scheduler,
    criterion,
    data,
    label_ids,
    device,
    batch_size,
    *,
    train: bool,
    grad_clip: float | None,
    fp16: bool,
    order=None,
):
    """Run one pass over an encoded split.

    ``data`` is the batched tokenizer output whose rows correspond one-to-one
    with ``label_ids``; batches are drawn by position so predictions always
    align with the ground-truth label ids. ``order`` is the training-example
    order for this epoch (see :func:`app.ml.splits.epoch_order`); evaluation
    always uses the natural order.
    """

    torch = _torch()
    import numpy as np

    model.train() if train else model.eval()
    # A new, reproducible order every epoch (v0.1 reused one fixed order).
    order = order if order is not None else np.arange(len(label_ids))

    total_loss = 0.0
    n_seen = 0
    all_logits = []

    for start in range(0, len(order), batch_size):
        batch = [int(index) for index in order[start : start + batch_size]]
        input_ids = data["input_ids"][batch].to(device)
        attention_mask = data["attention_mask"][batch].to(device)
        labels = torch.tensor([label_ids[i] for i in batch], dtype=torch.long).to(device)

        use_amp = fp16 and device.type == "cuda"
        context = torch.autocast(device_type="cuda", dtype=torch.float16) if use_amp else _nullcontext()
        with torch.set_grad_enabled(train), context:
            logits = model(input_ids=input_ids, attention_mask=attention_mask).logits
            loss = criterion(logits, labels)

        if train:
            optimizer.zero_grad()
            loss.backward()
            if grad_clip is not None:
                torch.nn.utils.clip_grad_norm_(model.parameters(), grad_clip)
            optimizer.step()
            if scheduler is not None:
                scheduler.step()

        total_loss += float(loss.item()) * len(batch)
        n_seen += len(batch)
        if not train and device.type == "cuda":
            all_logits.append(logits.detach().cpu())
        elif not train:
            all_logits.append(logits.detach())

    if train:
        return total_loss / max(n_seen, 1), None, None, None
    logits = torch.cat(all_logits, dim=0)
    probabilities = torch.softmax(logits, dim=-1)
    prediction_ids = probabilities.argmax(dim=-1).tolist()
    confidences = probabilities.max(dim=-1).values.float().tolist()
    return total_loss / max(n_seen, 1), prediction_ids, confidences, probabilities.float().cpu()


class _nullcontext:
    def __enter__(self):
        return None

    def __exit__(self, *exc):
        return False


def _prediction_rows(records, indices, labels, label_ids, pred_ids, confidences, probabilities):
    rows = []
    for position, (index, true_id, pred_id, conf) in enumerate(zip(indices, label_ids, pred_ids, confidences)):
        row = probabilities[position].tolist()
        top = sorted(range(len(labels)), key=lambda i: row[i], reverse=True)[:3]
        rows.append(
            {
                "id": records[index]["id"],
                "true_label": labels[true_id],
                "pred_label": labels[pred_id],
                "confidence": round(float(conf), 6),
                "correct": int(true_id == pred_id),
                "top3": "; ".join(f"{labels[i]}={row[i]:.4f}" for i in top),
            }
        )
    return rows


def train_one_seed(args, seed, records, splits, labels, label_field, run_dir, context_base):
    torch = _torch()
    transformers = _transformers()
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    set_seed(seed)
    device = resolve_device(args.device)
    use_fp16 = device.type == "cuda" and not args.no_fp16
    l2i = label2id(tuple(labels))

    tokenizer = AutoTokenizer.from_pretrained(args.model_name)
    model = AutoModelForSequenceClassification.from_pretrained(
        args.model_name,
        num_labels=len(labels),
        id2label={i: label for i, label in enumerate(labels)},
        label2id=dict(l2i),
    )
    model.to(device)

    encodings = {
        name: tokenize_split(tokenizer, records, splits[name], TEXT_FIELD, args.max_length)
        for name in ("train", "val", "test")
    }
    label_ids = {name: [l2i[str(records[i][label_field])] for i in splits[name]] for name in encodings}

    weights = class_weight_vector(label_ids["train"], len(labels), args.class_weight)
    criteria = (
        torch.nn.CrossEntropyLoss(weight=weights.to(device))
        if weights is not None
        else torch.nn.CrossEntropyLoss()
    )
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.learning_rate)
    steps_per_epoch = max(1, (len(splits["train"]) + args.batch_size - 1) // args.batch_size)
    total_steps = steps_per_epoch * args.epochs
    scheduler = transformers.get_linear_schedule_with_warmup(
        optimizer, num_warmup_steps=int(total_steps * args.warmup_ratio), num_training_steps=total_steps
    )

    best_val, best_state, best_epoch = None, None, None
    patience_left = args.patience
    history = []
    for epoch in range(1, args.epochs + 1):
        order = epoch_order(len(label_ids["train"]), seed, epoch)
        train_loss, *_ = run_epoch(
            model, optimizer, scheduler, criteria, encodings["train"], label_ids["train"],
            device, args.batch_size, train=True, grad_clip=args.max_grad_norm, fp16=use_fp16, order=order,
        )
        val_loss, val_pred, _, _ = run_epoch(
            model, optimizer, scheduler, criteria, encodings["val"], label_ids["val"],
            device, args.batch_size, train=False, grad_clip=None, fp16=use_fp16,
        )
        val_metrics = compute_classification_metrics(label_ids["val"], val_pred, labels)
        history.append(
            {
                "epoch": epoch,
                "train_loss": round(float(train_loss), 5),
                "val_loss": round(float(val_loss), 5),
                "val_accuracy": val_metrics["accuracy"],
                "val_macro_f1": val_metrics["macro_f1"],
                "first_train_ids": [records[splits["train"][i]]["id"] for i in order[:3]],
            }
        )
        print(f"  seed {seed} epoch {epoch:2d}: train_loss={train_loss:.4f} "
              f"val_loss={val_loss:.4f} val_macro_f1={val_metrics['macro_f1']:.3f}")
        if best_val is None or val_metrics["macro_f1"] > best_val:
            best_val, best_epoch = val_metrics["macro_f1"], epoch
            patience_left = args.patience
            best_state = copy.deepcopy({k: v.detach().cpu() for k, v in model.state_dict().items()})
        else:
            patience_left -= 1
            if patience_left <= 0:
                print(f"  seed {seed}: early stopping at epoch {epoch}.")
                break

    model.load_state_dict(best_state)
    seed_dir = run_dir / f"seed_{seed}"
    seed_dir.mkdir(parents=True, exist_ok=True)
    write_json(seed_dir / "training_history.json", history)

    context = {
        **context_base,
        "seed": seed,
        "best_epoch": best_epoch,
        "best_val_macro_f1": round(float(best_val), 4),
    }
    saved = {}
    for split_name in ("val", "test"):
        _, pred, conf, probs = run_epoch(
            model, optimizer, scheduler, criteria, encodings[split_name], label_ids[split_name],
            device, args.batch_size, train=False, grad_clip=None, fp16=use_fp16,
        )
        metrics = compute_classification_metrics(label_ids[split_name], pred, labels, conf)
        rows = _prediction_rows(records, splits[split_name], labels, label_ids[split_name], pred, conf, probs)
        saved[split_name] = write_evaluation_report(
            seed_dir,
            metrics=metrics,
            rows=rows,
            y_true=label_ids[split_name],
            y_pred=pred,
            labels=labels,
            context={**context, "split_name": split_name},
            prefix=f"{split_name}_",
        )

    if args.save_checkpoints != "none":
        best_dir = seed_dir / "best"
        model.save_pretrained(best_dir)
        tokenizer.save_pretrained(best_dir)
        write_json(best_dir / "label_map.json", {
            "task": args.task,
            "model_name": args.model_name,
            "label_field": label_field,
            "text_field": TEXT_FIELD,
            "labels": list(labels),
            "label2id": dict(l2i),
        })
        write_json(best_dir / "training_args.json", {k: str(v) for k, v in vars(args).items()})
    return saved


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--task", choices=("category", "risk"), default="category")
    parser.add_argument("--data", default=str(DEFAULT_DATA))
    parser.add_argument("--dataset-version", default=None)
    parser.add_argument("--include-unreviewed", action="store_true",
                        help="Allow v0.1 / UNREVIEWED labels (smoke tests only; never for a deployable model).")
    parser.add_argument("--output-root", "--output-dir", dest="output_root", default=str(DEFAULT_OUTPUT_ROOT),
                        help="Runs are written to <output-root>/<task>/<run-name>/.")
    parser.add_argument("--run-name", default=None)
    parser.add_argument("--model-name", default=MODEL_NAME,
                        help="Pretrained checkpoint to initialise from (default: law-ai/InLegalBERT).")
    parser.add_argument("--seeds", type=int, nargs="+", default=[42],
                        help="Training seeds; each gets its own model on the same split.")
    parser.add_argument("--split-seed", type=int, default=42)
    parser.add_argument("--split-file", default=None, help="Reuse a saved split.json (verified by dataset SHA-256).")
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--learning-rate", type=float, default=2e-5)
    parser.add_argument("--max-length", type=int, default=256)
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    parser.add_argument("--no-fp16", action="store_true", help="Disable fp16 on CUDA.")
    parser.add_argument("--patience", type=int, default=2,
                        help="Early-stopping patience in epochs on validation macro-F1.")
    parser.add_argument("--class-weight", choices=("none", "inverse", "sqrt_inverse"), default="sqrt_inverse")
    parser.add_argument("--warmup-ratio", type=float, default=0.1)
    parser.add_argument("--max-grad-norm", type=float, default=1.0)
    parser.add_argument("--save-checkpoints", choices=("best", "all", "none"), default="best",
                        help="Keep the checkpoint of the best-validation seed only, every seed, or none.")
    parser.add_argument("--validate-only", action="store_true",
                        help="Load, filter and split the data, print the plan and exit. Writes nothing.")
    args = parser.parse_args(argv)

    labels = list(task_labels(args.task))
    label_field = LABEL_FIELDS[args.task]

    try:
        records, fingerprint, selection = load_dataset(
            args.data, include_unreviewed=args.include_unreviewed, dataset_version=args.dataset_version
        )
        splits, split_info = make_split(records, fingerprint, seed=args.split_seed, split_file=args.split_file)
    except (DatasetError, ExperimentError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    coverage = describe_split(records, splits, label_field)
    print(f"Task:        {args.task}")
    print(f"Dataset:     {fingerprint['dataset_version']}  sha256={fingerprint['sha256']}")
    print(f"Records:     {selection['records_used']} used / {selection['records_total']} total "
          f"(excluded: {selection['excluded_by_status'] or 'none'})")
    print(f"Split:       {split_info['split']['records_per_split']} "
          f"({split_info['split']['algorithm']}, seed {split_info['split']['seed']}, leakage check passed)")
    for name in ("train", "val", "test"):
        missing = sorted(set(labels) - set(coverage[name]))
        print(f"  {name:5s} {len(splits[name]):5d} records, {len(coverage[name]):2d}/{len(labels)} labels"
              + (f"; missing: {', '.join(missing[:6])}{' ...' if len(missing) > 6 else ''}" if missing else ""))
    if args.include_unreviewed:
        print("NOTE: unreviewed labels included; results are a pipeline smoke test only.")

    if args.validate_only:
        print("validate-only: nothing written, no model loaded.")
        return 0

    try:
        run_dir = new_run_dir(args.output_root, args.task, args.run_name or default_run_name("inlegalbert"))
    except ExperimentError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    write_json(run_dir / "split.json", split_info)
    write_json(run_dir / "training_args.json", {k: str(v) for k, v in vars(args).items()})

    context_base = {
        "task": args.task,
        "model": {"kind": "inlegalbert-finetuned", "name": args.model_name},
        "dataset": fingerprint,
        "data_selection": selection,
        "split_seed": split_info["split"].get("seed"),
        "split_algorithm": split_info["split"].get("algorithm"),
        "n_train": len(splits["train"]),
        "n_val": len(splits["val"]),
        "n_test": len(splits["test"]),
        "class_weight": args.class_weight,
        "include_unreviewed": args.include_unreviewed,
    }

    results = {}
    for seed in args.seeds:
        print(f"\nTraining seed {seed}...")
        results[seed] = train_one_seed(args, seed, records, splits, labels, label_field, run_dir, context_base)

    # Select by validation macro-F1 only; ties go to the earlier seed.
    selected = max(args.seeds, key=lambda s: (results[s]["val"]["macro_f1"], -args.seeds.index(s)))
    aggregate = aggregate_runs([results[s]["test"] for s in args.seeds])
    selected_metrics = {
        **results[selected]["test"],
        "selected_seed": selected,
        "selection": "highest validation macro-F1",
        "seed_aggregate_test": aggregate,
    }
    write_json(run_dir / "metrics.json", selected_metrics)
    write_json(run_dir / "summary.json", {
        "task": args.task,
        "dataset": fingerprint,
        "seeds": args.seeds,
        "selected_seed": selected,
        "val_macro_f1_by_seed": {str(s): results[s]["val"]["macro_f1"] for s in args.seeds},
        "test_aggregate": aggregate,
    })

    if args.save_checkpoints != "none":
        shutil.copytree(run_dir / f"seed_{selected}" / "best", run_dir / "best")
        if args.save_checkpoints == "best":
            for seed in args.seeds:
                shutil.rmtree(run_dir / f"seed_{seed}" / "best", ignore_errors=True)
        # Ties these metrics to these exact weights; promote_checkpoint.py checks it.
        selected_metrics["checkpoint_id"] = checkpoint_fingerprint(run_dir / "best")
        write_json(run_dir / "metrics.json", selected_metrics)

    print(f"\nSelected seed {selected} (val macro-F1 {results[selected]['val']['macro_f1']:.4f}).")
    for key in ("accuracy", "macro_f1", "weighted_f1"):
        entry = aggregate.get(key)
        if entry:
            print(f"test {key:12s} mean={entry['mean']:.4f} std={entry['std']:.4f} over {aggregate['n_runs']} seed(s)")
    print(f"Outputs: {run_dir}")
    if args.include_unreviewed:
        print("NOTE: trained on unreviewed labels; do not deploy.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
