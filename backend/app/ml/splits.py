"""Leakage-safe, label-aware dataset splits and dataset fingerprints.

Standard library only (no NumPy/PyTorch), so the validator, the baseline, the
training script and the tests share exactly the same logic.

Leakage units
-------------
Records are merged into one *leakage component* when they share any of:

* ``source_document_id`` (v0.2) – clauses of one contract,
* ``split_group_id`` – contrast pairs / paraphrase families (v0.1 and v0.2),
* the same normalised clause text – exact duplicates, wherever they come from.

A component is assigned to exactly one split, so no contract, contrast family
or duplicate text can appear in two splits.

Label awareness
---------------
Components are placed rarest-label first (a variant of iterative
stratification for grouped data). Each component goes to the split that most
needs its rarest label; while a label has enough components
(``min_components_for_coverage``), validation and test are each guaranteed at
least one. Labels with fewer components are reported as coverage gaps instead
of being silently missing.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Sequence

SPLITS: tuple[str, ...] = ("train", "val", "test")
DEFAULT_RATIOS: tuple[float, float, float] = (0.70, 0.15, 0.15)
DEFAULT_GROUP_KEYS: tuple[str, ...] = ("source_document_id", "split_group_id")
SPLIT_ALGORITHM = "component-iterative-stratification-v1"

_WS = re.compile(r"\s+")


# --------------------------------------------------------------------------- #
# Fingerprints                                                                #
# --------------------------------------------------------------------------- #


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def dataset_fingerprint(
    path: str | Path,
    records: Sequence[dict],
    *,
    dataset_version: str | None = None,
) -> dict:
    """Identity of the exact dataset file used for a run.

    ``sha256`` is over the raw file bytes. ``dataset_version`` is taken, in
    order, from the argument, a sibling ``<stem>.manifest.json`` with a
    ``dataset_version`` key, or the file stem.
    """

    path = Path(path)
    version = dataset_version
    if version is None:
        manifest = path.with_name(f"{path.stem}.manifest.json")
        if manifest.exists():
            try:
                version = json.loads(manifest.read_text(encoding="utf-8")).get("dataset_version")
            except (OSError, ValueError):
                version = None
    schema_versions = sorted({str(r.get("schema_version", "0.1")) for r in records})
    return {
        "dataset_version": version or path.stem,
        "file_name": path.name,
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "record_count": len(records),
        "schema_versions": schema_versions,
    }


def records_digest(records: Sequence[dict], ids: Sequence[str]) -> str:
    """SHA-256 over the (id, text, labels) of the given records, in id order."""

    by_id = {str(r["id"]): r for r in records}
    digest = hashlib.sha256()
    for rid in sorted(ids):
        r = by_id[rid]
        digest.update(
            json.dumps(
                [rid, r.get("clause_text"), r.get("clause_category"), r.get("risk_level")],
                ensure_ascii=False,
            ).encode("utf-8")
        )
    return digest.hexdigest()


# --------------------------------------------------------------------------- #
# Leakage components                                                          #
# --------------------------------------------------------------------------- #


def normalize_text(text) -> str:
    return _WS.sub(" ", str(text or "")).strip().lower()


class _UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def leakage_components(
    records: Sequence[dict],
    *,
    group_keys: Sequence[str] = DEFAULT_GROUP_KEYS,
    merge_duplicate_text: bool = True,
    text_field: str = "clause_text",
) -> list[list[int]]:
    """Return record-index components that must stay in one split."""

    uf = _UnionFind(len(records))
    first_seen: dict[tuple[str, str], int] = {}
    for index, record in enumerate(records):
        keys = [(key, record.get(key)) for key in group_keys]
        if merge_duplicate_text:
            keys.append(("__text__", normalize_text(record.get(text_field))))
        for key, value in keys:
            if value in (None, ""):
                continue
            token = (key, str(value))
            if token in first_seen:
                uf.union(first_seen[token], index)
            else:
                first_seen[token] = index
    components: dict[int, list[int]] = defaultdict(list)
    for index in range(len(records)):
        components[uf.find(index)].append(index)
    return sorted((sorted(c) for c in components.values()), key=lambda c: c[0])


def check_split_leakage(
    records: Sequence[dict],
    splits: dict[str, Sequence[int]],
    *,
    group_keys: Sequence[str] = DEFAULT_GROUP_KEYS,
    text_field: str = "clause_text",
) -> dict[str, list[str]]:
    """List every group key / normalised text shared by two splits."""

    owners: dict[tuple[str, str], set[str]] = defaultdict(set)
    for name, indices in splits.items():
        for index in indices:
            record = records[index]
            for key in group_keys:
                value = record.get(key)
                if value not in (None, ""):
                    owners[(key, str(value))].add(name)
            owners[("clause_text", normalize_text(record.get(text_field)))].add(name)
    report: dict[str, list[str]] = defaultdict(list)
    for (key, value), names in owners.items():
        if len(names) > 1:
            shown = value if key != "clause_text" else value[:60]
            report[key].append(f"{shown} -> {sorted(names)}")
    seen: dict[int, str] = {}
    for name, indices in splits.items():
        for index in indices:
            if index in seen:
                report["record"].append(f"{records[index].get('id')} -> {[seen[index], name]}")
            seen[index] = name
    return {key: sorted(values) for key, values in report.items()}


# --------------------------------------------------------------------------- #
# Split                                                                       #
# --------------------------------------------------------------------------- #


def _targets(total: float, ratios: Sequence[float]) -> dict[str, float]:
    return {name: ratio * total for name, ratio in zip(SPLITS, ratios)}


def document_grouped_split(
    records: Sequence[dict],
    label_fields: Sequence[str] = ("clause_category", "risk_level"),
    *,
    ratios: Sequence[float] = DEFAULT_RATIOS,
    seed: int = 42,
    group_keys: Sequence[str] = DEFAULT_GROUP_KEYS,
    min_components_for_coverage: int = 5,
) -> tuple[dict[str, list[int]], dict]:
    """Split ``records`` into train/val/test without leakage.

    Returns ``(splits, metadata)``; ``splits`` maps split name to sorted record
    indices. Raises ``ValueError`` if the result would leak (it cannot by
    construction; the check guards future changes).
    """

    if len(ratios) != 3 or abs(sum(ratios) - 1.0) > 1e-6 or min(ratios) <= 0:
        raise ValueError("ratios must be three positive numbers summing to 1.")
    if not records:
        raise ValueError("Cannot split an empty dataset.")

    components = leakage_components(records, group_keys=group_keys)
    pair_of = lambda i: [(f, str(records[i][f])) for f in label_fields]  # noqa: E731

    totals: Counter = Counter()
    component_count: Counter = Counter()
    comp_pairs: list[Counter] = []
    for component in components:
        pairs: Counter = Counter()
        for index in component:
            pairs.update(pair_of(index))
        comp_pairs.append(pairs)
        totals.update(pairs)
        component_count.update(set(pairs))

    rng = random.Random(seed)
    tiebreak = [rng.random() for _ in components]

    def rarest(ci: int) -> tuple[str, str]:
        return min(comp_pairs[ci], key=lambda p: (component_count[p], totals[p], p))

    order = sorted(
        range(len(components)),
        key=lambda ci: (component_count[rarest(ci)], -len(components[ci]), tiebreak[ci]),
    )

    size_target = _targets(len(records), ratios)
    label_target = {p: _targets(totals[p], ratios) for p in totals}
    size_now = {name: 0 for name in SPLITS}
    label_now = {name: Counter() for name in SPLITS}
    assignment: dict[int, str] = {}

    for ci in order:
        r = rarest(ci)

        def score(name: str) -> tuple:
            coverage_need = int(
                name != "train"
                and label_now[name][r] == 0
                and component_count[r] >= min_components_for_coverage
            )
            # Every label of the component counts; rarer labels weigh more.
            label_need = sum(
                (label_target[p][name] - label_now[name][p]) / max(totals[p], 1)
                / component_count[p]
                for p in comp_pairs[ci]
            ) / sum(1 / component_count[p] for p in comp_pairs[ci])
            size_need = (size_target[name] - size_now[name]) / len(records)
            overfull = int(size_now[name] + len(components[ci]) > size_target[name] * 1.25 + 1)
            return (coverage_need, -overfull, round(label_need + size_need, 9), -SPLITS.index(name))

        chosen = max(SPLITS, key=score)
        assignment[ci] = chosen
        size_now[chosen] += len(components[ci])
        label_now[chosen].update(comp_pairs[ci])

    splits: dict[str, list[int]] = {name: [] for name in SPLITS}
    for ci, component in enumerate(components):
        splits[assignment[ci]].extend(component)
    for name in SPLITS:
        splits[name].sort()

    leaks = check_split_leakage(records, splits, group_keys=group_keys)
    if leaks:
        raise ValueError(f"Split leaks across splits: {leaks}")

    coverage = {
        field: {
            name: dict(sorted(Counter(str(records[i][field]) for i in splits[name]).items()))
            for name in SPLITS
        }
        for field in label_fields
    }
    gaps = {
        field: {
            name: sorted(
                {str(r[field]) for r in records} - set(coverage[field][name])
            )
            for name in SPLITS
        }
        for field in label_fields
    }
    metadata = {
        "algorithm": SPLIT_ALGORITHM,
        "seed": seed,
        "ratios": list(ratios),
        "group_keys": list(group_keys),
        "merge_duplicate_text": True,
        "label_fields": list(label_fields),
        "min_components_for_coverage": min_components_for_coverage,
        "total_records": len(records),
        "total_components": len(components),
        "components_per_split": {
            name: sum(1 for ci in assignment if assignment[ci] == name) for name in SPLITS
        },
        "records_per_split": {name: len(splits[name]) for name in SPLITS},
        "label_coverage": coverage,
        "labels_missing_per_split": gaps,
        "leakage_check": "passed",
    }
    return splits, metadata


def split_payload(
    records: Sequence[dict],
    splits: dict[str, list[int]],
    metadata: dict,
    fingerprint: dict,
) -> dict:
    """Serializable split description keyed by record id (not position)."""

    ids = {name: [str(records[i]["id"]) for i in splits[name]] for name in SPLITS}
    return {
        "format": "jurisscan-split-v2",
        "dataset": fingerprint,
        "split": metadata,
        "record_ids": ids,
        "records_digest": {name: records_digest(records, ids[name]) for name in SPLITS},
    }


def resolve_split_indices(
    records: Sequence[dict],
    payload: dict,
    split: str,
) -> list[int]:
    """Map a split file back to record indices of ``records``.

    v2 split files store record ids; legacy (v0.1 pilot) files store positions.
    """

    if "record_ids" in payload:
        position = {str(r["id"]): i for i, r in enumerate(records)}
        wanted = payload["record_ids"].get(split)
        if wanted is None:
            raise KeyError(split)
        missing = [rid for rid in wanted if rid not in position]
        if missing:
            raise ValueError(f"{len(missing)} split record id(s) are not in the dataset, e.g. {missing[:3]}")
        return [position[rid] for rid in wanted]
    if "record_indices" in payload:
        return list(payload["record_indices"][split])
    return list(payload["split"]["record_indices"][split])


# --------------------------------------------------------------------------- #
# Training order                                                              #
# --------------------------------------------------------------------------- #


def epoch_order(n: int, seed: int, epoch: int) -> list[int]:
    """Deterministic permutation of ``range(n)`` that differs per epoch.

    Seeded from ``(seed, epoch)`` so a run is reproducible while every epoch
    sees the training data in a new order.
    """

    order = list(range(n))
    random.Random(f"{seed}:{epoch}").shuffle(order)
    return order


__all__ = [
    "DEFAULT_GROUP_KEYS",
    "DEFAULT_RATIOS",
    "SPLITS",
    "SPLIT_ALGORITHM",
    "check_split_leakage",
    "dataset_fingerprint",
    "document_grouped_split",
    "epoch_order",
    "leakage_components",
    "normalize_text",
    "records_digest",
    "resolve_split_indices",
    "sha256_file",
    "split_payload",
]
