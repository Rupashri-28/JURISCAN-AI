"""Quality-gated InLegalBERT inference for the document-analysis pipeline.

This module is the only bridge between the document pipeline and the
fine-tuned InLegalBERT checkpoints under ``models/inlegalbert_<task>/``.

Guarantees:

* **A base language model is never used as a classifier.** A checkpoint is
  accepted only if its ``config.json`` declares a ``*ForSequenceClassification``
  architecture whose ``id2label`` matches the task's canonical label set exactly.
  ``law-ai/InLegalBERT`` as published (``BertForPreTraining``) is rejected.
* **No invented labels, scores or accuracy.** Labels come from the checkpoint,
  confidences are the model's softmax outputs, and quality figures are read
  verbatim from the ``metrics.json`` written by ``scripts/train_inlegalbert.py``.
  If that file is missing the checkpoint is treated as unevaluated.
* **Quality gate.** A checkpoint is ``APPROVED`` only when its held-out test
  metrics meet configured minimums (sample count, macro-F1, every label with
  test support actually predicted). Otherwise it is ``REJECTED`` and, in the
  default ``on`` mode, it is not even loaded.
* **Fail-safe.** Missing ML extras, unreadable checkpoints or inference errors
  never fail a document: the result reports the problem and the rule-based
  baseline stands alone.

PyTorch and Transformers are imported lazily, only when a model is loaded.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Sequence

from app.ml.labels import MODEL_NAME, TASKS, task_labels

logger = logging.getLogger("juriscan.ml")

MlMode = Literal["off", "shadow", "on"]

STATUS_APPROVED = "APPROVED"
STATUS_REJECTED = "REJECTED"  # valid classifier, failed the quality gate
STATUS_INVALID = "INVALID"  # not a usable fine-tuned classifier
STATUS_MISSING = "MISSING"  # no checkpoint on disk

# Tasks the pipeline runs, in order. ``risk`` feeds findings; ``category`` is
# contextual metadata only.
PIPELINE_TASKS: tuple[str, ...] = ("risk", "category")


@dataclass(frozen=True, slots=True)
class GateThresholds:
    min_test_samples: int = 100
    min_macro_f1: float = 0.70
    require_all_labels_predicted: bool = True


@dataclass(slots=True)
class CheckpointStatus:
    task: str
    status: str
    model_dir: str
    reasons: list[str] = field(default_factory=list)
    base_model: str | None = None
    checkpoint_id: str | None = None
    labels: list[str] = field(default_factory=list)
    # Figures copied from metrics.json; never computed or estimated here.
    test_metrics: dict | None = None

    @property
    def is_classifier(self) -> bool:
        return self.status in (STATUS_APPROVED, STATUS_REJECTED)

    def as_dict(self) -> dict:
        return {
            "task": self.task,
            "status": self.status,
            "reasons": list(self.reasons),
            "base_model": self.base_model,
            "checkpoint_id": self.checkpoint_id,
            "test_metrics": self.test_metrics,
        }


@dataclass(slots=True)
class ClausePrediction:
    label: str
    confidence: float
    # Full probability distribution as returned by the model's softmax.
    scores: dict[str, float]


@dataclass(slots=True)
class TaskRun:
    checkpoint: CheckpointStatus
    ran: bool = False
    applied: bool = False  # True only when predictions may influence results
    error: str | None = None
    predictions: list[ClausePrediction | None] = field(default_factory=list)

    def as_dict(self) -> dict:
        payload = self.checkpoint.as_dict()
        payload.update({"ran": self.ran, "applied": self.applied, "error": self.error})
        return payload


@dataclass(slots=True)
class MlRunResult:
    mode: str
    min_confidence: float
    tasks: dict[str, TaskRun] = field(default_factory=dict)
    device: str | None = None

    def task(self, name: str) -> TaskRun | None:
        return self.tasks.get(name)

    def applied(self, name: str) -> bool:
        run = self.tasks.get(name)
        return bool(run and run.applied)

    def metadata(self) -> dict:
        return {
            "mode": self.mode,
            "engine": MODEL_NAME,
            "device": self.device,
            "min_confidence": self.min_confidence,
            "tasks": {name: run.as_dict() for name, run in self.tasks.items()},
        }


# --------------------------------------------------------------------------- #
# Checkpoint validation and quality gate                                      #
# --------------------------------------------------------------------------- #


def task_root(task: str, models_root: Path) -> Path:
    return Path(models_root) / f"inlegalbert_{task}"


def _read_json(path: Path) -> dict | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def checkpoint_fingerprint(directory: Path) -> str:
    """Cheap, stable fingerprint: config + label map + weight file sizes/mtimes."""

    digest = hashlib.sha256()
    for name in ("config.json", "label_map.json"):
        path = directory / name
        if path.exists():
            digest.update(path.read_bytes())
    for weights in sorted(directory.glob("*.safetensors")) + sorted(directory.glob("*.bin")):
        stat = weights.stat()
        digest.update(f"{weights.name}:{stat.st_size}:{int(stat.st_mtime)}".encode())
    return digest.hexdigest()[:16]


def _config_labels(config: dict) -> list[str] | None:
    raw = config.get("id2label")
    if not isinstance(raw, dict) or not raw:
        return None
    try:
        ordered = sorted(((int(key), value) for key, value in raw.items()), key=lambda item: item[0])
    except (TypeError, ValueError):
        return None
    return [str(value) for _, value in ordered]


def evaluate_checkpoint(
    task: str,
    models_root: Path,
    thresholds: GateThresholds = GateThresholds(),
) -> CheckpointStatus:
    """Classify a task's checkpoint as APPROVED / REJECTED / INVALID / MISSING."""

    return evaluate_checkpoint_root(task, task_root(task, models_root), thresholds)


def evaluate_checkpoint_root(
    task: str,
    root: Path,
    thresholds: GateThresholds = GateThresholds(),
) -> CheckpointStatus:
    """Apply the gate to any folder laid out as ``<root>/best`` + ``<root>/metrics.json``.

    Used for the deployed ``models/inlegalbert_<task>`` folder and, before
    promotion, for an experiment run folder (same layout).
    """

    if task not in TASKS:
        raise ValueError(f"Unknown task {task!r}. Expected one of {list(TASKS)}.")
    root = Path(root)
    best = root / "best"
    status = CheckpointStatus(task=task, status=STATUS_MISSING, model_dir=str(best))

    config_path = best / "config.json"
    if not config_path.exists():
        status.reasons.append(f"No checkpoint found at {best}.")
        return status

    config = _read_json(config_path)
    if config is None:
        status.status = STATUS_INVALID
        status.reasons.append("config.json is unreadable.")
        return status

    status.checkpoint_id = checkpoint_fingerprint(best)
    label_map = _read_json(best / "label_map.json") or _read_json(root / "label_map.json") or {}
    status.base_model = label_map.get("model_name") or config.get("_name_or_path")

    # 1. Must be a fine-tuned sequence-classification head, not a base encoder.
    architectures = config.get("architectures") or []
    if not any(str(arch).endswith("ForSequenceClassification") for arch in architectures):
        status.status = STATUS_INVALID
        status.reasons.append(
            "Checkpoint is not a sequence-classification model "
            f"(architectures={architectures}); a base pretrained language model "
            "cannot be used as a clause classifier."
        )
        return status

    # 2. Its labels must be exactly the task's canonical labels.
    expected = list(task_labels(task))
    labels = _config_labels(config)
    if labels is None or sorted(labels) != sorted(expected):
        status.status = STATUS_INVALID
        status.reasons.append(
            "Checkpoint labels do not match the canonical "
            f"{task!r} label set; refusing to map unknown labels."
        )
        return status
    status.labels = labels

    weights = list(best.glob("*.safetensors")) + list(best.glob("pytorch_model*.bin"))
    if not weights:
        status.status = STATUS_INVALID
        status.reasons.append("Checkpoint has no weight file.")
        return status

    # 3. Quality gate on recorded held-out test metrics.
    status.status = STATUS_REJECTED
    metrics = _read_json(root / "metrics.json")
    if metrics is None:
        status.reasons.append(
            "No metrics.json: the checkpoint has never been evaluated on a "
            "held-out test split."
        )
        return status

    status.test_metrics = {
        key: metrics.get(key)
        for key in ("accuracy", "macro_f1", "weighted_f1", "n_test", "n_samples", "n_train")
        if key in metrics
    }
    n_test = metrics.get("n_test", metrics.get("n_samples"))
    macro_f1 = metrics.get("macro_f1")

    if not isinstance(n_test, (int, float)) or n_test < thresholds.min_test_samples:
        status.reasons.append(
            f"Test split has {n_test} samples; at least "
            f"{thresholds.min_test_samples} are required."
        )
    if not isinstance(macro_f1, (int, float)) or macro_f1 < thresholds.min_macro_f1:
        status.reasons.append(
            f"Test macro-F1 is {macro_f1}; at least {thresholds.min_macro_f1} is required."
        )
    if thresholds.require_all_labels_predicted:
        present = set(metrics.get("labels_present") or [])
        predicted = set(metrics.get("labels_predicted") or [])
        never = sorted(present - predicted)
        if not present:
            status.reasons.append("metrics.json does not record which labels were tested.")
        elif never:
            shown = ", ".join(never[:5])
            more = f" and {len(never) - 5} more" if len(never) > 5 else ""
            status.reasons.append(
                f"Model never predicted {len(never)} tested label(s) on the test "
                f"split: {shown}{more}."
            )

    if not status.reasons:
        status.status = STATUS_APPROVED
    return status


# --------------------------------------------------------------------------- #
# Model cache                                                                 #
# --------------------------------------------------------------------------- #

_CACHE: dict[tuple[str, str, str, int], object] = {}
_CACHE_LOCK = threading.Lock()
_THREADS_CONFIGURED = False


def ml_dependencies_available() -> bool:
    try:
        import torch  # noqa: F401
        import transformers  # noqa: F401
    except Exception:  # pragma: no cover - depends on environment
        return False
    return True


def _configure_threads(num_threads: int) -> None:
    global _THREADS_CONFIGURED
    if _THREADS_CONFIGURED or num_threads <= 0:
        return
    import torch

    torch.set_num_threads(num_threads)
    _THREADS_CONFIGURED = True


def get_predictor(
    status: CheckpointStatus,
    *,
    device: str = "cpu",
    max_length: int = 256,
    num_threads: int = 0,
):
    """Load (once per process) and return the predictor for ``status``.

    The cache key includes the checkpoint fingerprint, so replacing a
    checkpoint on disk loads the new weights on the next document.
    """

    from app.ml.predictor import TaskPredictor

    key = (status.task, status.model_dir, status.checkpoint_id or "", max_length)
    cached = _CACHE.get(key)
    if cached is not None:
        return cached
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
        if cached is not None:
            return cached
        _configure_threads(num_threads)
        predictor = TaskPredictor.load(
            status.task, status.model_dir, device=device, max_length=max_length
        )
        # Drop stale entries for the same task (an older checkpoint).
        for stale in [k for k in _CACHE if k[0] == status.task]:
            _CACHE.pop(stale, None)
        _CACHE[key] = predictor
        logger.info(
            "Loaded InLegalBERT %s classifier %s on %s",
            status.task,
            status.checkpoint_id,
            predictor.device,
        )
        return predictor


def clear_predictor_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


def cached_tasks() -> list[str]:
    return sorted({key[0] for key in _CACHE})


# --------------------------------------------------------------------------- #
# Pipeline entry point                                                        #
# --------------------------------------------------------------------------- #


def run_clause_inference(
    texts: Sequence[str],
    *,
    mode: str,
    models_root: Path,
    thresholds: GateThresholds = GateThresholds(),
    min_confidence: float = 0.6,
    device: str = "cpu",
    batch_size: int = 16,
    max_length: int = 256,
    num_threads: int = 0,
    tasks: Sequence[str] = PIPELINE_TASKS,
) -> MlRunResult:
    """Run every pipeline task over ``texts``.

    ``mode``:
      * ``off``    – nothing is evaluated or loaded.
      * ``on``     – only APPROVED checkpoints are loaded; their predictions are
                     applied to the analysis.
      * ``shadow`` – every valid classifier checkpoint (APPROVED or REJECTED)
                     runs, predictions are recorded for evaluation, and nothing
                     is applied to findings.
    """

    result = MlRunResult(mode=mode, min_confidence=min_confidence)
    if mode == "off":
        return result

    deps_checked = False
    deps_ok = False
    for task in tasks:
        status = evaluate_checkpoint(task, models_root, thresholds)
        run = TaskRun(checkpoint=status)
        result.tasks[task] = run

        should_run = (
            status.status == STATUS_APPROVED
            if mode == "on"
            else status.is_classifier
        )
        if not should_run or not texts:
            continue

        if not deps_checked:
            deps_ok = ml_dependencies_available()
            deps_checked = True
        if not deps_ok:
            run.error = "ML extras (torch, transformers) are not installed."
            continue

        try:
            predictor = get_predictor(
                status, device=device, max_length=max_length, num_threads=num_threads
            )
            result.device = str(predictor.device)
            raw = predictor.predict(list(texts), batch_size=batch_size)
        except Exception as exc:  # never fail the document over ML
            logger.exception("InLegalBERT %s inference failed", task)
            run.error = f"Inference failed: {type(exc).__name__}."
            continue

        run.ran = True
        run.predictions = [
            ClausePrediction(label=p.label, confidence=p.confidence, scores=dict(p.scores))
            for p in raw
        ]
        run.applied = mode == "on" and status.status == STATUS_APPROVED

    return result


__all__ = [
    "PIPELINE_TASKS",
    "STATUS_APPROVED",
    "STATUS_INVALID",
    "STATUS_MISSING",
    "STATUS_REJECTED",
    "CheckpointStatus",
    "ClausePrediction",
    "GateThresholds",
    "MlRunResult",
    "TaskRun",
    "cached_tasks",
    "checkpoint_fingerprint",
    "clear_predictor_cache",
    "evaluate_checkpoint",
    "evaluate_checkpoint_root",
    "get_predictor",
    "ml_dependencies_available",
    "run_clause_inference",
]
