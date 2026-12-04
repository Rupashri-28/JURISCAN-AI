#!/usr/bin/env python3
"""Convert the v0.1 synthetic pilot to the v0.2 annotation schema.

The conversion is mechanical and honest about provenance. It never invents a
human annotation:

* the generator's labels become one ``MACHINE`` annotation by
  ``jurisscan-pilot-generator``;
* ``adjudication.status`` is ``UNREVIEWED`` (v0.1 ``review_status`` was
  ``SYNTHETIC_UNREVIEWED`` for every record), so the records are excluded from
  training unless ``--include-unreviewed`` is passed for a smoke test;
* the pilot has no real source documents, so every clause gets its own
  synthetic ``source_document_id`` (``SYNTH-<id>``); ``split_group_id`` is
  kept, so contrast pairs still stay in one split. (Contrast pairs span
  different contract types, so they cannot be one document.)
* ``guideline_version`` is ``0.1-pilot`` (the pilot generation policy, not the
  v0.2 annotation guideline).

The input file is only read. The output must not already exist unless
``--force`` is given, and it can never be the input file.

Usage
-----
    python scripts/convert_v01_to_v02.py \
        --input data/jurisscan_pilot_v0.1.jsonl \
        --output data/jurisscan_pilot_v0.2_converted.jsonl
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SCRIPT_DIR.parent
sys.path.insert(0, str(_REPO_ROOT / "backend"))

from app.ml.data import DatasetError, load_jsonl  # noqa: E402
from app.ml.schema import SCHEMA_VERSION, validate_record  # noqa: E402
from app.ml.splits import sha256_file  # noqa: E402

DEFAULT_INPUT = _REPO_ROOT / "data" / "jurisscan_pilot_v0.1.jsonl"
DEFAULT_OUTPUT = _REPO_ROOT / "data" / "jurisscan_pilot_v0.2_converted.jsonl"
GENERATOR_ID = "jurisscan-pilot-generator"


def convert_record(record: dict) -> dict:
    if record.get("review_status") != "SYNTHETIC_UNREVIEWED" or record.get("generation_source") != "SYNTHETIC_AI":
        raise ValueError(
            f"{record.get('id')}: only SYNTHETIC_AI / SYNTHETIC_UNREVIEWED pilot records can be converted."
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "id": record["id"],
        "clause_text": record["clause_text"],
        "clause_category": record["clause_category"],
        "risk_level": record["risk_level"],
        "risk_reason": record["risk_reason"],
        "affected_party": record["affected_party"],
        "risk_type": record["risk_type"],
        "jurisdiction": record["jurisdiction"],
        "contract_type": record["contract_type"],
        "context_required": record["context_required"],
        "legal_reference": record["legal_reference"],
        "legal_reference_status": record["legal_reference_status"],
        "source_document_id": f"SYNTH-{record['id']}",
        "split_group_id": str(record["split_group_id"]),
        "generation_source": "SYNTHETIC_AI",
        "text_origin": "GENERATED",
        "guideline_version": "0.1-pilot",
        "annotations": [
            {
                "annotator_id": GENERATOR_ID,
                "annotator_type": "MACHINE",
                "clause_category": record["clause_category"],
                "risk_level": record["risk_level"],
            }
        ],
        "adjudication": {
            "status": "UNREVIEWED",
            "adjudicator_id": None,
            "comment": "Converted from v0.1 SYNTHETIC_UNREVIEWED; labels were produced by the generator and never reviewed.",
        },
        "notes": record.get("notes"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", default=str(DEFAULT_INPUT))
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--force", action="store_true", help="Overwrite an existing output file.")
    args = parser.parse_args(argv)

    source = Path(args.input).resolve()
    target = Path(args.output).resolve()
    if source == target:
        print("ERROR: --output must differ from --input; the v0.1 file is never modified.", file=sys.stderr)
        return 2
    if target.exists() and not args.force:
        print(f"ERROR: {target} exists (use --force to overwrite).", file=sys.stderr)
        return 2

    before = sha256_file(source)
    try:
        records = load_jsonl(source)
        converted = [convert_record(r) for r in records]
    except (DatasetError, KeyError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    problems = [e for r in converted for e in validate_record(r)[0]]
    if problems:
        print("ERROR: converted records fail the v0.2 schema:", *problems[:10], sep="\n  ", file=sys.stderr)
        return 1

    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="\n") as handle:
        for record in converted:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    if sha256_file(source) != before:  # pragma: no cover - defensive
        print("ERROR: input file changed during conversion.", file=sys.stderr)
        return 1

    print(f"Converted {len(converted)} records -> {target}")
    print("All records are UNREVIEWED (machine labels); they are excluded from training by default.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
