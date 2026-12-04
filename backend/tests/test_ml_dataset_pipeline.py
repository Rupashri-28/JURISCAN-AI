"""Dataset v0.2 schema, validator, converter, splits, baseline and training pipeline.

All datasets built here are small synthetic fixtures whose text is generated
from placeholder words; they exist only to exercise the code paths and say
nothing about legal content or model quality. Tests that need scikit-learn or
PyTorch/Transformers are skipped when those extras are not installed (CI only
installs backend/requirements.txt).
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from app.ml.experiment import ExperimentError, make_split, new_run_dir, verify_split_dataset
from app.ml.labels import RISK_LABELS
from app.ml.schema import is_trainable, validate_record
from app.ml.splits import (
    check_split_leakage,
    dataset_fingerprint,
    document_grouped_split,
    epoch_order,
    leakage_components,
    normalize_text,
)

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "scripts"
PILOT = REPO / "data" / "jurisscan_pilot_v0.1.jsonl"
EXAMPLES = REPO / "data" / "examples" / "v0.2_schema_examples.jsonl"


def _script(name: str):
    spec = importlib.util.spec_from_file_location(f"script_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _write(path: Path, records: list[dict]) -> Path:
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    return path


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --------------------------------------------------------------------------- #
# Synthetic v0.2 fixture                                                      #
# --------------------------------------------------------------------------- #

FIXTURE_CATEGORIES = ("TERMINATION", "PAYMENT_AND_FEES", "CONFIDENTIALITY", "ARBITRATION")
RISK_WORDS = {"LOW": "mutual balanced", "MEDIUM": "vague unilateral", "HIGH": "uncapped forfeiture"}


def make_record(rid, doc, category, risk, text, *, status="SINGLE_ANNOTATED", **overrides):
    record = {
        "schema_version": "0.2",
        "id": rid,
        "clause_text": text,
        "clause_category": category,
        "risk_level": risk,
        "risk_reason": "fixture",
        "affected_party": "BOTH_PARTIES",
        "risk_type": "NONE" if risk == "LOW" else "CONTRACTUAL",
        "jurisdiction": "INDIA",
        "contract_type": "SERVICE_AGREEMENT",
        "context_required": False,
        "legal_reference": None,
        "legal_reference_status": "NOT_APPLICABLE",
        "source_document_id": doc,
        "split_group_id": None,
        "generation_source": "HUMAN_AUTHORED",
        "text_origin": "NATIVE_TEXT",
        "guideline_version": "0.2",
        "annotations": [
            {"annotator_id": "ann-01", "annotator_type": "LEGAL_EXPERT",
             "clause_category": category, "risk_level": risk}
        ],
        "adjudication": {"status": status, "adjudicator_id": None},
        "notes": None,
    }
    record.update(overrides)
    return record


def fixture_dataset(n_docs: int = 40, per_doc: int = 3) -> list[dict]:
    records = []
    counter = 0
    for d in range(n_docs):
        doc = f"DOC-{d:03d}"
        for k in range(per_doc):
            category = FIXTURE_CATEGORIES[(d + k) % len(FIXTURE_CATEGORIES)]
            risk = RISK_LABELS[(d * per_doc + k) % 3]
            counter += 1
            text = (
                f"{category.lower().replace('_', ' ')} clause {RISK_WORDS[risk]} "
                f"terms for document {d} item {k}"
            )
            records.append(make_record(f"FX-{counter:04d}", doc, category, risk, text))
    # The same clause text in two different documents must stay together.
    dup = copy.deepcopy(records[0])
    dup.update(id="FX-DUP", source_document_id="DOC-999")
    records.append(dup)
    return records


# --------------------------------------------------------------------------- #
# Schema                                                                      #
# --------------------------------------------------------------------------- #


def test_documented_examples_are_valid():
    records = _read(EXAMPLES)
    assert {r["adjudication"]["status"] for r in records} == {
        "SINGLE_ANNOTATED", "AGREED", "ADJUDICATED", "DISPUTED", "UNREVIEWED"
    }
    for record in records:
        errors, _ = validate_record(record)
        assert errors == [], errors


def _example(status: str) -> dict:
    return copy.deepcopy(next(r for r in _read(EXAMPLES) if r["adjudication"]["status"] == status))


@pytest.mark.parametrize(
    "status,mutate,expected",
    [
        ("SINGLE_ANNOTATED", lambda r: r.pop("source_document_id"), "missing required field 'source_document_id'"),
        ("SINGLE_ANNOTATED", lambda r: r.update(extra_field=1), "unknown field"),
        ("SINGLE_ANNOTATED", lambda r: r.update(clause_category="SOMETHING"), "invalid clause_category"),
        ("SINGLE_ANNOTATED", lambda r: r.update(risk_type="FINANCIAL"), "risk_type must be NONE"),
        ("SINGLE_ANNOTATED", lambda r: r.update(risk_level="HIGH"), "final labels must equal the single human annotation"),
        ("SINGLE_ANNOTATED", lambda r: r["annotations"][0].update(annotator_id="jane@example.com"), "pseudonymous"),
        ("SINGLE_ANNOTATED", lambda r: r.update(legal_reference_status="VERIFIED"), "VERIFIED requires a legal_reference"),
        ("SINGLE_ANNOTATED", lambda r: r.update(text_origin="GENERATED"), "text_origin GENERATED"),
        ("SINGLE_ANNOTATED", lambda r: r["adjudication"].update(adjudicator_id="adj-9"), "only allowed when status is ADJUDICATED"),
        ("AGREED", lambda r: r["annotations"][1].update(risk_level="HIGH"), "AGREED but human annotators disagree"),
        ("AGREED", lambda r: r["annotations"][1].update(annotator_id="ann-01"), "appears more than once"),
        ("AGREED", lambda r: r["annotations"].pop(), "AGREED requires at least two"),
        ("ADJUDICATED", lambda r: r["adjudication"].update(adjudicator_id=None), "requires adjudicator_id"),
        ("ADJUDICATED", lambda r: r["annotations"][1].update(clause_category=r["clause_category"], risk_level="HIGH"), "annotators agree; use AGREED"),
        ("DISPUTED", lambda r: r["annotations"][1].update(risk_level="MEDIUM"), "DISPUTED requires"),
        ("UNREVIEWED", lambda r: r["annotations"][0].update(annotator_type="LEGAL_EXPERT"), "must not carry human annotations"),
        ("UNREVIEWED", lambda r: r["adjudication"].update(status="FINAL"), "invalid adjudication.status"),
    ],
)
def test_schema_rejects_inconsistent_records(status, mutate, expected):
    record = _example(status)
    mutate(record)
    errors, _ = validate_record(record)
    assert any(expected in e for e in errors), errors


def test_adjudicator_who_also_annotated_is_a_warning():
    record = _example("ADJUDICATED")
    record["adjudication"]["adjudicator_id"] = record["annotations"][0]["annotator_id"]
    errors, warnings = validate_record(record)
    assert errors == []
    assert any("independent adjudicator" in w for w in warnings)


def test_trainable_statuses():
    by_status = {r["adjudication"]["status"]: r for r in _read(EXAMPLES)}
    assert is_trainable(by_status["SINGLE_ANNOTATED"])
    assert is_trainable(by_status["AGREED"])
    assert is_trainable(by_status["ADJUDICATED"])
    assert not is_trainable(by_status["DISPUTED"])
    assert not is_trainable(by_status["UNREVIEWED"])
    assert is_trainable(by_status["UNREVIEWED"], include_unreviewed=True)
    assert not is_trainable(by_status["DISPUTED"], include_unreviewed=True)
    v01 = _read(PILOT)[0]
    assert not is_trainable(v01) and is_trainable(v01, include_unreviewed=True)


# --------------------------------------------------------------------------- #
# Validator CLI                                                               #
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def validator():
    return _script("validate_dataset")


def test_validator_still_accepts_v01_pilot(validator):
    before = _sha(PILOT)
    assert validator.main(["--data", str(PILOT), "--quiet"]) == 0
    assert _sha(PILOT) == before


def test_validator_accepts_examples_and_reports_agreement(validator, tmp_path):
    report_path = tmp_path / "report.json"
    assert validator.main(["--data", str(EXAMPLES), "--report", str(report_path), "--quiet"]) == 0
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["trainable_records"] == 3
    assert report["gold_eligible_records"] == 2
    assert report["agreement"]["risk_level"]["doubly_annotated_records"] == 3
    assert report["readiness"]["meets_targets"] is False


def test_validator_coverage_and_readiness_flags(validator):
    assert validator.main(["--data", str(EXAMPLES), "--quiet", "--require-full-coverage"]) == 1
    assert validator.main(["--data", str(EXAMPLES), "--quiet", "--check-readiness"]) == 1


def test_validator_rejects_conflicting_duplicate_text(validator, tmp_path):
    records = fixture_dataset(4, 2)
    clash = copy.deepcopy(records[0])
    clash.update(id="FX-CLASH", risk_level="HIGH", risk_type="FINANCIAL")
    clash["annotations"][0]["risk_level"] = "HIGH"
    path = _write(tmp_path / "clash.jsonl", records + [clash])
    report = tmp_path / "r.json"
    assert validator.main(["--data", str(path), "--quiet", "--report", str(report)]) == 1
    assert any("conflicting labels" in e for e in json.loads(report.read_text())["errors"])


def test_validator_rejects_mixed_document_attributes_and_versions(validator, tmp_path):
    records = fixture_dataset(4, 2)
    records[1]["contract_type"] = "NDA"  # same document as records[0]
    report = tmp_path / "r.json"
    path = _write(tmp_path / "mixed.jsonl", records)
    assert validator.main(["--data", str(path), "--quiet", "--report", str(report)]) == 1
    assert any("mixes contract_type" in e for e in json.loads(report.read_text())["errors"])

    v01 = _read(PILOT)[:1]
    path = _write(tmp_path / "versions.jsonl", fixture_dataset(2, 1) + v01)
    assert validator.main(["--data", str(path), "--quiet", "--report", str(report)]) == 1
    assert "mixes v0.1" in json.loads(report.read_text())["errors"][0]


# --------------------------------------------------------------------------- #
# Converter                                                                   #
# --------------------------------------------------------------------------- #


def test_converter_is_lossless_honest_and_leaves_v01_untouched(tmp_path, validator):
    converter = _script("convert_v01_to_v02")
    before = _sha(PILOT)
    out = tmp_path / "converted.jsonl"
    assert converter.main(["--input", str(PILOT), "--output", str(out)]) == 0
    assert _sha(PILOT) == before

    original = _read(PILOT)
    converted = _read(out)
    assert len(converted) == len(original)
    for old, new in zip(original, converted):
        for field in ("id", "clause_text", "clause_category", "risk_level", "risk_reason", "split_group_id"):
            assert new[field] == old[field]
        assert new["source_document_id"] == f"SYNTH-{old['id']}"
        assert new["adjudication"]["status"] == "UNREVIEWED"
        assert [a["annotator_type"] for a in new["annotations"]] == ["MACHINE"]
        assert not is_trainable(new)
    assert validator.main(["--data", str(out), "--quiet"]) == 0

    assert converter.main(["--input", str(PILOT), "--output", str(out)]) == 2  # exists
    assert converter.main(["--input", str(PILOT), "--output", str(PILOT)]) == 2  # same file


def test_checked_in_converted_pilot_matches_converter(tmp_path):
    checked_in = REPO / "data" / "jurisscan_pilot_v0.2_converted.jsonl"
    if not checked_in.exists():
        pytest.skip("converted pilot not generated")
    out = tmp_path / "again.jsonl"
    assert _script("convert_v01_to_v02").main(["--input", str(PILOT), "--output", str(out)]) == 0
    assert out.read_bytes() == checked_in.read_bytes()


# --------------------------------------------------------------------------- #
# Splits                                                                      #
# --------------------------------------------------------------------------- #


def test_components_merge_documents_groups_and_duplicate_text():
    records = fixture_dataset(6, 2)
    components = leakage_components(records)
    where = {i: n for n, c in enumerate(components) for i in c}
    dup_index = len(records) - 1
    assert where[dup_index] == where[0]  # duplicate text in another document
    assert where[0] == where[1]  # same document


def test_split_has_no_leakage_and_is_deterministic():
    records = fixture_dataset()
    splits, meta = document_grouped_split(records, seed=7)
    assert check_split_leakage(records, splits) == {}
    assert meta["leakage_check"] == "passed"
    assert sorted(i for s in splits.values() for i in s) == list(range(len(records)))
    again, _ = document_grouped_split(records, seed=7)
    assert again == splits
    other, _ = document_grouped_split(records, seed=8)
    assert other != splits

    docs = {name: {records[i]["source_document_id"] for i in idx} for name, idx in splits.items()}
    assert not (docs["train"] & docs["val"] or docs["train"] & docs["test"] or docs["val"] & docs["test"])
    texts = {name: {normalize_text(records[i]["clause_text"]) for i in idx} for name, idx in splits.items()}
    assert not (texts["train"] & texts["test"])


def test_split_is_label_aware():
    records = fixture_dataset()
    splits, meta = document_grouped_split(records, seed=3)
    for field in ("clause_category", "risk_level"):
        for name in ("val", "test"):
            assert meta["labels_missing_per_split"][field][name] == [], (field, name)
    sizes = meta["records_per_split"]
    assert sizes["train"] > sizes["val"] > 0 and sizes["test"] > 0


def test_split_keeps_pilot_contrast_pairs_together():
    from app.ml.data import load_jsonl

    records = load_jsonl(PILOT)
    splits, _ = document_grouped_split(records, seed=42)
    assert check_split_leakage(records, splits) == {}
    split_of = {records[i]["id"]: n for n, idx in splits.items() for i in idx}
    for a, b in (("JSIN_000011", "JSIN_000012"), ("JSIN_000040", "JSIN_000042")):
        assert split_of[a] == split_of[b]


def test_check_split_leakage_detects_shared_document():
    records = fixture_dataset(4, 2)
    leaks = check_split_leakage(records, {"train": [0], "val": [1], "test": []})
    assert "source_document_id" in leaks


def test_epoch_order_changes_every_epoch_and_is_reproducible():
    orders = [epoch_order(50, seed=42, epoch=e) for e in (1, 2, 3)]
    assert all(sorted(o) == list(range(50)) for o in orders)
    assert orders[0] != orders[1] != orders[2]
    assert epoch_order(50, 42, 2) == orders[1]
    assert epoch_order(50, 43, 1) != orders[0]


# --------------------------------------------------------------------------- #
# Fingerprints, split files and run directories                               #
# --------------------------------------------------------------------------- #


def test_dataset_fingerprint_hashes_file_and_reads_manifest(tmp_path):
    path = _write(tmp_path / "ds.jsonl", fixture_dataset(3, 1))
    records = _read(path)
    fp = dataset_fingerprint(path, records)
    assert fp["sha256"] == _sha(path)
    assert fp["dataset_version"] == "ds"
    assert fp["record_count"] == len(records)
    (tmp_path / "ds.manifest.json").write_text(json.dumps({"dataset_version": "batch-7"}))
    assert dataset_fingerprint(path, records)["dataset_version"] == "batch-7"
    assert dataset_fingerprint(path, records, dataset_version="x")["dataset_version"] == "x"


def test_saved_split_is_verified_against_dataset(tmp_path):
    path = _write(tmp_path / "ds.jsonl", fixture_dataset())
    records = _read(path)
    fp = dataset_fingerprint(path, records)
    splits, payload = make_split(records, fp, seed=1)
    split_file = tmp_path / "split.json"
    split_file.write_text(json.dumps(payload))

    reloaded, _ = make_split(records, fp, split_file=split_file)
    assert reloaded == splits

    other = dict(fp, sha256="0" * 64)
    with pytest.raises(ExperimentError, match="Split was made for dataset"):
        verify_split_dataset(payload, other, records)

    tampered = copy.deepcopy(records)
    victim = payload["record_ids"]["test"][0]
    next(r for r in tampered if r["id"] == victim)["risk_level"] = "HIGH"
    with pytest.raises(ExperimentError, match="changed since the split"):
        verify_split_dataset(payload, fp, tampered)


def test_run_directories_are_fresh_and_never_inside_checkpoints(tmp_path):
    run = new_run_dir(tmp_path, "risk", "r1")
    assert run.is_dir()
    with pytest.raises(ExperimentError, match="already exists"):
        new_run_dir(tmp_path, "risk", "r1")
    with pytest.raises(ExperimentError, match="deployed checkpoint"):
        new_run_dir(tmp_path / "inlegalbert_risk", "risk", "r2")
    with pytest.raises(ExperimentError, match="Invalid run name"):
        new_run_dir(tmp_path, "risk", "../escape")


def test_train_validate_only_writes_nothing(tmp_path, capsys):
    train = _script("train_inlegalbert")
    out = tmp_path / "runs"
    assert train.main(["--task", "risk", "--data", str(PILOT), "--validate-only", "--output-root", str(out)]) == 2
    assert "include-unreviewed" in capsys.readouterr().err
    assert train.main([
        "--task", "category", "--data", str(PILOT), "--validate-only",
        "--include-unreviewed", "--output-root", str(out),
    ]) == 0
    assert not out.exists()
    assert "leakage check passed" in capsys.readouterr().out


# --------------------------------------------------------------------------- #
# Metrics (scikit-learn)                                                      #
# --------------------------------------------------------------------------- #


def test_macro_f1_ignores_labels_absent_from_the_split():
    pytest.importorskip("sklearn")
    from app.ml.metrics import compute_classification_metrics

    labels = ["A", "B", "C", "D"]
    m = compute_classification_metrics([0, 0, 1, 1], [0, 0, 1, 1], labels, [0.9, 0.8, 0.7, 0.6])
    assert m["macro_f1"] == 1.0
    assert m["macro_f1_all_labels"] == 0.5  # v0.1 behaviour: C and D scored as 0
    assert m["labels_absent_from_split"] == ["C", "D"]
    assert m["accuracy_ci95"][1] == 1.0 and m["accuracy_ci95"][0] < 1.0
    assert m["ece_10_bins"] == pytest.approx(0.25)

    m = compute_classification_metrics([0, 1], [0, 2], labels)
    assert m["macro_f1"] == pytest.approx(1 / 3, abs=1e-4)  # A=1, B=0, C (predicted) = 0
    assert m["labels_never_predicted"] == ["B"]


def test_aggregate_runs_reports_mean_and_spread():
    from app.ml.metrics import aggregate_runs

    agg = aggregate_runs([{"macro_f1": 0.5}, {"macro_f1": 0.7}, {"macro_f1": 0.6}])
    assert agg["n_runs"] == 3
    assert agg["macro_f1"]["mean"] == pytest.approx(0.6)
    assert agg["macro_f1"]["std"] == pytest.approx(0.1)


# --------------------------------------------------------------------------- #
# Baseline (scikit-learn)                                                     #
# --------------------------------------------------------------------------- #


def test_tfidf_baseline_end_to_end(tmp_path):
    pytest.importorskip("sklearn")
    data = _write(tmp_path / "fixture_v02.jsonl", fixture_dataset())
    baseline = _script("baseline_tfidf")
    out = tmp_path / "runs"
    assert baseline.main([
        "--task", "risk", "--data", str(data), "--seeds", "1", "2",
        "--output-root", str(out), "--run-name", "b1",
    ]) == 0
    run = out / "risk" / "b1"
    for seed in (1, 2):
        seed_dir = run / f"seed_{seed}"
        for name in ("metrics.json", "confusion_matrix.csv", "predictions.csv", "classification_report.txt", "report.md"):
            assert (seed_dir / f"test_{name}").exists()
            assert (seed_dir / f"val_{name}").exists()
        metrics = json.loads((seed_dir / "test_metrics.json").read_text())
        assert metrics["dataset"]["sha256"] == _sha(data)
        assert metrics["dataset"]["dataset_version"] == "fixture_v02"
        assert metrics["n_test"] == metrics["n_samples"]
        assert metrics["model"]["C"] in (0.1, 1.0, 10.0)
    summary = json.loads((run / "summary.json").read_text())
    assert summary["test_aggregate"]["n_runs"] == 2
    split = json.loads((run / "split.json").read_text())
    assert split["dataset"]["sha256"] == _sha(data)
    # Re-running into the same run directory is refused.
    assert baseline.main([
        "--task", "risk", "--data", str(data), "--output-root", str(out), "--run-name", "b1",
    ]) == 2


# --------------------------------------------------------------------------- #
# InLegalBERT training + evaluation (PyTorch/Transformers, tiny local model)  #
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def tiny_base_model(tmp_path_factory):
    """A small, randomly initialised BERT encoder standing in for InLegalBERT."""

    torch = pytest.importorskip("torch")
    transformers = pytest.importorskip("transformers")
    pytest.importorskip("sklearn")
    root = tmp_path_factory.mktemp("tiny-bert")
    words = sorted({w for r in fixture_dataset() for w in r["clause_text"].split()})
    vocab = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]", *words]
    (root / "vocab.txt").write_text("\n".join(vocab), encoding="utf-8")
    tok_cls = getattr(transformers, "BertTokenizerFast", None) or transformers.BertTokenizer
    tok_cls(vocab_file=str(root / "vocab.txt"), do_lower_case=True).save_pretrained(str(root))
    config = transformers.BertConfig(
        vocab_size=len(vocab), hidden_size=32, num_hidden_layers=1, num_attention_heads=2,
        intermediate_size=64, max_position_embeddings=64,
    )
    torch.manual_seed(0)
    transformers.BertModel(config).save_pretrained(str(root))
    return root


def test_training_runs_multiple_seeds_and_records_provenance(tmp_path, tiny_base_model):
    data = _write(tmp_path / "fixture_v02.jsonl", fixture_dataset())
    train = _script("train_inlegalbert")
    out = tmp_path / "runs"
    assert train.main([
        "--task", "risk", "--data", str(data), "--model-name", str(tiny_base_model),
        "--seeds", "11", "12", "--epochs", "2", "--patience", "5", "--batch-size", "16",
        "--max-length", "32", "--device", "cpu", "--output-root", str(out), "--run-name", "t1",
    ]) == 0
    run = out / "risk" / "t1"

    # Each epoch saw a different order.
    history = json.loads((run / "seed_11" / "training_history.json").read_text())
    assert len(history) == 2
    assert history[0]["first_train_ids"] != history[1]["first_train_ids"]

    metrics = json.loads((run / "metrics.json").read_text())
    assert metrics["dataset"]["sha256"] == _sha(data)
    assert metrics["dataset"]["dataset_version"] == "fixture_v02"
    assert metrics["selected_seed"] in (11, 12)
    assert metrics["seed_aggregate_test"]["n_runs"] == 2
    assert metrics["n_test"] == metrics["n_samples"]
    assert metrics["split_algorithm"] == "component-iterative-stratification-v1"
    for seed in (11, 12):
        assert (run / f"seed_{seed}" / "test_report.md").exists()
        assert not (run / f"seed_{seed}" / "best").exists()  # only the selected seed is kept
    best = run / "best"
    from app.ml.inference import GateThresholds, checkpoint_fingerprint
    from app.ml.promotion import inspect_run

    assert metrics["checkpoint_id"] == checkpoint_fingerprint(best)
    # A real run passes every promotion check except the quality gate
    # (this fixture's test split is far below the 100-sample minimum).
    plan = inspect_run("risk", run, models_root=tmp_path / "models", data_path=data,
                       thresholds=GateThresholds(), load_check=True)
    assert {c.name for c in plan.failures()} == {"quality_gate"}, [(c.name, c.detail) for c in plan.checks]
    config = json.loads((best / "config.json").read_text())
    assert config["architectures"] == ["BertForSequenceClassification"]
    assert sorted(config["id2label"].values()) == sorted(RISK_LABELS)

    # Evaluate the run, verified against the same dataset, into a new folder.
    evaluate = _script("evaluate_inlegalbert")
    report_dir = tmp_path / "eval"
    assert evaluate.main([
        "--task", "risk", "--data", str(data), "--model-dir", str(best),
        "--device", "cpu", "--max-length", "32", "--output-dir", str(report_dir),
    ]) == 0
    evaluation = json.loads((report_dir / "metrics.json").read_text())
    assert evaluation["n_samples"] == metrics["n_samples"]
    assert evaluation["split_format"] == "jurisscan-split-v2"
    assert evaluation["split_verification_warnings"] == []
    assert evaluation["model"]["checkpoint_id"]
    assert (report_dir / "report.md").exists()

    # A different dataset file is refused.
    changed = _write(tmp_path / "changed.jsonl", fixture_dataset()[:-1])
    assert evaluate.main([
        "--task", "risk", "--data", str(changed), "--model-dir", str(best),
        "--split-file", str(run / "split.json"), "--device", "cpu",
        "--output-dir", str(tmp_path / "eval2"),
    ]) == 2
    # Writing inside a deployed checkpoint folder is refused.
    assert evaluate.main([
        "--task", "risk", "--data", str(data), "--model-dir", str(best), "--device", "cpu",
        "--output-dir", str(tmp_path / "inlegalbert_risk" / "eval"),
    ]) == 2
