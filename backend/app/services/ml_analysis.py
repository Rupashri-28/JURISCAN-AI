"""Combine InLegalBERT clause predictions with the rule-based baseline.

The rule engine (``app.services.analysis``) always runs first and remains the
sole input to the risk score. This module adds, on top of it:

* per-clause ML metadata (predicted category and risk level, the model's own
  confidence and full probability distribution, and how the prediction relates
  to what the rules found), and
* ``source="ML"`` findings for clauses that an *approved* risk classifier rates
  MEDIUM/HIGH with sufficient confidence but that no rule flagged.

ML findings are always marked for manual review and never change the risk
score, so the rule baseline stays reproducible and comparable on its own.
The model gives no reason for a prediction; the finding text says so rather
than inventing one.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.config import settings
from app.ml.inference import (
    STATUS_APPROVED,
    GateThresholds,
    MlRunResult,
    run_clause_inference,
)
from app.services.analysis import (
    MODEL_NAME,
    SEVERITY_ORDER,
    AnalysisResult,
    _detection_text,
    _is_heading_like,
)
from app.services.segmentation import Segment

ML_ENGINE_SUFFIX = "+inlegalbert"
ML_RULE_CODE_PREFIX = "ML_RISK_"
ML_FLAGGED_LEVELS = ("MEDIUM", "HIGH")

RELATION_AGREES = "AGREES"
RELATION_ML_HIGHER = "ML_HIGHER"
RELATION_ML_LOWER = "ML_LOWER"
RELATION_ML_ONLY = "ML_ONLY"  # model flags risk, no rule fired
RELATION_NEITHER = "NEITHER"  # model rates LOW, no rule fired


@dataclass(slots=True)
class MlFindingDraft:
    segment_index: int
    rule_code: str
    severity: str
    title: str
    description: str
    recommendation: str
    confidence: float


@dataclass(slots=True)
class MlIntegration:
    run: MlRunResult
    findings: list[MlFindingDraft] = field(default_factory=list)
    clause_predictions: dict[int, dict] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    @property
    def applied(self) -> bool:
        return any(task.applied for task in self.run.tasks.values())

    @property
    def model_name(self) -> str:
        return f"{MODEL_NAME}{ML_ENGINE_SUFFIX}" if self.applied else MODEL_NAME

    def metadata(self) -> dict:
        payload = self.run.metadata()
        payload["ml_finding_count"] = len(self.findings)
        payload["risk_score_source"] = "RULE"
        return payload

    def apply_to_summary(self, summary: str) -> str:
        if self.applied:
            summary = summary.replace(
                "no machine-learning model was used.",
                "the risk score uses no machine-learning model.",
            )
        if self.notes:
            summary = f"{summary}\n\n" + " ".join(self.notes)
        return summary


def _relation(rule_level: str | None, ml_level: str) -> str:
    if rule_level is None:
        return RELATION_ML_ONLY if ml_level in ML_FLAGGED_LEVELS else RELATION_NEITHER
    # Rules use a 4-level scale; the model's top level is HIGH. Treat
    # CRITICAL as HIGH for the comparison.
    rule_rank = min(SEVERITY_ORDER.get(rule_level, 0), SEVERITY_ORDER["HIGH"])
    ml_rank = SEVERITY_ORDER.get(ml_level, 0)
    if ml_rank == rule_rank:
        return RELATION_AGREES
    return RELATION_ML_HIGHER if ml_rank > rule_rank else RELATION_ML_LOWER


def _metrics_phrase(test_metrics: dict | None) -> str:
    if not test_metrics:
        return "no recorded test metrics"
    macro = test_metrics.get("macro_f1")
    n_test = test_metrics.get("n_test", test_metrics.get("n_samples"))
    return f"recorded test macro-F1 {macro} on {n_test} held-out clause(s)"


def _ml_finding(index: int, label: str, confidence: float, run_meta) -> MlFindingDraft:
    checkpoint = run_meta.checkpoint
    return MlFindingDraft(
        segment_index=index,
        rule_code=f"{ML_RULE_CODE_PREFIX}{label}",
        severity=label,
        title=f"ML-flagged {label.lower()} risk (InLegalBERT)",
        description=(
            f"The fine-tuned InLegalBERT risk classifier (checkpoint "
            f"{checkpoint.checkpoint_id}, {_metrics_phrase(checkpoint.test_metrics)}) "
            f"rated this clause {label} with {confidence:.0%} confidence. No rule in "
            f"the rule-based baseline matched it. The model does not state a reason; "
            f"this is a statistical signal, not a legal assessment."
        ),
        recommendation=(
            "Have a legal professional read this clause to confirm or dismiss the "
            "model's rating before relying on it."
        ),
        confidence=confidence,
    )


def integrate(
    segments: list[Segment],
    rule_result: AnalysisResult,
    run: MlRunResult,
    *,
    inference_indexes: list[int],
) -> MlIntegration:
    """Merge ``run`` (predictions aligned with ``inference_indexes``)."""

    integration = MlIntegration(run=run)
    min_confidence = run.min_confidence

    for task_name, task in run.tasks.items():
        if not task.ran:
            continue
        for position, prediction in enumerate(task.predictions):
            if prediction is None:
                continue
            index = inference_indexes[position]
            accepted = prediction.confidence >= min_confidence
            entry = {
                "label": prediction.label,
                "confidence": prediction.confidence,
                "scores": prediction.scores,
                "accepted": accepted,
                "applied": task.applied and accepted,
                "checkpoint_id": task.checkpoint.checkpoint_id,
                "gate_status": task.checkpoint.status,
            }
            if task_name == "risk":
                rule_level = rule_result.risk_level_by_index.get(index)
                entry["rule_risk_level"] = rule_level
                entry["relation_to_rules"] = _relation(rule_level, prediction.label)
                if (
                    task.applied
                    and accepted
                    and rule_level is None
                    and prediction.label in ML_FLAGGED_LEVELS
                ):
                    integration.findings.append(
                        _ml_finding(index, prediction.label, prediction.confidence, task)
                    )
            elif task_name == "category":
                entry["rule_clause_type"] = rule_result.clause_type_by_index.get(index)
            integration.clause_predictions.setdefault(index, {})[task_name] = entry

    integration.notes = _notes(run, integration, rule_result)
    return integration


def _notes(run: MlRunResult, integration: MlIntegration, rule_result: AnalysisResult) -> list[str]:
    if run.mode == "off" or not run.tasks:
        return []
    notes: list[str] = []
    risk = run.task("risk")
    category = run.task("category")

    if run.mode == "shadow":
        ran = [name for name, task in run.tasks.items() if task.ran]
        if ran:
            notes.append(
                "InLegalBERT ran in shadow mode ("
                + ", ".join(ran)
                + "); its predictions were recorded for evaluation only and did "
                "not change any finding or the risk score."
            )
        else:
            notes.append("InLegalBERT shadow mode was enabled but no classifier ran.")
        return notes

    if risk is not None and risk.applied:
        flagged = [
            entry["risk"]
            for entry in integration.clause_predictions.values()
            if "risk" in entry and entry["risk"].get("rule_risk_level")
        ]
        agrees = sum(1 for entry in flagged if entry["relation_to_rules"] == RELATION_AGREES)
        notes.append(
            f"InLegalBERT risk classifier added {len(integration.findings)} "
            f"ML finding(s) on clause(s) no rule flagged; these are marked for "
            f"manual review and are excluded from the risk score. On the "
            f"{len(flagged)} rule-flagged clause(s) its rating matched the rules "
            f"{agrees} time(s)."
        )
    elif risk is not None:
        notes.append(_not_applied_note("risk", risk))

    if category is not None and category.applied:
        notes.append(
            "InLegalBERT clause categories are shown as contextual metadata."
        )
    elif category is not None:
        notes.append(_not_applied_note("category", category))
    return notes


def _not_applied_note(name: str, task) -> str:
    checkpoint = task.checkpoint
    if task.error:
        reason = task.error
    elif checkpoint.status == STATUS_APPROVED:
        reason = "no clauses were eligible"
    else:
        reason = f"checkpoint {checkpoint.status.lower()}: " + " ".join(checkpoint.reasons)
    return f"InLegalBERT {name} classifier not applied ({reason.rstrip('.')})."


def run_ml_analysis(segments: list[Segment], rule_result: AnalysisResult) -> MlIntegration:
    """Run the configured ML tasks over the substantive clauses of a document."""

    inference_indexes = [
        index
        for index, segment in enumerate(segments)
        if not _is_heading_like(_detection_text(segment))
    ]
    texts = [_detection_text(segments[index]) for index in inference_indexes]
    run = run_clause_inference(
        texts,
        mode=settings.ml_analysis_mode,
        models_root=settings.models_dir,
        thresholds=GateThresholds(
            min_test_samples=settings.ml_gate_min_test_samples,
            min_macro_f1=settings.ml_gate_min_macro_f1,
            require_all_labels_predicted=settings.ml_gate_require_all_labels_predicted,
        ),
        min_confidence=settings.ml_min_confidence,
        device=settings.ml_device,
        batch_size=settings.ml_batch_size,
        max_length=settings.ml_max_length,
        num_threads=settings.ml_num_threads,
    )
    return integrate(segments, rule_result, run, inference_indexes=inference_indexes)


__all__ = [
    "ML_ENGINE_SUFFIX",
    "ML_RULE_CODE_PREFIX",
    "MlFindingDraft",
    "MlIntegration",
    "integrate",
    "run_ml_analysis",
]
