"""Safe, manual promotion and rollback of InLegalBERT checkpoints.

A *run* is a finished experiment from ``scripts/train_inlegalbert.py``
(``models/experiments/<task>/<run>/`` with ``best/``, ``metrics.json``,
``split.json``). The *deployed* checkpoint is ``models/inlegalbert_<task>/``,
which the application reads.

Promotion never happens implicitly: :func:`inspect_run` only checks, and
:func:`promote` refuses a plan that failed any check. Before anything in the
deployed folder changes:

1. the current deployed folder is copied to
   ``models/checkpoint_backups/<task>/<backup-id>/`` and every file is verified
   by SHA-256 against the original;
2. the candidate is copied to a staging folder next to the target and verified;
3. the staging folder is swapped in with directory renames, and the old folder
   is restored if the swap fails.

Every promotion and rollback is appended to
``models/checkpoint_backups/<task>/history.jsonl``. A rollback restores a
verified backup (by default the state before the most recent change) and backs
up the current state first, so a rollback can itself be undone. Backups are
never deleted by this module.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from app.ml.inference import (
    STATUS_APPROVED,
    GateThresholds,
    checkpoint_fingerprint,
    evaluate_checkpoint_root,
)
from app.ml.labels import task_labels

BACKUP_DIRNAME = "checkpoint_backups"
HISTORY_FILE = "history.jsonl"
LOCK_FILE = ".lock"
PROMOTION_RECORD = "promotion.json"
RUN_FILES_TO_DEPLOY = ("metrics.json", "split.json", "summary.json", "training_args.json")


class PromotionError(RuntimeError):
    pass


# --------------------------------------------------------------------------- #
# Small helpers                                                               #
# --------------------------------------------------------------------------- #


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def _read_json(path: Path) -> dict | None:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def tree_hashes(root: Path) -> dict[str, str]:
    """SHA-256 of every file under ``root``, keyed by POSIX relative path."""

    root = Path(root)
    return {
        path.relative_to(root).as_posix(): _sha256(path)
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _copy_verified(source: Path, dest: Path) -> dict[str, str]:
    """Copy a directory tree and prove the copy is byte-identical."""

    expected = tree_hashes(source)
    shutil.copytree(source, dest, copy_function=shutil.copy2)
    actual = tree_hashes(dest)
    if actual != expected:
        raise PromotionError(f"Copy of {source} to {dest} failed verification.")
    return expected


def task_dir(models_root: Path, task: str) -> Path:
    return Path(models_root) / f"inlegalbert_{task}"


def backups_dir(models_root: Path, task: str) -> Path:
    return Path(models_root) / BACKUP_DIRNAME / task


class _Lock:
    """Exclusive per-task lock so two promotions cannot interleave."""

    def __init__(self, models_root: Path, task: str) -> None:
        self.path = backups_dir(models_root, task) / LOCK_FILE

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError as exc:
            raise PromotionError(
                f"Another promotion or rollback holds {self.path}. If none is "
                "running, delete that file and retry."
            ) from exc
        with os.fdopen(fd, "w") as handle:
            handle.write(json.dumps({"pid": os.getpid(), "since": _now()}))
        return self

    def __exit__(self, *exc):
        try:
            self.path.unlink()
        except FileNotFoundError:  # pragma: no cover
            pass
        return False


# --------------------------------------------------------------------------- #
# Checks                                                                      #
# --------------------------------------------------------------------------- #


@dataclass(slots=True)
class Check:
    name: str
    ok: bool
    detail: str


@dataclass(slots=True)
class PromotionPlan:
    task: str
    run_dir: Path
    models_root: Path
    thresholds: GateThresholds
    checks: list[Check] = field(default_factory=list)
    candidate_id: str | None = None
    current_id: str | None = None
    metrics: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(check.ok for check in self.checks)

    @property
    def target_dir(self) -> Path:
        return task_dir(self.models_root, self.task)

    def add(self, name: str, ok: bool, detail: str) -> bool:
        self.checks.append(Check(name, bool(ok), detail))
        return bool(ok)

    def failures(self) -> list[Check]:
        return [check for check in self.checks if not check.ok]


def _config_labels(config: dict) -> list[str] | None:
    raw = config.get("id2label")
    if not isinstance(raw, dict):
        return None
    try:
        return [str(v) for _, v in sorted(((int(k), v) for k, v in raw.items()))]
    except (TypeError, ValueError):
        return None


def inspect_run(
    task: str,
    run_dir: str | Path,
    *,
    models_root: str | Path,
    data_path: str | Path,
    thresholds: GateThresholds,
    baseline_run: str | Path | None = None,
    load_check: bool = True,
) -> PromotionPlan:
    """Run every promotion check and return the plan; never changes files."""

    from app.ml.data import load_jsonl
    from app.ml.experiment import ExperimentError, verify_split_dataset
    from app.ml.splits import dataset_fingerprint

    run = Path(run_dir).resolve()
    root = Path(models_root).resolve()
    plan = PromotionPlan(task=task, run_dir=run, models_root=root, thresholds=thresholds)
    expected_labels = list(task_labels(task))

    # 1. Layout.
    best = run / "best"
    weights = list(best.glob("*.safetensors")) + list(best.glob("pytorch_model*.bin"))
    tokenizer = (best / "tokenizer.json").exists() or (best / "vocab.txt").exists()
    missing = [
        name
        for name, present in (
            ("best/config.json", (best / "config.json").exists()),
            ("best/<weights>", bool(weights)),
            ("best/<tokenizer>", tokenizer),
            ("best/label_map.json", (best / "label_map.json").exists()),
            ("metrics.json", (run / "metrics.json").exists()),
            ("split.json", (run / "split.json").exists()),
        )
        if not present
    ]
    if not plan.add("run_layout", not missing, f"missing: {missing}" if missing else "complete run folder"):
        return plan
    target = plan.target_dir.resolve()
    inside = any(p.name.startswith("inlegalbert_") or p.name == BACKUP_DIRNAME for p in [run, *run.parents])
    if not plan.add(
        "run_location",
        not inside and run != target,
        "run is a deployed checkpoint or a backup" if inside else "run is an experiment folder",
    ):
        return plan

    metrics = _read_json(run / "metrics.json") or {}
    split = _read_json(run / "split.json") or {}
    config = _read_json(best / "config.json") or {}
    label_map = _read_json(best / "label_map.json") or {}
    plan.metrics = metrics

    # 2. Metrics describe this task's held-out test split, from a finished run.
    plan.add(
        "metrics_scope",
        metrics.get("task") == task and metrics.get("split_name") == "test",
        f"task={metrics.get('task')!r}, split={metrics.get('split_name')!r}",
    )
    plan.add(
        "metrics_complete",
        all(k in metrics for k in ("macro_f1", "n_test", "labels_present", "labels_predicted", "selected_seed")),
        "macro_f1, n_test, label coverage and selected_seed recorded"
        if "selected_seed" in metrics
        else "metrics.json is not from a finished train_inlegalbert.py run",
    )
    selection = metrics.get("data_selection") or {}
    reviewed = metrics.get("include_unreviewed") is False and selection.get("include_unreviewed") is False
    plan.add(
        "reviewed_labels_only",
        reviewed,
        "trained on reviewed labels only" if reviewed else "run used --include-unreviewed or lacks provenance",
    )

    # 3. Labels: head, label map and metrics all equal the canonical set.
    head = _config_labels(config)
    map_labels = [l for l, _ in sorted((label_map.get("label2id") or {}).items(), key=lambda i: i[1])]
    arch_ok = any(str(a).endswith("ForSequenceClassification") for a in config.get("architectures") or [])
    labels_ok = (
        arch_ok
        and head is not None
        and sorted(head) == sorted(expected_labels)
        and map_labels == head
        and sorted(metrics.get("labels") or []) == sorted(expected_labels)
    )
    plan.add(
        "labels",
        labels_ok,
        f"classifier head, label_map and metrics use the {len(expected_labels)} canonical {task} labels"
        if labels_ok
        else f"label mismatch (architectures={config.get('architectures')}, head={head}, label_map={map_labels})",
    )

    # 4. Checkpoint identity: the weights are the ones that were evaluated.
    plan.candidate_id = checkpoint_fingerprint(best)
    recorded_id = metrics.get("checkpoint_id")
    plan.add(
        "checkpoint_identity",
        recorded_id is not None and recorded_id == plan.candidate_id,
        f"fingerprint {plan.candidate_id}"
        + ("" if recorded_id == plan.candidate_id else f" != recorded {recorded_id}"),
    )

    # 5. Dataset hash: recorded consistently and matching the file given.
    recorded_sha = (metrics.get("dataset") or {}).get("sha256")
    split_sha = (split.get("dataset") or {}).get("sha256")
    plan.add(
        "dataset_hash_recorded",
        bool(recorded_sha) and recorded_sha == split_sha,
        f"sha256 {str(recorded_sha)[:16]}..." if recorded_sha == split_sha else "metrics and split.json disagree",
    )
    try:
        records = load_jsonl(data_path)
        fingerprint = dataset_fingerprint(data_path, records)
        same_file = fingerprint["sha256"] == recorded_sha
        if same_file:
            verify_split_dataset(split, fingerprint, records)
        plan.add(
            "dataset_file_matches",
            same_file,
            f"{Path(data_path).name} matches the training dataset and split"
            if same_file
            else f"{Path(data_path).name} has sha256 {fingerprint['sha256'][:16]}..., not the training dataset",
        )
    except (OSError, ValueError, ExperimentError) as exc:
        plan.add("dataset_file_matches", False, f"cannot verify dataset: {exc}")

    # 6. The application's own quality gate, applied to the run folder.
    status = evaluate_checkpoint_root(task, run, thresholds)
    plan.add(
        "quality_gate",
        status.status == STATUS_APPROVED,
        "APPROVED" if status.status == STATUS_APPROVED else f"{status.status}: {' '.join(status.reasons)}",
    )

    # 7. Optional: must beat the TF-IDF baseline on the same split.
    if baseline_run is not None:
        plan.add(*_baseline_check(Path(baseline_run), metrics, split))

    # 8. Not already deployed.
    current = target / "best"
    plan.current_id = checkpoint_fingerprint(current) if (current / "config.json").exists() else None
    plan.add(
        "not_already_deployed",
        plan.current_id != plan.candidate_id,
        f"current deployed checkpoint: {plan.current_id or 'none'}",
    )

    # 9. The checkpoint actually loads and predicts.
    if load_check:
        plan.add(*_load_check(task, best, expected_labels))
    return plan


def _baseline_check(baseline: Path, metrics: dict, split: dict) -> tuple[str, bool, str]:
    summary = _read_json(baseline / "summary.json")
    base_split = _read_json(baseline / "split.json")
    if summary is None or base_split is None:
        return ("beats_baseline", False, f"{baseline} is not a baseline run folder")
    if base_split.get("record_ids") != split.get("record_ids"):
        return ("beats_baseline", False, "baseline used a different split; results are not comparable")
    base = ((summary.get("test_aggregate") or {}).get("macro_f1") or {}).get("mean")
    mine = metrics.get("macro_f1")
    if base is None or mine is None:
        return ("beats_baseline", False, "macro-F1 missing from baseline or candidate")
    return (
        "beats_baseline",
        mine > base,
        f"candidate test macro-F1 {mine} vs baseline mean {base}",
    )


def _load_check(task: str, best: Path, expected: list[str]) -> tuple[str, bool, str]:
    try:
        from app.ml.predictor import TaskPredictor

        predictor = TaskPredictor.load(task, best, device="cpu")
        predictions = predictor.predict(["This Agreement may be terminated by either party."])
        total = sum(predictions[0].scores.values())
        ok = sorted(predictor.labels) == sorted(expected) and abs(total - 1.0) < 1e-3
        return ("load_check", ok, "loads on CPU and returns a probability distribution" if ok else "bad output")
    except Exception as exc:  # noqa: BLE001 - any failure blocks promotion
        return ("load_check", False, f"checkpoint failed to load: {type(exc).__name__}: {exc}")


# --------------------------------------------------------------------------- #
# Backups, swap, history                                                      #
# --------------------------------------------------------------------------- #


def backup_current(models_root: Path, task: str, *, reason: str) -> str:
    """Copy the deployed folder to a new, verified backup; return its id."""

    target = task_dir(models_root, task)
    current_id = (
        checkpoint_fingerprint(target / "best") if (target / "best" / "config.json").exists() else None
    )
    backup_id = f"{_stamp()}-{current_id or 'empty'}"
    dest = backups_dir(models_root, task) / backup_id
    dest.mkdir(parents=True)
    manifest = {
        "backup_id": backup_id,
        "task": task,
        "reason": reason,
        "created_at": _now(),
        "source": str(target),
        "checkpoint_id": current_id,
        "empty": not target.exists(),
        "files": {},
    }
    if target.exists():
        manifest["files"] = _copy_verified(target, dest / "checkpoint")
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return backup_id


def verify_backup(models_root: Path, task: str, backup_id: str) -> dict:
    dest = backups_dir(models_root, task) / backup_id
    manifest = _read_json(dest / "manifest.json")
    if manifest is None:
        raise PromotionError(f"Backup {backup_id!r} not found or has no manifest.")
    if manifest.get("empty"):
        return manifest
    if tree_hashes(dest / "checkpoint") != manifest.get("files"):
        raise PromotionError(f"Backup {backup_id!r} failed integrity verification; not restoring.")
    return manifest


def _swap_in(models_root: Path, task: str, staging: Path | None) -> None:
    """Replace the deployed folder with ``staging`` (or remove it if None).

    The previous folder is moved aside first and put back if the swap fails.
    The caller has already made a verified backup.
    """

    target = task_dir(models_root, task)
    aside = Path(models_root) / f".replaced-{task}-{_stamp()}"
    moved = False
    try:
        if target.exists():
            os.replace(target, aside)
            moved = True
        if staging is not None:
            os.replace(staging, target)
    except OSError as exc:
        if moved and not target.exists():
            os.replace(aside, target)
        raise PromotionError(
            f"Could not swap {target} ({exc}). The previous checkpoint is still in place. "
            "On Windows, stop the backend (it keeps the model files open) and retry."
        ) from exc
    if moved:
        shutil.rmtree(aside, ignore_errors=True)


def _append_history(models_root: Path, task: str, entry: dict) -> None:
    path = backups_dir(models_root, task) / HISTORY_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


def read_history(models_root: Path, task: str) -> list[dict]:
    path = backups_dir(models_root, task) / HISTORY_FILE
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def list_backups(models_root: Path, task: str) -> list[dict]:
    root = backups_dir(models_root, task)
    if not root.exists():
        return []
    manifests = [_read_json(d / "manifest.json") for d in sorted(root.iterdir()) if d.is_dir()]
    return [m for m in manifests if m]


# --------------------------------------------------------------------------- #
# Operations                                                                  #
# --------------------------------------------------------------------------- #


def promote(plan: PromotionPlan, *, note: str | None = None) -> dict:
    """Deploy a fully checked plan. Raises if any check failed."""

    if not plan.ok:
        names = ", ".join(c.name for c in plan.failures()) or "no checks run"
        raise PromotionError(f"Refusing to promote: failed checks: {names}.")
    root, task, run = plan.models_root, plan.task, plan.run_dir
    with _Lock(root, task):
        # The deployed folder must not have changed since the plan was made.
        target = plan.target_dir
        now_id = checkpoint_fingerprint(target / "best") if (target / "best" / "config.json").exists() else None
        if now_id != plan.current_id:
            raise PromotionError("The deployed checkpoint changed since the checks ran; re-run the checks.")
        if checkpoint_fingerprint(run / "best") != plan.candidate_id:
            raise PromotionError("The candidate checkpoint changed since the checks ran.")

        backup_id = backup_current(root, task, reason="pre-promotion")
        staging = root / f".staging-{task}-{_stamp()}"
        try:
            staging.mkdir()
            _copy_verified(run / "best", staging / "best")
            for name in RUN_FILES_TO_DEPLOY:
                if (run / name).exists():
                    shutil.copy2(run / name, staging / name)
            record = {
                "action": "promote",
                "task": task,
                "at": _now(),
                "run_dir": str(run),
                "checkpoint_id": plan.candidate_id,
                "previous_checkpoint_id": plan.current_id,
                "backup_id": backup_id,
                "dataset": plan.metrics.get("dataset"),
                "test_macro_f1": plan.metrics.get("macro_f1"),
                "n_test": plan.metrics.get("n_test"),
                "thresholds": {
                    "min_test_samples": plan.thresholds.min_test_samples,
                    "min_macro_f1": plan.thresholds.min_macro_f1,
                    "require_all_labels_predicted": plan.thresholds.require_all_labels_predicted,
                },
                "checks": [{"name": c.name, "ok": c.ok, "detail": c.detail} for c in plan.checks],
                "note": note,
            }
            (staging / PROMOTION_RECORD).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
            _swap_in(root, task, staging)
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
        if checkpoint_fingerprint(target / "best") != plan.candidate_id:  # pragma: no cover - defensive
            raise PromotionError("Post-promotion verification failed; roll back with the backup id " + backup_id)
        _append_history(root, task, {k: v for k, v in record.items() if k != "checks"})
        return record


def rollback(models_root: str | Path, task: str, *, backup_id: str | None = None, note: str | None = None) -> dict:
    """Restore a verified backup; the current state is backed up first.

    Without ``backup_id`` the state before the most recent promotion or
    rollback is restored (so running it twice re-applies the undone change).
    The quality gate is not re-applied: a rollback returns to a state that was
    previously deployed.
    """

    root = Path(models_root).resolve()
    if backup_id is None:
        history = read_history(root, task)
        if not history:
            raise PromotionError(f"No promotion history for {task!r}; pass --backup explicitly.")
        backup_id = history[-1]["backup_id"]
    with _Lock(root, task):
        manifest = verify_backup(root, task, backup_id)
        target = task_dir(root, task)
        current_id = checkpoint_fingerprint(target / "best") if (target / "best" / "config.json").exists() else None
        safety_id = backup_current(root, task, reason=f"pre-rollback to {backup_id}")
        staging = None
        try:
            if not manifest.get("empty"):
                staging = root / f".staging-{task}-{_stamp()}"
                _copy_verified(backups_dir(root, task) / backup_id / "checkpoint", staging)
            _swap_in(root, task, staging)
        finally:
            if staging is not None and staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
        entry = {
            "action": "rollback",
            "task": task,
            "at": _now(),
            "restored_backup_id": backup_id,
            "checkpoint_id": manifest.get("checkpoint_id"),
            "previous_checkpoint_id": current_id,
            "backup_id": safety_id,
            "note": note,
        }
        _append_history(root, task, entry)
        return entry


__all__ = [
    "BACKUP_DIRNAME",
    "Check",
    "PromotionError",
    "PromotionPlan",
    "backup_current",
    "inspect_run",
    "list_backups",
    "promote",
    "read_history",
    "rollback",
    "tree_hashes",
    "verify_backup",
]
