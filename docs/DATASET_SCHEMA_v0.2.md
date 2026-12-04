# JurisScan-AI clause dataset — schema v0.2

v0.2 replaces the v0.1 pilot format for all new annotation work. It records
**where each clause came from**, **who labelled it** and **how disagreements
were resolved**, so that training uses only reviewed labels and splits cannot
leak a contract across train and test.

- Code: `backend/app/ml/schema.py` (record rules), `backend/app/ml/splits.py`
  (leakage-safe splits), `scripts/validate_dataset.py` (validator).
- Labelling rules: [`ANNOTATION_GUIDELINES_v0.2.md`](ANNOTATION_GUIDELINES_v0.2.md).
- Worked examples (illustrative, not real annotations):
  [`data/examples/v0.2_schema_examples.jsonl`](../data/examples/v0.2_schema_examples.jsonl).
- The v0.1 pilot (`data/jurisscan_pilot_v0.1.jsonl`) is unchanged. A
  mechanical conversion is in `data/jurisscan_pilot_v0.2_converted.jsonl`
  (`scripts/convert_v01_to_v02.py`); every converted record is `UNREVIEWED`.

## 1. File format

UTF-8 JSON Lines: one JSON object per line, one clause per object. Optionally a
sibling `<file-stem>.manifest.json` with `{"dataset_version": "..."}`; otherwise
the file stem is the dataset version. Training and evaluation record the
version and the file's SHA-256 in every `metrics.json`.

## 2. Fields

| Field | Type | Required | Rules |
|---|---|---|---|
| `schema_version` | string | yes | `"0.2"` |
| `id` | string | yes | Unique, pseudonymous (`[A-Za-z0-9][A-Za-z0-9._-]{0,63}`) |
| `clause_text` | string | yes | The clause exactly as extracted (no corrections; see guideline 2) |
| `clause_category` | enum | yes | Final label; one of the 25 categories in `app/ml/labels.py` |
| `risk_level` | enum | yes | Final label; `LOW` / `MEDIUM` / `HIGH` |
| `risk_reason` | string | yes | Short justification (never a model input) |
| `affected_party` | enum | yes | Party whose risk is rated (guideline 3.1) |
| `risk_type` | enum | yes | `NONE`, `CONTRACTUAL`, `FINANCIAL`, `LEGAL_COMPLIANCE`, `OPERATIONAL`, `PRIVACY` |
| `jurisdiction` | enum | yes | `INDIA` |
| `contract_type` | enum | yes | `CONSUMER_SERVICE`, `EMPLOYMENT`, `FREELANCE_CONSULTING`, `NDA`, `OTHER`, `PRIVACY_POLICY`, `RENTAL_LEASE`, `SERVICE_AGREEMENT`, `TERMS_AND_CONDITIONS`, `VENDOR_BUSINESS` |
| `context_required` | bool | yes | True if the rating depends on text outside the clause |
| `legal_reference` | string/null | yes | Provision relied on, if any |
| `legal_reference_status` | enum | yes | `NOT_APPLICABLE`, `NEEDS_REVIEW`, `VERIFIED` |
| `source_document_id` | string | yes | Pseudonymous id of the source contract; **the split unit** |
| `split_group_id` | string/null | no | Extra grouping (contrast pairs, paraphrase families) |
| `generation_source` | enum | yes | `REAL_CONTRACT`, `PUBLIC_TEMPLATE`, `HUMAN_AUTHORED`, `SYNTHETIC_AI` |
| `text_origin` | enum | yes | `NATIVE_TEXT`, `OCR`, `GENERATED` |
| `guideline_version` | string | yes | `"0.2"` (or `"0.1-pilot"` for converted pilot records) |
| `annotations` | list | yes | One object per annotator (below) |
| `adjudication` | object | yes | How the final labels were reached (below) |
| `notes` | string/null | no | Free text; never a model input |

Unknown fields are rejected. Only `clause_text` is ever a model input.

### `annotations[]`

| Field | Required | Rules |
|---|---|---|
| `annotator_id` | yes | Pseudonymous id; no e-mail addresses, names or spaces; unique within a record |
| `annotator_type` | yes | `LEGAL_EXPERT`, `TRAINED_ANNOTATOR`, `MACHINE` |
| `clause_category` | yes | That annotator's own category |
| `risk_level` | yes | That annotator's own risk level |
| `annotated_at` | no | ISO-8601 date or date-time |
| `comment` | no | Free text |

### `adjudication`

| Field | Required | Rules |
|---|---|---|
| `status` | yes | See below |
| `adjudicator_id` | yes (may be null) | Set **only** for `ADJUDICATED`; pseudonymous |
| `adjudicated_at` | no | ISO-8601 |
| `comment` | no | Reason for the decision |

| Status | Annotations required | Final labels must | Trainable | Gold test set |
|---|---|---|---|---|
| `UNREVIEWED` | ≥1 `MACHINE`, no human | equal the machine labels | only with `--include-unreviewed` (smoke tests) | no |
| `PENDING` | any | (provisional) | no | no |
| `SINGLE_ANNOTATED` | exactly 1 human | equal that annotation | yes | no |
| `AGREED` | ≥2 humans, identical labels | equal the agreed labels | yes | yes* |
| `ADJUDICATED` | ≥2 humans that disagree + `adjudicator_id` | be the adjudicator's decision | yes | yes* |
| `DISPUTED` | ≥2 humans that disagree | (provisional) | no | no |

\* and `generation_source` is not `SYNTHETIC_AI`.

## 3. Consistency rules enforced by the validator

Per record:
- `risk_type` is `NONE` **exactly when** `risk_level` is `LOW`.
- `VERIFIED` needs a non-empty `legal_reference`; `NOT_APPLICABLE` needs `null`.
- `text_origin` is `GENERATED` **exactly when** `generation_source` is `SYNTHETIC_AI`.
- Final labels agree with the annotations as required by the status table.
- An annotator appears at most once; `adjudicator_id` only with `ADJUDICATED`
  (warning if the adjudicator also annotated the record).

Across the file:
- `id` values are unique.
- Identical clause text (case/whitespace-insensitive) must have identical final
  labels (error); if it appears in several documents it is reported (warning)
  and the splitter keeps all copies together.
- All clauses of one `source_document_id` share `contract_type`,
  `generation_source` and `jurisdiction`.
- A v0.1 record mixed into a v0.2 file is an error.

Reported (not enforced unless asked):
- adjudication status counts, trainable and gold-eligible counts, annotators;
- percent agreement and Cohen's kappa on doubly annotated records;
- label coverage among trainable records (`--require-full-coverage` makes gaps errors);
- readiness against the planning targets (`--check-readiness` makes shortfalls
  errors): ≥150 trainable clauses per category, ≥1,000 per risk level, ≥20 per
  category × risk cell.

## 4. Splits

`document_grouped_split` (`app/ml/splits.py`) merges records that share a
`source_document_id`, a `split_group_id` or the same normalised text into one
component, places each component in exactly one of train/val/test (70/15/15),
and balances both label fields rarest-label first. While a label has at least 5
components, validation and test each get at least one. The split is checked
for leakage before use, and `split.json` stores record ids, the dataset SHA-256
and a digest of each split's records so a reused split is verified.

## 5. Example

A record with two disagreeing annotators resolved by an adjudicator (from the
examples file; illustrative only):

```json
{
  "schema_version": "0.2",
  "id": "EX-0003",
  "clause_text": "The Employee shall not, for a period of five (5) years after leaving employment, work for any business in India that competes with the Company.",
  "clause_category": "NON_COMPETE_AND_NON_SOLICITATION",
  "risk_level": "HIGH",
  "risk_reason": "Long, nationwide post-employment restraint on the Employee's livelihood.",
  "affected_party": "EMPLOYEE",
  "risk_type": "LEGAL_COMPLIANCE",
  "jurisdiction": "INDIA",
  "contract_type": "EMPLOYMENT",
  "context_required": false,
  "legal_reference": "Indian Contract Act, 1872, s.27",
  "legal_reference_status": "VERIFIED",
  "source_document_id": "EXDOC-B",
  "split_group_id": null,
  "generation_source": "HUMAN_AUTHORED",
  "text_origin": "NATIVE_TEXT",
  "guideline_version": "0.2",
  "annotations": [
    {"annotator_id": "ann-01", "annotator_type": "LEGAL_EXPERT",
     "clause_category": "NON_COMPETE_AND_NON_SOLICITATION", "risk_level": "HIGH"},
    {"annotator_id": "ann-03", "annotator_type": "TRAINED_ANNOTATOR",
     "clause_category": "EMPLOYMENT_AND_COMPENSATION", "risk_level": "MEDIUM"}
  ],
  "adjudication": {
    "status": "ADJUDICATED",
    "adjudicator_id": "adj-01",
    "adjudicated_at": "2026-12-03",
    "comment": "Restraint is the operative purpose (guideline 2.1); a long nationwide restraint is substantial exposure (guideline 3.2)."
  },
  "notes": "Illustrative example, not a real annotation."
}
```

The examples file also shows `SINGLE_ANNOTATED`, `AGREED`, `DISPUTED` and
`UNREVIEWED` records. Validate any file with:

```powershell
.\.venv\Scripts\python.exe scripts\validate_dataset.py --data data\examples\v0.2_schema_examples.jsonl
```

## 6. Migrating from v0.1

| v0.1 | v0.2 |
|---|---|
| `review_status = SYNTHETIC_UNREVIEWED` | `adjudication.status = UNREVIEWED` + one `MACHINE` annotation |
| `split_group_id` (only grouping) | `source_document_id` (required) + optional `split_group_id`; converted pilot clauses get `SYNTH-<id>` and keep their `split_group_id` |
| — | `text_origin`, `guideline_version`, `annotations`, `adjudication` |
