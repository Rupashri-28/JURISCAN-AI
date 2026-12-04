"""Shared run setup for training, baseline and evaluation scripts.

Keeps dataset loading, record filtering, splitting and output-directory rules
identical across ``scripts/train_inlegalbert.py``,
``scripts/baseline_tfidf.py`` and ``scripts/evaluate_inlegalbert.py``.

Output directories
------------------
Every run writes to a fresh directory ``<output-root>/<task>/<run-name>/``.
Existing directories are never reused, and nothing is ever written inside a
deployed checkpoint folder (``models/inlegalbert_<task>/``), which the
application reads. Promoting a run to production is a separate, manual step.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from app.ml.data import load_jsonl
from app.ml.schema import is_trainable
from app.ml.splits import (
    DEFAULT_RATIOS,
    SPLITS,
    dataset_fingerprint,
    document_grouped_split,
    records_digest,
    resolve_split_indices,
    split_payload,
)

LABEL_FIELDS_FOR_SPLIT: tuple[str, ...] = ("clause_category", "risk_level")
_RUN_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")


class ExperimentError(RuntimeError):
    pass


def load_dataset(
    path: str | Path,
    *,
    include_unreviewed: bool = False,
    dataset_version: str | None = None,
) -> tuple[list[dict], dict, dict]:
    """Return ``(usable_records, fingerprint, selection)``.

    ``usable_records`` are those whose final labels may be trained on (see
    :func:`app.ml.schema.is_trainable`). ``selection`` records why the rest
    were excluded.
    """

    records = load_jsonl(path)
    fingerprint = dataset_fingerprint(path, records, dataset_version=dataset_version)
    usable = [r for r in records if is_trainable(r, include_unreviewed=include_unreviewed)]
    excluded = Counter(
        (r.get("adjudication") or {}).get("status", "NO_ADJUDICATION(v0.1)")
        for r in records
        if not is_trainable(r, include_unreviewed=include_unreviewed)
    )
    selection = {
        "include_unreviewed": include_unreviewed,
        "records_total": len(records),
        "records_used": len(usable),
        "excluded_by_status": dict(sorted(excluded.items())),
    }
    if not usable:
        raise ExperimentError(
            "No trainable records. v0.1 pilot data and UNREVIEWED v0.2 records "
            "need --include-unreviewed (smoke tests only)."
        )
    return usable, fingerprint, selection


def make_split(
    records: Sequence[dict],
    fingerprint: dict,
    *,
    seed: int = 42,
    ratios: Sequence[float] = DEFAULT_RATIOS,
    split_file: str | Path | None = None,
) -> tuple[dict[str, list[int]], dict]:
    """Build the split, or load and verify a saved one."""

    if split_file is None:
        splits, meta = document_grouped_split(
            records, LABEL_FIELDS_FOR_SPLIT, ratios=ratios, seed=seed
        )
        return splits, split_payload(records, splits, meta, fingerprint)

    payload = json.loads(Path(split_file).read_text(encoding="utf-8"))
    verify_split_dataset(payload, fingerprint, records)
    splits = {name: resolve_split_indices(records, payload, name) for name in SPLITS}
    return splits, payload


def verify_split_dataset(payload: dict, fingerprint: dict, records: Sequence[dict]) -> list[str]:
    """Raise if a saved split belongs to a different dataset.

    Returns warnings for legacy split files that carry no dataset hash.
    """

    saved = (payload.get("dataset") or {}).get("sha256")
    if saved is None:
        return [
            "Split file has no dataset SHA-256 (legacy v0.1 format); it is "
            "resolved by record position and cannot be verified."
        ]
    if saved != fingerprint["sha256"]:
        raise ExperimentError(
            f"Split was made for dataset sha256 {saved[:12]}..., but the "
            f"dataset given has {fingerprint['sha256'][:12]}.... Use the matching "
            "dataset or create a new split."
        )
    for name, digest in (payload.get("records_digest") or {}).items():
        ids = payload["record_ids"][name]
        if records_digest(records, ids) != digest:
            raise ExperimentError(f"Records of split {name!r} changed since the split was made.")
    return []


def default_run_name(prefix: str) -> str:
    return f"{prefix}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"


def new_run_dir(output_root: str | Path, task: str, run_name: str) -> Path:
    """Create ``<output_root>/<task>/<run_name>`` and refuse to reuse it."""

    if not _RUN_NAME.fullmatch(run_name):
        raise ExperimentError(f"Invalid run name {run_name!r}.")
    root = Path(output_root).resolve()
    if any(part.startswith("inlegalbert_") for part in root.parts):
        raise ExperimentError(
            f"{root} is inside a deployed checkpoint folder; choose another --output-root."
        )
    run_dir = root / task / run_name
    if run_dir.exists():
        raise ExperimentError(f"Run directory already exists: {run_dir}")
    run_dir.mkdir(parents=True)
    return run_dir


def describe_split(records: Sequence[dict], splits: dict[str, list[int]], label_field: str) -> dict:
    return {
        name: dict(sorted(Counter(str(records[i][label_field]) for i in splits[name]).items()))
        for name in SPLITS
    }


__all__ = [
    "ExperimentError",
    "LABEL_FIELDS_FOR_SPLIT",
    "default_run_name",
    "describe_split",
    "load_dataset",
    "make_split",
    "new_run_dir",
    "verify_split_dataset",
]
