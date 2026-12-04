#!/usr/bin/env python3
"""Validate a JurisScan-AI clause dataset (v0.1 pilot or v0.2 annotation schema).

The schema version is detected from the records (``schema_version`` present ->
v0.2). The script never modifies the dataset, uses only the Python standard
library, and exits non-zero when the data is invalid.

v0.2 checks (docs/DATASET_SCHEMA_v0.2.md):
* every record against the schema (fields, enums, pseudonymous ids),
* label consistency (risk_type vs risk_level, legal reference status,
  final labels vs annotations and adjudication status),
* dataset level: unique ids, identical text with conflicting labels,
  per-document consistency of contract type / source / jurisdiction,
* annotation statistics (status counts, inter-annotator agreement and
  Cohen's kappa on doubly annotated records),
* label coverage of the trainable records and, with ``--check-readiness``,
  the minimum counts recommended for reliable training.

Examples
--------
    python scripts/validate_dataset.py --data data/jurisscan_pilot_v0.1.jsonl
    python scripts/validate_dataset.py --data data/jurisscan_pilot_v0.2_converted.jsonl
    python scripts/validate_dataset.py --data data/<real>.jsonl --check-readiness
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SCRIPT_DIR.parent
sys.path.insert(0, str(_REPO_ROOT / "backend"))

from app.ml.labels import (  # noqa: E402
    CLAUSE_CATEGORIES,
    LABEL_FIELDS,
    RISK_LABELS,
    TEXT_FIELD,
)
from app.ml.data import (  # noqa: E402
    NULLABLE_FIELDS,
    REQUIRED_FIELDS,
)
from app.ml.schema import (  # noqa: E402
    GOLD_STATUSES,
    SCHEMA_VERSION,
    is_trainable,
    validate_record,
)
from app.ml.splits import normalize_text  # noqa: E402

# Planning targets from the training-readiness audit (not measured values):
# enough examples that per-class test metrics have usable confidence intervals.
READINESS_MIN_PER_CATEGORY = 150
READINESS_MIN_PER_RISK = 1000
READINESS_MIN_PER_CATEGORY_RISK_CELL = 20

DEFAULT_DATA = _REPO_ROOT / "data" / "jurisscan_pilot_v0.1.jsonl"


def _parse_jsonl(path: Path) -> tuple[list[dict], list[str]]:
    records: list[dict] = []
    errors: list[str] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, raw in enumerate(handle, start=1):
            stripped = raw.strip()
            if not stripped:
                continue
            try:
                obj = json.loads(stripped)
            except json.JSONDecodeError as exc:
                errors.append(f"line {line_number}: invalid JSON ({exc.msg})")
                continue
            if not isinstance(obj, dict):
                errors.append(f"line {line_number}: expected a JSON object")
                continue
            records.append(obj)
    return records, errors


def validate(records: list[dict]) -> dict:
    errors: list[str] = []
    warnings: list[str] = []

    if not records:
        errors.append("dataset contains no records")

    field_counts = Counter()
    for record in records:
        field_counts.update(record.keys())

    missing_fields = [f for f in REQUIRED_FIELDS if field_counts.get(f, 0) < len(records)]
    if missing_fields:
        for field in missing_fields:
            present = field_counts.get(field, 0)
            errors.append(
                f"required field {field!r} missing in {len(records) - present} record(s)"
            )
    extra_fields = sorted(set(field_counts) - set(REQUIRED_FIELDS))
    if extra_fields:
        warnings.append(f"unexpected extra field(s): {extra_fields}")

    ids = [r.get("id") for r in records]
    duplicate_ids = sorted({i for i in ids if ids.count(i) > 1})
    if duplicate_ids:
        errors.append(f"duplicate id(s): {duplicate_ids}")
    blank_ids = [i for i in ids if not i]
    if blank_ids:
        errors.append(f"{len(blank_ids)} record(s) have an empty id")

    expected_categories = set(CLAUSE_CATEGORIES)
    expected_risks = set(RISK_LABELS)
    seen_categories = set()
    seen_risks = set()
    category_counter: Counter = Counter()
    risk_counter: Counter = Counter()
    missing_values: Counter = Counter()

    for record in records:
        rid = record.get("id", "<no-id>")
        for field in REQUIRED_FIELDS:
            if field not in record:
                continue
            value = record[field]
            if value is None or (isinstance(value, str) and not value.strip()):
                missing_values[field] += 1
                if field not in NULLABLE_FIELDS:
                    errors.append(f"{rid}: required field {field!r} is empty")

        category = record.get("clause_category")
        if category is not None:
            category_counter[str(category)] += 1
            if str(category) not in expected_categories:
                errors.append(f"{rid}: invalid clause_category {category!r}")
            seen_categories.add(str(category))

        risk = record.get("risk_level")
        if risk is not None:
            risk_counter[str(risk)] += 1
            if str(risk) not in expected_risks:
                errors.append(f"{rid}: invalid risk_level {risk!r}")
            seen_risks.add(str(risk))

        if record.get(TEXT_FIELD) is not None and not str(record[TEXT_FIELD]).strip():
            errors.append(f"{rid}: clause_text is empty")

        # Synthetic / unreviewed invariants for the pilot.
        if record.get("review_status") not in (None, "SYNTHETIC_UNREVIEWED"):
            warnings.append(
                f"{rid}: review_status={record.get('review_status')!r} "
                "(pilot is expected to be SYNTHETIC_UNREVIEWED)"
            )
        if record.get("generation_source") not in (None, "SYNTHETIC_AI"):
            warnings.append(f"{rid}: unexpected generation_source")
        if record.get("legal_reference") is not None:
            warnings.append(
                f"{rid}: legal_reference is non-null; pilot policy expects null"
            )

    if seen_risks != expected_risks:
        errors.append(
            "risk label set mismatch: expected "
            f"{sorted(expected_risks)}, found {sorted(seen_risks)}"
        )
    missing_categories = sorted(expected_categories - seen_categories)
    if missing_categories:
        errors.append(
            f"category label set mismatch: {len(missing_categories)} of "
            f"{len(expected_categories)} expected categories absent: {missing_categories}"
        )

    texts = [str(r.get(TEXT_FIELD, "")) for r in records]
    exact_duplicate_texts = sum(count - 1 for count in Counter(texts).values() if count > 1)

    return {
        "record_count": len(records),
        "field_set_matches_expected": not extra_fields and not missing_fields,
        "required_fields": list(REQUIRED_FIELDS),
        "missing_fields": missing_fields,
        "extra_fields": extra_fields,
        "missing_value_counts": dict(sorted(missing_values.items())),
        "unique_ids": len(set(ids)) == len(ids),
        "duplicate_ids": duplicate_ids,
        "valid_categories": seen_categories <= expected_categories,
        "valid_risks": seen_risks <= expected_risks,
        "expected_category_count": len(expected_categories),
        "observed_category_count": len(seen_categories),
        "missing_expected_categories": missing_categories,
        "category_counts": dict(sorted(category_counter.items())),
        "risk_counts": dict(sorted(risk_counter.items())),
        "expected_risk_labels": list(RISK_LABELS),
        "observed_risk_labels": sorted(seen_risks),
        "both_label_sets_present": seen_risks == expected_risks and len(seen_categories) > 0,
        "exact_duplicate_clause_texts": exact_duplicate_texts,
        "label_fields": dict(LABEL_FIELDS),
        "errors": errors,
        "warnings": warnings,
    }


def cohen_kappa(pairs: list[tuple[str, str]]) -> float | None:
    """Cohen's kappa for two raters; None when undefined."""

    if not pairs:
        return None
    n = len(pairs)
    observed = sum(1 for a, b in pairs if a == b) / n
    first = Counter(a for a, _ in pairs)
    second = Counter(b for _, b in pairs)
    expected = sum(first[k] * second.get(k, 0) for k in first) / (n * n)
    if expected >= 1.0:
        return None
    return round((observed - expected) / (1 - expected), 4)


def validate_v02(
    records: list[dict],
    *,
    require_full_coverage: bool = False,
    check_readiness: bool = False,
) -> dict:
    errors: list[str] = []
    warnings: list[str] = []

    for record in records:
        record_errors, record_warnings = validate_record(record)
        errors.extend(record_errors)
        warnings.extend(record_warnings)

    ids = [r.get("id") for r in records]
    id_counts = Counter(ids)
    duplicate_ids = sorted(str(i) for i, c in id_counts.items() if c > 1)
    if duplicate_ids:
        errors.append(f"duplicate id(s): {duplicate_ids}")

    # Identical text must carry identical final labels.
    by_text: dict[str, list[dict]] = {}
    for record in records:
        by_text.setdefault(normalize_text(record.get(TEXT_FIELD)), []).append(record)
    duplicate_texts = 0
    for group in by_text.values():
        if len(group) < 2:
            continue
        duplicate_texts += len(group) - 1
        labels = {(r.get("clause_category"), r.get("risk_level")) for r in group}
        members = [str(r.get("id")) for r in group]
        if len(labels) > 1:
            errors.append(f"identical clause text with conflicting labels: {members}")
        docs = {r.get("source_document_id") for r in group}
        if len(docs) > 1:
            warnings.append(
                f"identical clause text in {len(docs)} source documents {members}; "
                "the split keeps them together"
            )

    # Document-level attributes must agree within a source document.
    documents: dict[str, list[dict]] = {}
    for record in records:
        documents.setdefault(str(record.get("source_document_id")), []).append(record)
    for doc_id, members in documents.items():
        for field in ("contract_type", "generation_source", "jurisdiction"):
            values = {m.get(field) for m in members}
            if len(values) > 1:
                errors.append(f"source_document_id {doc_id!r} mixes {field} values {sorted(map(str, values))}")

    trainable = [r for r in records if is_trainable(r)]
    status_counts = Counter((r.get("adjudication") or {}).get("status") for r in records)
    annotator_counts = Counter(
        a.get("annotator_id")
        for r in records
        for a in (r.get("annotations") or [])
        if isinstance(a, dict)
    )

    agreement: dict = {}
    for field in ("clause_category", "risk_level"):
        pairs = []
        for r in records:
            humans = [
                a for a in (r.get("annotations") or [])
                if isinstance(a, dict) and a.get("annotator_type") != "MACHINE"
            ]
            if len(humans) >= 2:
                pairs.append((str(humans[0].get(field)), str(humans[1].get(field))))
        agreement[field] = {
            "doubly_annotated_records": len(pairs),
            "percent_agreement": round(sum(a == b for a, b in pairs) / len(pairs), 4) if pairs else None,
            "cohen_kappa_first_two_annotators": cohen_kappa(pairs),
        }

    category_counter = Counter(str(r.get("clause_category")) for r in trainable)
    risk_counter = Counter(str(r.get("risk_level")) for r in trainable)
    cells = Counter((str(r.get("clause_category")), str(r.get("risk_level"))) for r in trainable)
    missing_categories = sorted(set(CLAUSE_CATEGORIES) - set(category_counter))
    missing_risks = sorted(set(RISK_LABELS) - set(risk_counter))
    coverage_messages = []
    if not trainable:
        coverage_messages.append(
            "no trainable records (all are UNREVIEWED, PENDING or DISPUTED)"
        )
    if missing_categories:
        coverage_messages.append(
            f"{len(missing_categories)} of {len(CLAUSE_CATEGORIES)} categories have no trainable record"
        )
    if missing_risks:
        coverage_messages.append(f"risk levels with no trainable record: {missing_risks}")
    (errors if require_full_coverage else warnings).extend(coverage_messages)

    shortfalls = {
        "categories_below_min": {
            c: category_counter.get(c, 0)
            for c in CLAUSE_CATEGORIES
            if category_counter.get(c, 0) < READINESS_MIN_PER_CATEGORY
        },
        "risk_levels_below_min": {
            r: risk_counter.get(r, 0)
            for r in RISK_LABELS
            if risk_counter.get(r, 0) < READINESS_MIN_PER_RISK
        },
        "category_risk_cells_below_min": sum(
            1
            for c in CLAUSE_CATEGORIES
            for r in RISK_LABELS
            if cells.get((c, r), 0) < READINESS_MIN_PER_CATEGORY_RISK_CELL
        ),
    }
    ready = not any(
        (shortfalls["categories_below_min"], shortfalls["risk_levels_below_min"],
         shortfalls["category_risk_cells_below_min"])
    )
    if check_readiness and not ready:
        errors.append(
            "dataset is below the training-readiness targets "
            f"({len(shortfalls['categories_below_min'])} categories < {READINESS_MIN_PER_CATEGORY}, "
            f"{len(shortfalls['risk_levels_below_min'])} risk levels < {READINESS_MIN_PER_RISK}, "
            f"{shortfalls['category_risk_cells_below_min']} category x risk cells < "
            f"{READINESS_MIN_PER_CATEGORY_RISK_CELL})"
        )

    return {
        "schema_version": SCHEMA_VERSION,
        "record_count": len(records),
        "unique_ids": not duplicate_ids,
        "duplicate_ids": duplicate_ids,
        "source_documents": len(documents),
        "exact_duplicate_clause_texts": duplicate_texts,
        "adjudication_status_counts": dict(sorted((str(k), v) for k, v in status_counts.items())),
        "trainable_records": len(trainable),
        "gold_eligible_records": sum(
            1 for r in trainable
            if (r.get("adjudication") or {}).get("status") in GOLD_STATUSES
            and r.get("generation_source") != "SYNTHETIC_AI"
        ),
        "annotators": len(annotator_counts),
        "annotations_per_annotator": dict(sorted((str(k), v) for k, v in annotator_counts.items())),
        "agreement": agreement,
        "category_counts_trainable": dict(sorted(category_counter.items())),
        "risk_counts_trainable": dict(sorted(risk_counter.items())),
        "missing_expected_categories": missing_categories,
        "missing_expected_risks": missing_risks,
        "readiness": {
            "targets": {
                "min_per_category": READINESS_MIN_PER_CATEGORY,
                "min_per_risk": READINESS_MIN_PER_RISK,
                "min_per_category_risk_cell": READINESS_MIN_PER_CATEGORY_RISK_CELL,
            },
            "meets_targets": ready,
            **shortfalls,
        },
        "label_fields": dict(LABEL_FIELDS),
        "errors": errors,
        "warnings": warnings,
    }


def _print_report_v02(report: dict) -> None:
    print(f"Schema:             v{report['schema_version']}")
    print(f"Records:            {report['record_count']} ({report['source_documents']} source documents)")
    print(f"Unique IDs:         {report['unique_ids']}")
    print(f"Adjudication:       {report['adjudication_status_counts']}")
    print(f"Trainable records:  {report['trainable_records']} (gold-eligible: {report['gold_eligible_records']})")
    print(f"Annotators:         {report['annotators']}")
    for field, stats in report["agreement"].items():
        print(f"Agreement {field:16s} n={stats['doubly_annotated_records']} "
              f"agree={stats['percent_agreement']} kappa={stats['cohen_kappa_first_two_annotators']}")
    print(f"Exact dup texts:    {report['exact_duplicate_clause_texts']}")
    print(f"Categories (trainable): {25 - len(report['missing_expected_categories'])}/25")
    print(f"Risk (trainable):   {report['risk_counts_trainable']}")
    readiness = report["readiness"]
    print(f"Readiness targets met: {readiness['meets_targets']} "
          f"({len(readiness['categories_below_min'])} categories, "
          f"{len(readiness['risk_levels_below_min'])} risk levels, "
          f"{readiness['category_risk_cells_below_min']} cells below target)")
    _print_messages(report)


def _print_messages(report: dict) -> None:
    if report["warnings"]:
        print(f"\nWarnings ({len(report['warnings'])}):")
        for warning in report["warnings"][:50]:
            print(f"  - {warning}")
        if len(report["warnings"]) > 50:
            print(f"  ... {len(report['warnings']) - 50} more (see --report)")
    if report["errors"]:
        print(f"\nERRORS ({len(report['errors'])}):")
        for error in report["errors"]:
            print(f"  - {error}")
    else:
        print("\nOK: dataset passed all checks.")


def _print_report(report: dict) -> None:
    print(f"Records:            {report['record_count']}")
    print(f"Unique IDs:         {report['unique_ids']}")
    print(f"Categories:         {report['observed_category_count']}/{report['expected_category_count']}")
    print(f"Risk labels:        {sorted(report['observed_risk_labels'])}")
    print(f"Both label sets:    {report['both_label_sets_present']}")
    print(f"Exact dup texts:    {report['exact_duplicate_clause_texts']}")
    print(f"Missing values:     {report['missing_value_counts'] or '{}'}")
    print("\nCategory counts:")
    for category, count in report["category_counts"].items():
        print(f"  {category:40s} {count}")
    print("\nRisk counts:")
    for risk, count in report["risk_counts"].items():
        print(f"  {risk:8s} {count}")

    _print_messages(report)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", default=str(DEFAULT_DATA), help="Path to the JSONL dataset.")
    parser.add_argument("--report", default=None, help="Optional path to write a JSON report.")
    parser.add_argument("--quiet", action="store_true", help="Only print the final status line.")
    parser.add_argument("--require-full-coverage", action="store_true",
                        help="v0.2: fail if any category or risk level has no trainable record.")
    parser.add_argument("--check-readiness", action="store_true",
                        help="v0.2: fail if trainable counts are below the training-readiness targets.")
    args = parser.parse_args(argv)

    path = Path(args.data)
    if not path.exists():
        print(f"ERROR: dataset not found: {path}", file=sys.stderr)
        return 2

    records, parse_errors = _parse_jsonl(path)
    versions = {r.get("schema_version") for r in records}
    is_v02 = any(v is not None for v in versions)
    if is_v02:
        report = validate_v02(
            records,
            require_full_coverage=args.require_full_coverage,
            check_readiness=args.check_readiness,
        )
        if None in versions:
            report["errors"].insert(0, "dataset mixes v0.1 records (no schema_version) with v0.2 records")
    else:
        report = validate(records)
    report["errors"] = parse_errors + report["errors"]

    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )

    if args.quiet:
        print("FAIL" if report["errors"] else "OK")
    elif is_v02:
        _print_report_v02(report)
    else:
        _print_report(report)

    return 1 if report["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
