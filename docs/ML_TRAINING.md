# JurisScan-AI — InLegalBERT Training Pipeline

Status: **pilot pipeline, quality-gated in production.** Document analysis
calls the fine-tuned checkpoints through `backend/app/ml/inference.py`, but a
checkpoint only affects results after it passes the quality gate (section 12).
The checkpoints trained on the synthetic 100-record pilot do not pass it, so
with them the rule-based analyzer remains the only source of findings.

## 1. Task summary

Two independent sequence-classification experiments, both initialised from
[`law-ai/InLegalBERT`](https://huggingface.co/law-ai/InLegalBERT):

| Task | Output classes | Dataset label field |
|---|---|---|
| `category` | 25 clause categories | `clause_category` |
| `risk` | LOW / MEDIUM / HIGH | `risk_level` |

Only `clause_text` is used as input. Answer-derived fields (`risk_reason`,
`legal_reference`, `legal_reference_status`, `risk_type`, `affected_party`,
`context_required`, `notes`, ...) are **never** used as features.

## 2. Environment setup

The project already has a virtual environment at the repository root
(`.venv`). Use it — do not create `backend\.venv`. From the repository root:

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt -r backend\requirements-ml.txt
```

`requirements-ml.txt` installs `torch`, `transformers`, `scikit-learn` and
`numpy` only. The backend runtime (`requirements.txt`) imports nothing from
PyTorch/Transformers at startup.

## 3. Dataset format and validation (no model required)

New annotation work uses schema v0.2: see
[`DATASET_SCHEMA_v0.2.md`](DATASET_SCHEMA_v0.2.md) (fields, rules, examples) and
[`ANNOTATION_GUIDELINES_v0.2.md`](ANNOTATION_GUIDELINES_v0.2.md) (how to label).
The validator detects v0.1 or v0.2 automatically:

```powershell
.\.venv\Scripts\python.exe scripts\validate_dataset.py --data data\jurisscan_pilot_v0.1.jsonl
.\.venv\Scripts\python.exe scripts\validate_dataset.py --data data\examples\v0.2_schema_examples.jsonl
# Before a real training run:
.\.venv\Scripts\python.exe scripts\validate_dataset.py --data data\<dataset>.jsonl --require-full-coverage --check-readiness
```

For v0.2 it checks every record against the schema and label-consistency rules,
duplicate ids, identical text with conflicting labels, per-document
consistency, and reports adjudication status counts, trainable/gold counts,
inter-annotator agreement (percent and Cohen's kappa) and readiness targets
(>=150 per category, >=1,000 per risk level, >=20 per category x risk cell;
planning targets, not measurements). It never modifies the dataset.

The v0.1 pilot is unchanged. `scripts\convert_v01_to_v02.py` writes a v0.2
copy (`data\jurisscan_pilot_v0.2_converted.jsonl`) in which every record is
`UNREVIEWED` with a `MACHINE` annotation, so it has **zero trainable records**
unless `--include-unreviewed` is passed for a smoke test.

## 4. Which records are used

Only records with `adjudication.status` SINGLE_ANNOTATED, AGREED or
ADJUDICATED are trained and evaluated on. v0.1 data and UNREVIEWED v0.2
records need `--include-unreviewed`; such runs are pipeline smoke tests and
must never be deployed. PENDING and DISPUTED records are always excluded.

## 5. Splits

One split is shared by both tasks (`app/ml/splits.py`, `document_grouped_split`):

- Records sharing a `source_document_id`, a `split_group_id` or the same
  normalised clause text form one component; each component goes to exactly
  one of train / val / test (70/15/15 by records).
- Components are placed rarest-label first, balancing `clause_category` and
  `risk_level` together; while a label has at least 5 components, val and test
  each receive one. Labels below that are reported as coverage gaps.
- A leakage check (shared documents, groups, texts or records) runs before the
  split is used.
- `split.json` stores record ids, the dataset SHA-256 and a digest of each
  split's records. `--split-file` reuses a split and refuses a different or
  edited dataset.

Plan only (writes nothing, loads no model):

```powershell
.\.venv\Scripts\python.exe scripts\train_inlegalbert.py --task risk --data data\<dataset>.jsonl --validate-only
```

## 6. Baseline: TF-IDF + logistic regression

Run it first on the same data; InLegalBERT is only worth deploying if it beats
it on the test split.

```powershell
.\.venv\Scripts\python.exe scripts\baseline_tfidf.py --task risk --data data\<dataset>.jsonl --seeds 13 42 77
```

Word 1-2-gram TF-IDF, balanced class weights; `C` is chosen from
`--c-grid` (default 0.1 1 10) on validation macro-F1. Logistic regression with
lbfgs is deterministic, so seeds give identical numbers (kept for an identical
output layout).

## 7. InLegalBERT training

```powershell
.\.venv\Scripts\python.exe scripts\train_inlegalbert.py --task risk --data data\<dataset>.jsonl --seeds 13 42 77 --epochs 10 --patience 3
```

| Option | Default | Purpose |
|---|---|---|
| `--task` | `category` | `category` or `risk` |
| `--data` / `--dataset-version` | pilot / file stem | Dataset file and version label |
| `--include-unreviewed` | off | Allow v0.1 / UNREVIEWED labels (smoke tests only) |
| `--seeds` | `42` | Repeat runs on the same split, one model per seed |
| `--split-seed` / `--split-file` | `42` / none | Make a new split or reuse a verified one |
| `--epochs`, `--batch-size`, `--learning-rate`, `--max-length` | 3, 8, 2e-5, 256 | Optimisation |
| `--patience` | 2 | Early stopping on validation macro-F1 |
| `--class-weight` | `sqrt_inverse` | `none` / `inverse` / `sqrt_inverse` |
| `--save-checkpoints` | `best` | `best` (selected seed only), `all`, `none` |
| `--output-root` / `--run-name` | `models\experiments` / timestamp | Run location |

Behaviour:
- Each epoch uses a new, reproducible order (`epoch_order(n, seed, epoch)`);
  v0.1 reused one fixed order every epoch.
- The best epoch per seed is chosen on validation macro-F1; the seed with the
  best validation macro-F1 becomes `best\`. Test results never affect
  selection.
- Full model state (parameters and buffers) is restored before evaluation.

## 8. Outputs and provenance

```
models\experiments\<task>\<run-name>\
├── split.json            # record ids, dataset sha256, split metadata
├── training_args.json
├── summary.json          # per-seed validation F1, test mean/std/min/max
├── metrics.json          # selected seed's test metrics, seed_aggregate_test, checkpoint_id
├── best\                 # selected seed's checkpoint (config, weights, tokenizer, label_map)
└── seed_<n>\
    ├── training_history.json
    └── {val,test}_{metrics.json,confusion_matrix.csv,predictions.csv,classification_report.txt,report.md}
```

Every `metrics.json` records `dataset.dataset_version`, `dataset.sha256`,
`dataset.record_count`, the records used/excluded, split algorithm and seed,
model, seed, `n_train/n_val/n_test`, accuracy with a 95% Wilson interval,
macro-F1 (over labels present in the split, plus the all-label value used in
v0.1), weighted-F1, per-class precision/recall/F1/support/predicted count,
labels absent or never predicted, mean confidence, ECE, and reliability
warnings.

Runs never write into `models\inlegalbert_<task>\` (the deployed checkpoint
read by the application) and never reuse an existing run folder. Deploy a run
only with the promotion script below; do not copy files by hand.

### Promotion and rollback

`scripts\promote_checkpoint.py` deploys a finished run to
`models\inlegalbert_<task>\`. It never acts without `--confirm`; without it,
it prints the checks and the plan.

```powershell
# 1. Check (dry run, changes nothing)
.\.venv\Scripts\python.exe scripts\promote_checkpoint.py promote --task risk --run models\experiments\risk\<run> --data data\<dataset>.jsonl --baseline-run models\experiments\risk\<baseline-run>
# 2. Promote (backs up the current checkpoint first)
.\.venv\Scripts\python.exe scripts\promote_checkpoint.py promote --task risk --run models\experiments\risk\<run> --data data\<dataset>.jsonl --baseline-run models\experiments\risk\<baseline-run> --confirm
# Undo the most recent promotion or rollback
.\.venv\Scripts\python.exe scripts\promote_checkpoint.py rollback --task risk --confirm
# Restore a specific backup / show deployed checkpoint, history and backups
.\.venv\Scripts\python.exe scripts\promote_checkpoint.py rollback --task risk --backup <backup-id> --confirm
.\.venv\Scripts\python.exe scripts\promote_checkpoint.py history --task risk
```

All checks must pass before promotion:

| Check | Requirement |
|---|---|
| `run_layout` | `best\` has config, weights, tokenizer and `label_map.json`; `metrics.json` and `split.json` exist |
| `run_location` | The run is an experiment folder, not a deployed checkpoint or a backup |
| `metrics_scope` / `metrics_complete` | Test-split metrics for this task from a finished `train_inlegalbert.py` run |
| `reviewed_labels_only` | The run did not use `--include-unreviewed` |
| `labels` | Classifier head, `label_map.json` and metrics use exactly the canonical labels |
| `checkpoint_identity` | The weights' fingerprint equals the `checkpoint_id` recorded with the metrics |
| `dataset_hash_recorded` / `dataset_file_matches` | `metrics.json` and `split.json` record the same SHA-256, `--data` is that file, and the split's records are unchanged |
| `quality_gate` | The application's gate (`ML_GATE_*` settings) approves the run; `--min-macro-f1` / `--min-test-samples` can only make it stricter |
| `beats_baseline` | With `--baseline-run`: higher test macro-F1 than the TF-IDF baseline mean on the identical split |
| `not_already_deployed` | The candidate differs from the current checkpoint |
| `load_check` | Loads on CPU and returns a probability distribution (`--skip-load-check` only where PyTorch is unavailable) |

On `--confirm`:
1. A per-task lock prevents concurrent promotions or rollbacks.
2. The current `models\inlegalbert_<task>\` is copied to
   `models\checkpoint_backups\<task>\<backup-id>\` and every file is verified
   by SHA-256. Nothing proceeds if that fails.
3. The run's `best\`, `metrics.json`, `split.json`, `summary.json` and
   `training_args.json` are copied to a staging folder and verified, plus a
   `promotion.json` with the checks, thresholds, dataset and backup id.
4. The staging folder replaces the deployed folder by directory renames. If
   that fails (on Windows usually because the backend holds the model open:
   stop it and retry), the previous folder is put back.
5. The action is appended to `models\checkpoint_backups\<task>\history.jsonl`.

`rollback` verifies the backup's hashes, backs up the current state, then
restores the backup. By default it restores the state before the most recent
promotion or rollback, so running it twice re-applies the undone change. It
does not re-apply the quality gate (it returns to a previously deployed
state). Backups are never deleted automatically. Running backends pick up the
new checkpoint on their next document, because the model cache is keyed by the
checkpoint fingerprint.

## 9. Evaluation

```powershell
# A v0.2 run (split and dataset hash verified):
.\.venv\Scripts\python.exe scripts\evaluate_inlegalbert.py --task risk --data data\<dataset>.jsonl --model-dir models\experiments\risk\<run>\best
# A legacy v0.1 checkpoint (position-based split; reported as unverifiable):
.\.venv\Scripts\python.exe scripts\evaluate_inlegalbert.py --task category
```

Reports go to `--output-dir` or `models\evaluations\<task>\<split>-<checkpoint>-<time>\`
(never into a checkpoint folder) with the same files and fields as above, plus
the checkpoint fingerprint and split-verification warnings.

Fixed for category evaluation: v0.1 averaged macro-F1 over all 25 categories,
counting every category missing from a 14-record test split as F1 = 0; it also
wrote reports into the checkpoint folder, and nothing checked that the dataset
matched the split.

## 10. CPU / GPU considerations

- The pipeline runs on CPU out of the box. A 3-epoch smoke run of `risk` on the
  100-record pilot takes roughly a few minutes on a modern CPU (InLegalBERT is a
  ~110M-parameter BERT; all sequences are short).
- `--device auto` selects CUDA only when `torch.cuda.is_available()` is true,
  and enables fp16 mixed precision then. The repository's current environment is
  CPU-only (`torch 2.8.0+cpu`, no CUDA).
- For any meaningful training beyond the smoke test, provision a GPU (or use
  parameter-efficient fine-tuning / a smaller model). With such a tiny dataset,
  a GPU will not improve the *quality* of results — it only shortens wall time.

## 11. Reusable inference code

`backend/app/ml/` provides dependency-light helpers:

- `labels.py` — canonical label sets (single source of truth).
- `data.py` — JSONL loading and group-aware splitting.
- `metrics.py` — scikit-learn metric wrappers.
- `predictor.py` — `TaskPredictor` / `load_predictor(task, ...)` for loading a
  fine-tuned checkpoint and running inference. PyTorch/Transformers are imported
  lazily so the backend application never imports them at startup.

Example:

```python
from app.ml.predictor import load_predictor

predictor = load_predictor("risk", models_root="models")
result = predictor.predict_one(
    "The Company may terminate this Agreement at any time for convenience..."
)
print(result.label, result.confidence, result.scores)
```

## 12. Document-pipeline integration

`backend/app/services/processing.py` runs, for every uploaded document:

1. extraction / OCR / segmentation (unchanged),
2. the rule-based baseline (`app/services/analysis.py`) - always, and it alone
   sets the risk score,
3. `app/services/ml_analysis.py`, which calls `app/ml/inference.py` on the
   in-memory clause text before anything is encrypted or saved.

`ML_ANALYSIS_MODE` (see `.env.example`):

| Mode | Behaviour |
|---|---|
| `on` (default) | Load and apply only checkpoints that pass the gate. |
| `shadow` | Run every valid classifier (also gate-rejected ones), save predictions on each clause with `applied: false`, change no finding. Use this to collect predictions for review. |
| `off` | Skip ML. |

**Checkpoint gate** (`evaluate_checkpoint`):

- `INVALID` - `config.json` is not a `*ForSequenceClassification` model, or its
  `id2label` is not exactly the task's canonical labels. The published
  `law-ai/InLegalBERT` (`BertForPreTraining`) is always refused: a base
  language model is never used as a classifier.
- `REJECTED` - a real classifier whose recorded `metrics.json` fails
  `ML_GATE_MIN_TEST_SAMPLES` (100), `ML_GATE_MIN_MACRO_F1` (0.70), or (with
  `ML_GATE_REQUIRE_ALL_LABELS_PREDICTED`) never predicts a label that has test
  support. A checkpoint without `metrics.json` is treated as unevaluated and
  rejected. Metrics are copied, never recomputed or estimated.
- `APPROVED` - applied in `on` mode.

**How approved predictions are used**

- `risk`: if the model rates a clause MEDIUM/HIGH with confidence of at least
  `ML_MIN_CONFIDENCE` and **no rule fired** on it, a finding with
  `source = "ML"`, `rule_code = ML_RISK_<LEVEL>` and `model_confidence` is
  added. It is always `requires_review`, has no citation, and says that the
  model gives no reason. Clauses that rules already flagged get no extra
  finding; the agreement (`AGREES` / `ML_HIGHER` / `ML_LOWER`) is stored in the
  clause's `ml_predictions`.
- `category`: stored as context in `clauses.ml_predictions` next to the
  rule keyword type; it never creates findings.
- ML findings never change `analyses.risk_score`. The engine name becomes
  `rule-based-baseline-v1+inlegalbert`, and `analyses.ml_metadata` records the
  gate status, reasons, checkpoint fingerprint and recorded test metrics.
  The API, the UI and the PDF report label each finding as rule or ML.

**CPU inference**: the model loads once per process and checkpoint (it reloads
when the checkpoint fingerprint changes). Inference runs in length-sorted
batches (`ML_BATCH_SIZE`) under `torch.inference_mode`, with optional
`ML_NUM_THREADS`. If the ML extras are missing or inference fails, that is
recorded and the rule baseline still completes the document.

## 13. Limitations of the 100-record synthetic pilot (do not rely on these metrics)

- **Tiny, synthetic, unreviewed.** 100 AI-authored clauses; every record is
  `SYNTHETIC_UNREVIEWED`; `risk_reason` labels were authored alongside the text
  (label noise is possible and unmeasured).
- **Impossible stratification for `category`.** 25 classes with 2–5 examples
  each cannot be stratified into train/val/test; `--stratify` falls back for
  `category` (recorded in `split.json`). Some categories will be absent from
  validation/test splits entirely.
- **~15-record validation and test splits.** Early stopping and reported test
  metrics are extremely noisy. Many per-class precision/recall numbers are
  meaningless at this size.
- **Contrast-pair design.** Records within a `split_group_id` are near-duplicates
  by construction; group-aware splitting mitigates leakage but the 5 shared
  groups mean ~10 records share a thematic pair.
- **Single jurisdiction and no verified law.** All records are Indian and none
  cite verified legal references. The model learns to mimic this pilot, not to
  do legal analysis.
- **No legal reference as input.** `legal_reference`/`risk_reason` are never
  used, so the classifier reasons from clause wording alone by design.
- **Scope:** the pipeline validates plumbing (download, tokenization, splitting,
  training loop, metrics) on the pilot. Treat any reported F1 as a pipeline
  smoke signal only, and re-train on a vetted, larger dataset before any
  product decision.