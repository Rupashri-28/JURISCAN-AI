"""InLegalBERT inference, quality gate and pipeline integration.

Three layers are covered:

1. The checkpoint gate (pure file inspection, no ML extras needed).
2. Real PyTorch inference through ``TaskPredictor`` / ``run_clause_inference``
   on small, locally built ``BertForSequenceClassification`` checkpoints
   (skipped when torch/transformers are not installed). Their metrics files
   are test fixtures that exist only to drive the gate; they describe nothing
   about any real model.
3. End-to-end upload -> analysis -> API -> PDF report with ML switched on,
   proving rule findings, the risk score and encryption are unchanged.

Tests marked ``real_checkpoint`` run the repository's actual fine-tuned
InLegalBERT checkpoints under ``models/`` when they exist locally (they are
git-ignored and absent in CI).
"""

from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path

import pytest

from app.config import settings
from app.ml import inference
from app.ml.inference import (
    STATUS_APPROVED,
    STATUS_INVALID,
    STATUS_MISSING,
    STATUS_REJECTED,
    GateThresholds,
    evaluate_checkpoint,
    run_clause_inference,
)
from app.ml.labels import CLAUSE_CATEGORIES, RISK_LABELS
from app.services.analysis import MODEL_NAME, analyze_segments
from app.services.ml_analysis import integrate, run_ml_analysis
from app.services.legal_normalization import normalize_segments
from app.services.segmentation import segment_clauses

REPO_MODELS = Path(__file__).resolve().parents[2] / "models"

CONTRACT = """1. Indemnity
The Supplier shall indemnify, defend and hold harmless the Customer against any and all losses, claims and damages of whatsoever nature.

2. Termination
The Customer may terminate this Agreement for convenience at any time on seven (7) days written notice.

3. Payment Terms
Payment shall be due within one hundred and twenty (120) days of a valid invoice.

4. Confidentiality
Each party shall keep the other party's Confidential Information confidential using reasonable care.

5. Records
The Supplier shall keep accurate records of the services and retain them for the term of this Agreement.
"""

# Fixture-only quality figures that satisfy the default gate.
PASSING_METRICS = {
    "accuracy": 0.9,
    "macro_f1": 0.9,
    "weighted_f1": 0.9,
    "n_test": 150,
}

VOCAB_WORDS = (
    "the supplier customer shall indemnify defend and hold harmless against any all "
    "losses claims damages of whatsoever nature may terminate this agreement for "
    "convenience at time on seven days written notice payment be due within one "
    "hundred twenty a valid invoice each party keep other confidential information "
    "using reasonable care records services retain them term"
).split()


@pytest.fixture(autouse=True)
def _reset_ml_cache():
    inference.clear_predictor_cache()
    yield
    inference.clear_predictor_cache()


# --------------------------------------------------------------------------- #
# Fixture builders                                                            #
# --------------------------------------------------------------------------- #


def _write_config_only(root: Path, task: str, config: dict, metrics: dict | None = None) -> Path:
    best = root / f"inlegalbert_{task}" / "best"
    best.mkdir(parents=True, exist_ok=True)
    (best / "config.json").write_text(json.dumps(config), encoding="utf-8")
    (best / "model.safetensors").write_bytes(b"placeholder")
    if metrics is not None:
        (best.parent / "metrics.json").write_text(json.dumps(metrics), encoding="utf-8")
    return best


def _classifier_config(labels) -> dict:
    return {
        "architectures": ["BertForSequenceClassification"],
        "model_type": "bert",
        "id2label": {str(i): label for i, label in enumerate(labels)},
        "label2id": {label: i for i, label in enumerate(labels)},
    }


def _metrics(labels, **overrides) -> dict:
    payload = {
        **PASSING_METRICS,
        "labels_present": list(labels),
        "labels_predicted": list(labels),
    }
    payload.update(overrides)
    return payload


def _build_classifier(
    root: Path,
    task: str,
    labels,
    *,
    bias=None,
    seed: int = 0,
    metrics: dict | None = None,
) -> Path:
    """Save a tiny but real BertForSequenceClassification checkpoint."""

    torch = pytest.importorskip("torch")
    transformers = pytest.importorskip("transformers")

    best = root / f"inlegalbert_{task}" / "best"
    best.mkdir(parents=True, exist_ok=True)
    vocab = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]", *sorted(set(VOCAB_WORDS))]
    vocab_file = best / "vocab.txt"
    vocab_file.write_text("\n".join(vocab), encoding="utf-8")
    tokenizer_cls = getattr(transformers, "BertTokenizerFast", None) or transformers.BertTokenizer
    tokenizer = tokenizer_cls(vocab_file=str(vocab_file), do_lower_case=True)
    tokenizer.save_pretrained(str(best))

    config = transformers.BertConfig(
        vocab_size=len(vocab),
        hidden_size=32,
        num_hidden_layers=2,
        num_attention_heads=2,
        intermediate_size=64,
        max_position_embeddings=128,
        num_labels=len(labels),
        id2label={i: label for i, label in enumerate(labels)},
        label2id={label: i for i, label in enumerate(labels)},
    )
    torch.manual_seed(seed)
    model = transformers.BertForSequenceClassification(config)
    if bias is not None:
        with torch.no_grad():
            model.classifier.weight.zero_()
            model.classifier.bias.copy_(torch.tensor(bias, dtype=torch.float32))
    model.save_pretrained(str(best))
    (best / "label_map.json").write_text(
        json.dumps(
            {
                "task": task,
                "model_name": "law-ai/InLegalBERT",
                "labels": list(labels),
                "label2id": {label: i for i, label in enumerate(labels)},
            }
        ),
        encoding="utf-8",
    )
    if metrics is not None:
        (best.parent / "metrics.json").write_text(json.dumps(metrics), encoding="utf-8")
    return best


# --------------------------------------------------------------------------- #
# 1. Quality gate                                                             #
# --------------------------------------------------------------------------- #


def test_gate_reports_missing_checkpoint(tmp_path):
    status = evaluate_checkpoint("risk", tmp_path)
    assert status.status == STATUS_MISSING


def test_gate_refuses_base_pretrained_language_model(tmp_path):
    # Same shape as the published law-ai/InLegalBERT config.json.
    _write_config_only(
        tmp_path,
        "risk",
        {"architectures": ["BertForPreTraining"], "model_type": "bert"},
        metrics=_metrics(RISK_LABELS),
    )
    status = evaluate_checkpoint("risk", tmp_path)
    assert status.status == STATUS_INVALID
    assert "base pretrained language model" in " ".join(status.reasons)


def test_gate_refuses_classifier_with_unknown_labels(tmp_path):
    _write_config_only(
        tmp_path,
        "risk",
        _classifier_config(["LABEL_0", "LABEL_1", "LABEL_2"]),
        metrics=_metrics(RISK_LABELS),
    )
    status = evaluate_checkpoint("risk", tmp_path)
    assert status.status == STATUS_INVALID
    assert "label" in " ".join(status.reasons).lower()


def test_gate_rejects_unevaluated_classifier(tmp_path):
    _write_config_only(tmp_path, "risk", _classifier_config(RISK_LABELS))
    status = evaluate_checkpoint("risk", tmp_path)
    assert status.status == STATUS_REJECTED
    assert status.test_metrics is None
    assert "never been evaluated" in " ".join(status.reasons)


def test_gate_rejects_weak_metrics_with_every_reason(tmp_path):
    _write_config_only(
        tmp_path,
        "risk",
        _classifier_config(RISK_LABELS),
        metrics=_metrics(
            RISK_LABELS,
            macro_f1=0.49,
            n_test=14,
            labels_predicted=["LOW", "MEDIUM"],
        ),
    )
    status = evaluate_checkpoint("risk", tmp_path)
    reasons = " ".join(status.reasons)
    assert status.status == STATUS_REJECTED
    assert "14 samples" in reasons
    assert "0.49" in reasons
    assert "HIGH" in reasons
    # Metrics are copied verbatim, never recomputed.
    assert status.test_metrics["macro_f1"] == 0.49


def test_gate_approves_classifier_meeting_thresholds(tmp_path):
    _write_config_only(
        tmp_path, "category", _classifier_config(CLAUSE_CATEGORIES), metrics=_metrics(CLAUSE_CATEGORIES)
    )
    status = evaluate_checkpoint("category", tmp_path)
    assert status.status == STATUS_APPROVED, status.reasons
    assert status.checkpoint_id


def test_gate_thresholds_are_configurable(tmp_path):
    _write_config_only(
        tmp_path,
        "risk",
        _classifier_config(RISK_LABELS),
        metrics=_metrics(RISK_LABELS, macro_f1=0.75),
    )
    strict = GateThresholds(min_macro_f1=0.8)
    assert evaluate_checkpoint("risk", tmp_path, strict).status == STATUS_REJECTED
    assert evaluate_checkpoint("risk", tmp_path).status == STATUS_APPROVED


def test_on_mode_never_loads_a_rejected_checkpoint(tmp_path, monkeypatch):
    _write_config_only(
        tmp_path, "risk", _classifier_config(RISK_LABELS), metrics=_metrics(RISK_LABELS, macro_f1=0.1)
    )

    def boom(*args, **kwargs):  # pragma: no cover - must not be called
        raise AssertionError("rejected checkpoint was loaded")

    monkeypatch.setattr(inference, "get_predictor", boom)
    result = run_clause_inference(["Some clause."], mode="on", models_root=tmp_path, tasks=("risk",))
    run = result.task("risk")
    assert run.checkpoint.status == STATUS_REJECTED
    assert run.ran is False and run.applied is False


def test_off_mode_does_nothing(tmp_path):
    result = run_clause_inference(["x"], mode="off", models_root=tmp_path)
    assert result.tasks == {}
    assert result.metadata()["mode"] == "off"


# --------------------------------------------------------------------------- #
# 2. Real inference                                                           #
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def random_risk_model(tmp_path_factory):
    root = tmp_path_factory.mktemp("random-risk")
    _build_classifier(root, "risk", RISK_LABELS, seed=7, metrics=_metrics(RISK_LABELS))
    return root


def test_predictor_returns_softmax_distribution_over_head_labels(random_risk_model):
    from app.ml.predictor import load_predictor

    predictor = load_predictor("risk", models_root=random_risk_model, device="cpu")
    assert predictor.labels == list(RISK_LABELS)
    predictions = predictor.predict(["The supplier shall indemnify the customer.", "Payment due."])
    assert len(predictions) == 2
    for prediction in predictions:
        assert set(prediction.scores) == set(RISK_LABELS)
        assert sum(prediction.scores.values()) == pytest.approx(1.0, abs=1e-4)
        assert prediction.label == max(prediction.scores, key=prediction.scores.get)
        assert prediction.confidence == pytest.approx(prediction.scores[prediction.label])


def test_length_sorted_batching_preserves_order_and_values(random_risk_model):
    from app.ml.predictor import load_predictor

    predictor = load_predictor("risk", models_root=random_risk_model, device="cpu")
    texts = [
        "the supplier shall indemnify defend and hold harmless the customer against all losses claims and damages",
        "payment",
        "each party shall keep the other party confidential information",
        "notice",
        "the customer may terminate this agreement for convenience at any time",
    ]
    one_by_one = predictor.predict(texts, batch_size=1)
    batched = predictor.predict(texts, batch_size=3)
    for single, batch in zip(one_by_one, batched):
        assert single.label == batch.label
        for label in RISK_LABELS:
            assert single.scores[label] == pytest.approx(batch.scores[label], abs=1e-4)
    assert predictor.predict([]) == []


def test_predictor_is_cached_and_reloaded_when_checkpoint_changes(tmp_path):
    _build_classifier(tmp_path, "risk", RISK_LABELS, seed=1, metrics=_metrics(RISK_LABELS))
    first = evaluate_checkpoint("risk", tmp_path)
    a = inference.get_predictor(first)
    b = inference.get_predictor(evaluate_checkpoint("risk", tmp_path))
    assert a is b
    assert inference.cached_tasks() == ["risk"]

    # Replace the checkpoint: the fingerprint changes, so new weights load.
    _build_classifier(tmp_path, "risk", list(reversed(RISK_LABELS)), seed=2, metrics=_metrics(RISK_LABELS))
    second = evaluate_checkpoint("risk", tmp_path)
    assert second.checkpoint_id != first.checkpoint_id
    c = inference.get_predictor(second)
    assert c is not a
    assert c.labels == list(reversed(RISK_LABELS))


def test_on_mode_runs_and_applies_approved_checkpoint(random_risk_model):
    texts = ["The supplier shall indemnify the customer.", "Payment shall be due within days."]
    result = run_clause_inference(
        texts, mode="on", models_root=random_risk_model, min_confidence=0.0, tasks=("risk",)
    )
    run = result.task("risk")
    assert run.checkpoint.status == STATUS_APPROVED
    assert run.ran and run.applied
    assert len(run.predictions) == len(texts)
    assert result.device == "cpu"


def test_shadow_mode_runs_rejected_checkpoint_without_applying(tmp_path):
    _build_classifier(
        tmp_path, "risk", RISK_LABELS, metrics=_metrics(RISK_LABELS, macro_f1=0.2)
    )
    result = run_clause_inference(["clause"], mode="shadow", models_root=tmp_path, tasks=("risk",))
    run = result.task("risk")
    assert run.checkpoint.status == STATUS_REJECTED
    assert run.ran is True
    assert run.applied is False


def test_inference_failure_is_contained(random_risk_model, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("out of memory")

    monkeypatch.setattr(inference, "get_predictor", broken)
    result = run_clause_inference(["x"], mode="on", models_root=random_risk_model, tasks=("risk",))
    run = result.task("risk")
    assert run.ran is False and run.applied is False
    assert "RuntimeError" in run.error


def test_missing_ml_extras_are_reported_not_raised(random_risk_model, monkeypatch):
    monkeypatch.setattr(inference, "ml_dependencies_available", lambda: False)
    result = run_clause_inference(["x"], mode="on", models_root=random_risk_model, tasks=("risk",))
    assert "not installed" in result.task("risk").error


# --------------------------------------------------------------------------- #
# Merge logic                                                                 #
# --------------------------------------------------------------------------- #


def _segments(text=CONTRACT):
    return normalize_segments(segment_clauses(text))


@pytest.fixture(scope="module")
def high_risk_model(tmp_path_factory):
    """A real checkpoint whose head always outputs HIGH (~98%)."""

    root = tmp_path_factory.mktemp("high-risk")
    _build_classifier(root, "risk", RISK_LABELS, bias=[0.0, 0.0, 5.0], metrics=_metrics(RISK_LABELS))
    return root


def test_ml_findings_only_on_clauses_no_rule_flagged(high_risk_model, monkeypatch):
    monkeypatch.setattr(settings, "ml_analysis_mode", "on")
    monkeypatch.setattr(settings, "models_dir", high_risk_model)
    segments = _segments()
    rules = analyze_segments(segments)
    ml = run_ml_analysis(segments, rules)

    rule_indexes = set(rules.risk_level_by_index)
    ml_indexes = {finding.segment_index for finding in ml.findings}
    assert ml_indexes, "the HIGH-biased model should flag unflagged clauses"
    assert not (ml_indexes & rule_indexes)
    for finding in ml.findings:
        assert finding.severity == "HIGH"
        assert finding.rule_code == "ML_RISK_HIGH"
        assert finding.confidence == pytest.approx(
            ml.clause_predictions[finding.segment_index]["risk"]["confidence"]
        )
        assert "does not state a reason" in finding.description

    for index in rule_indexes:
        entry = ml.clause_predictions[index]["risk"]
        assert entry["rule_risk_level"] == rules.risk_level_by_index[index]
        assert entry["relation_to_rules"] in {"AGREES", "ML_HIGHER", "ML_LOWER"}
    assert ml.model_name == f"{MODEL_NAME}+inlegalbert"
    assert ml.metadata()["risk_score_source"] == "RULE"


def test_low_confidence_predictions_are_recorded_but_not_applied(high_risk_model):
    segments = _segments()
    rules = analyze_segments(segments)
    run = run_clause_inference(
        [s.normalized_text or s.text for s in segments],
        mode="on",
        models_root=high_risk_model,
        min_confidence=0.999,
        tasks=("risk",),
    )
    ml = integrate(segments, rules, run, inference_indexes=list(range(len(segments))))
    assert ml.findings == []
    assert all(entry["risk"]["accepted"] is False for entry in ml.clause_predictions.values())


def test_category_predictions_are_metadata_only(tmp_path, monkeypatch):
    bias = [0.0] * len(CLAUSE_CATEGORIES)
    bias[CLAUSE_CATEGORIES.index("CONFIDENTIALITY")] = 8.0
    _build_classifier(tmp_path, "category", CLAUSE_CATEGORIES, bias=bias, metrics=_metrics(CLAUSE_CATEGORIES))
    monkeypatch.setattr(settings, "ml_analysis_mode", "on")
    monkeypatch.setattr(settings, "models_dir", tmp_path)
    segments = _segments()
    rules = analyze_segments(segments)
    ml = run_ml_analysis(segments, rules)
    assert ml.findings == []
    entries = [entry["category"] for entry in ml.clause_predictions.values()]
    assert entries and all(entry["label"] == "CONFIDENTIALITY" for entry in entries)
    assert all("rule_clause_type" in entry for entry in entries)
    assert ml.run.task("risk").checkpoint.status == STATUS_MISSING


# --------------------------------------------------------------------------- #
# 3. End-to-end pipeline                                                      #
# --------------------------------------------------------------------------- #


def _upload(client, content: str, filename: str):
    return client.post(
        "/api/documents",
        files={"file": (filename, content.encode("utf-8"), "text/plain")},
    )


def test_pipeline_merges_ml_findings_and_keeps_rule_baseline(client, high_risk_model, monkeypatch):
    from pypdf import PdfReader
    from sqlalchemy import select

    from app.core.database import SessionLocal
    from app.models import Document
    from app.services.document_crypto import is_encrypted_text

    # Baseline: ML off.
    monkeypatch.setattr(settings, "ml_analysis_mode", "off")
    baseline = _upload(client, CONTRACT, "baseline.txt")
    assert baseline.status_code == 201, baseline.text
    baseline_analysis = baseline.json()["analysis"]

    # Same clauses (trailing newline only changes the hash), ML on.
    monkeypatch.setattr(settings, "ml_analysis_mode", "on")
    monkeypatch.setattr(settings, "models_dir", high_risk_model)
    resp = _upload(client, CONTRACT + "\n", "with-ml.txt")
    assert resp.status_code == 201, resp.text
    body = resp.json()
    analysis = body["analysis"]

    assert analysis["model_name"] == f"{MODEL_NAME}+inlegalbert"
    # Rule baseline is untouched: same score, same rule findings.
    assert analysis["risk_score"] == baseline_analysis["risk_score"]
    rule_findings = [f for f in analysis["findings"] if f["source"] == "RULE"]
    assert sorted((f["rule_code"], f["clause_number"]) for f in rule_findings) == sorted(
        (f["rule_code"], f["clause_number"]) for f in baseline_analysis["findings"]
    )
    assert all(f["model_confidence"] is None for f in rule_findings)

    ml_findings = [f for f in analysis["findings"] if f["source"] == "ML"]
    assert ml_findings
    rule_clauses = {f["clause_number"] for f in rule_findings}
    for finding in ml_findings:
        assert finding["clause_number"] not in rule_clauses
        assert finding["requires_review"] is True
        assert "Machine-learning prediction" in finding["review_reason"]
        assert 0.0 < finding["model_confidence"] <= 1.0
        assert finding["citation"] is None

    meta = analysis["ml_metadata"]
    assert meta["mode"] == "on"
    assert meta["tasks"]["risk"]["status"] == STATUS_APPROVED
    assert meta["tasks"]["risk"]["applied"] is True
    assert meta["tasks"]["category"]["status"] == STATUS_MISSING
    assert meta["ml_finding_count"] == len(ml_findings)
    assert "InLegalBERT risk classifier added" in analysis["summary"]
    assert "InLegalBERT category classifier not applied" in analysis["summary"]

    clauses_with_ml = [c for c in body["clauses"] if c["ml_predictions"]]
    assert clauses_with_ml
    assert all("risk" in c["ml_predictions"] for c in clauses_with_ml)

    # Encryption at rest is unaffected.
    with SessionLocal() as db:
        document = db.scalar(select(Document).where(Document.id == body["id"]))
        assert is_encrypted_text(document.text_content)
        assert "hold harmless" not in document.text_content

    # The PDF report labels each finding's source.
    report = client.get(f"/api/documents/{body['id']}/report")
    assert report.status_code == 200
    text = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(report.content)).pages)
    normalized = " ".join(text.split())
    assert "InLegalBERT machine-learning prediction" in normalized
    assert "rule-based baseline, rule" in normalized


def test_pipeline_with_ml_off_records_off_metadata(client, monkeypatch):
    monkeypatch.setattr(settings, "ml_analysis_mode", "off")
    body = _upload(client, CONTRACT, "off.txt").json()
    analysis = body["analysis"]
    assert analysis["model_name"] == MODEL_NAME
    assert analysis["ml_metadata"]["mode"] == "off"
    assert all(f["source"] == "RULE" for f in analysis["findings"])
    assert all(c["ml_predictions"] is None for c in body["clauses"])


# --------------------------------------------------------------------------- #
# Repository checkpoints (local only)                                         #
# --------------------------------------------------------------------------- #

real_checkpoint = pytest.mark.skipif(
    not (REPO_MODELS / "inlegalbert_risk" / "best" / "config.json").exists(),
    reason="Fine-tuned InLegalBERT checkpoints are not present (git-ignored).",
)


@real_checkpoint
def test_repository_checkpoints_fail_the_quality_gate():
    for task in ("risk", "category"):
        status = evaluate_checkpoint(task, REPO_MODELS)
        if status.status == STATUS_MISSING:
            continue
        # They are genuine classifiers (not the base encoder) ...
        assert status.is_classifier, status.reasons
        # ... trained on the 100-record synthetic pilot, which is not enough.
        assert status.status == STATUS_REJECTED, status.reasons


@real_checkpoint
def test_repository_checkpoints_run_in_shadow_mode_on_real_clauses(client, monkeypatch):
    pytest.importorskip("torch")
    monkeypatch.setattr(settings, "ml_analysis_mode", "shadow")
    monkeypatch.setattr(settings, "models_dir", REPO_MODELS)
    body = _upload(client, CONTRACT, "shadow.txt").json()
    analysis = body["analysis"]
    assert analysis["model_name"] == MODEL_NAME
    assert all(f["source"] == "RULE" for f in analysis["findings"])
    assert "shadow mode" in analysis["summary"]
    risk_meta = analysis["ml_metadata"]["tasks"]["risk"]
    assert risk_meta["ran"] is True and risk_meta["applied"] is False
    for clause in body["clauses"]:
        prediction = (clause["ml_predictions"] or {}).get("risk")
        if prediction is None:
            continue
        assert prediction["label"] in RISK_LABELS
        assert prediction["applied"] is False
        assert sum(prediction["scores"].values()) == pytest.approx(1.0, abs=1e-3)
