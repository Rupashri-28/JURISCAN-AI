#!/usr/bin/env python3
"""Promote a finished InLegalBERT experiment to the deployed checkpoint, or roll back.

Nothing is changed unless you pass ``--confirm``. Without it, ``promote`` and
``rollback`` only print the checks and what they would do.

Checks before promotion (all must pass):
  run_layout            best/ (config, weights, tokenizer, label_map), metrics.json, split.json
  run_location          the run is an experiment folder, not a deployed checkpoint or backup
  metrics_scope         metrics are this task's held-out test split
  metrics_complete      metrics come from a finished train_inlegalbert.py run
  reviewed_labels_only  the run did not use --include-unreviewed
  labels                classifier head, label_map and metrics use the canonical labels
  checkpoint_identity   the weights are the ones whose metrics were recorded
  dataset_hash_recorded metrics.json and split.json record the same dataset SHA-256
  dataset_file_matches  --data is that exact file and the split's records are unchanged
  quality_gate          the application's ML gate (ML_GATE_* settings) approves the run
  beats_baseline        (with --baseline-run) higher test macro-F1 than TF-IDF on the same split
  not_already_deployed  the candidate is not the current checkpoint
  load_check            the checkpoint loads on CPU and predicts (skip with --skip-load-check)

The current deployed folder is backed up to models/checkpoint_backups/<task>/
and verified by SHA-256 before it is replaced; every action is logged in
history.jsonl there. Backups are never deleted by this script.

Usage
-----
    # Dry run (default): show checks and plan
    .venv/Scripts/python.exe scripts/promote_checkpoint.py promote --task risk \
        --run models/experiments/risk/<run> --data data/<dataset>.jsonl
    # Do it
    .venv/Scripts/python.exe scripts/promote_checkpoint.py promote ... --confirm
    # Undo the most recent promotion/rollback, or restore a specific backup
    .venv/Scripts/python.exe scripts/promote_checkpoint.py rollback --task risk --confirm
    .venv/Scripts/python.exe scripts/promote_checkpoint.py rollback --task risk --backup <id> --confirm
    # Show history and backups
    .venv/Scripts/python.exe scripts/promote_checkpoint.py history --task risk
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SCRIPT_DIR.parent
sys.path.insert(0, str(_REPO_ROOT / "backend"))

from app.ml.inference import GateThresholds, checkpoint_fingerprint  # noqa: E402
from app.ml.promotion import (  # noqa: E402
    PromotionError,
    inspect_run,
    list_backups,
    promote,
    read_history,
    rollback,
    task_dir,
    verify_backup,
)

DEFAULT_MODELS_ROOT = _REPO_ROOT / "models"


def _app_thresholds() -> GateThresholds:
    """The thresholds the running application enforces (ML_GATE_* settings)."""

    from app.config import settings

    return GateThresholds(
        min_test_samples=settings.ml_gate_min_test_samples,
        min_macro_f1=settings.ml_gate_min_macro_f1,
        require_all_labels_predicted=settings.ml_gate_require_all_labels_predicted,
    )


def _thresholds(args) -> GateThresholds:
    base = _app_thresholds()
    # Command-line values may only make the gate stricter.
    return GateThresholds(
        min_test_samples=max(base.min_test_samples, args.min_test_samples or 0),
        min_macro_f1=max(base.min_macro_f1, args.min_macro_f1 or 0.0),
        require_all_labels_predicted=base.require_all_labels_predicted,
    )


def cmd_promote(args) -> int:
    thresholds = _thresholds(args)
    plan = inspect_run(
        args.task,
        args.run,
        models_root=args.models_root,
        data_path=args.data,
        thresholds=thresholds,
        baseline_run=args.baseline_run,
        load_check=not args.skip_load_check,
    )
    print(f"Task:       {args.task}")
    print(f"Candidate:  {plan.run_dir} ({plan.candidate_id})")
    print(f"Deployed:   {plan.target_dir} ({plan.current_id or 'none'})")
    print(f"Gate:       min_test_samples={thresholds.min_test_samples} "
          f"min_macro_f1={thresholds.min_macro_f1} "
          f"all_labels_predicted={thresholds.require_all_labels_predicted}")
    print("\nChecks:")
    for check in plan.checks:
        print(f"  [{'PASS' if check.ok else 'FAIL'}] {check.name:22s} {check.detail}")

    if not plan.ok:
        print("\nNot eligible for promotion. Nothing was changed.")
        return 1
    if not args.confirm:
        print("\nEligible. Dry run only: re-run with --confirm to back up the current "
              "checkpoint and promote this run.")
        return 0
    try:
        record = promote(plan, note=args.note)
    except PromotionError as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        return 2
    print(f"\nPromoted {record['checkpoint_id']} to {plan.target_dir}.")
    print(f"Backup of the previous state: {record['backup_id']}")
    print("Running backends pick up the new checkpoint on the next document "
          "(cache key = checkpoint fingerprint).")
    return 0


def cmd_rollback(args) -> int:
    root = Path(args.models_root).resolve()
    history = read_history(root, args.task)
    backup_id = args.backup or (history[-1]["backup_id"] if history else None)
    if backup_id is None:
        print("ERROR: no promotion history; pass --backup <id> (see 'history').", file=sys.stderr)
        return 2
    try:
        manifest = verify_backup(root, args.task, backup_id)
    except PromotionError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    target = task_dir(root, args.task)
    current = checkpoint_fingerprint(target / "best") if (target / "best" / "config.json").exists() else None
    restores = "no deployed checkpoint (removes it)" if manifest.get("empty") else manifest.get("checkpoint_id")
    print(f"Task:      {args.task}")
    print(f"Current:   {current or 'none'}")
    print(f"Restore:   backup {backup_id} -> {restores} (integrity verified)")
    if not args.confirm:
        print("\nDry run only: re-run with --confirm. The current state is backed up first.")
        return 0
    try:
        entry = rollback(root, args.task, backup_id=backup_id, note=args.note)
    except PromotionError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(f"\nRolled back. Previous state saved as backup {entry['backup_id']}.")
    return 0


def cmd_history(args) -> int:
    root = Path(args.models_root).resolve()
    target = task_dir(root, args.task)
    current = checkpoint_fingerprint(target / "best") if (target / "best" / "config.json").exists() else None
    print(f"Deployed {args.task}: {current or 'none'}")
    print("\nHistory:")
    for entry in read_history(root, args.task) or []:
        print(f"  {entry['at']}  {entry['action']:8s} -> {entry.get('checkpoint_id')}  "
              f"(backup {entry['backup_id']})")
    print("\nBackups:")
    for manifest in list_backups(root, args.task):
        print(f"  {manifest['backup_id']}  {manifest['reason']}  "
              f"checkpoint={manifest.get('checkpoint_id') or 'none'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p):
        p.add_argument("--task", choices=("category", "risk"), required=True)
        p.add_argument("--models-root", default=str(DEFAULT_MODELS_ROOT))

    p = sub.add_parser("promote", help="Check a run and (with --confirm) deploy it.")
    common(p)
    p.add_argument("--run", required=True, help="Experiment run folder from train_inlegalbert.py.")
    p.add_argument("--data", required=True, help="The dataset file the run was trained on.")
    p.add_argument("--baseline-run", default=None, help="TF-IDF baseline run the candidate must beat.")
    p.add_argument("--min-macro-f1", type=float, default=None, help="Stricter than ML_GATE_MIN_MACRO_F1.")
    p.add_argument("--min-test-samples", type=int, default=None, help="Stricter than ML_GATE_MIN_TEST_SAMPLES.")
    p.add_argument("--skip-load-check", action="store_true", help="Do not load the model (no PyTorch).")
    p.add_argument("--note", default=None)
    p.add_argument("--confirm", action="store_true", help="Actually back up and promote.")
    p.set_defaults(func=cmd_promote)

    p = sub.add_parser("rollback", help="Restore a verified backup.")
    common(p)
    p.add_argument("--backup", default=None, help="Backup id (default: state before the last change).")
    p.add_argument("--note", default=None)
    p.add_argument("--confirm", action="store_true", help="Actually restore.")
    p.set_defaults(func=cmd_rollback)

    p = sub.add_parser("history", help="Show deployed checkpoint, history and backups.")
    common(p)
    p.set_defaults(func=cmd_history)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
