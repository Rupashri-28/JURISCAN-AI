"""Checkpoint promotion and rollback (scripts/promote_checkpoint.py, app/ml/promotion.py).

Runs and deployed checkpoints here are fixtures built in a temporary folder:
config/label files plus placeholder weight bytes, and metrics.json files whose
figures are fixture values chosen to pass or fail the gate. They describe no
real model. The repository's models/ folder is never touched (a test checks).
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

import pytest

from app.ml import promotion as promo
from app.ml.inference import STATUS_APPROVED, GateThresholds, checkpoint_fingerprint, evaluate_checkpoint
from app.ml.labels import RISK_LABELS
from app.ml.experiment import make_split
from app.ml.splits import dataset_fingerprint
from tests.test_ml_dataset_pipeline import _write, fixture_dataset

REPO = Path(__file__).resolve().parents[2]
GATE = GateThresholds()  # the application's default thresholds


def _script():
    spec = importlib.util.spec_from_file_location("promote_script", REPO / "scripts" / "promote_checkpoint.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _classifier_files(best: Path, labels, *, weights: bytes = b"weights-v1") -> None:
    best.mkdir(parents=True, exist_ok=True)
    (best / "config.json").write_text(json.dumps({
        "architectures": ["BertForSequenceClassification"],
        "model_type": "bert",
        "id2label": {str(i): l for i, l in enumerate(labels)},
        "label2id": {l: i for i, l in enumerate(labels)},
    }))
    (best / "model.safetensors").write_bytes(weights)
    (best / "vocab.txt").write_text("[PAD]\n[UNK]\n[CLS]\n[SEP]\n")
    (best / "label_map.json").write_text(json.dumps({
        "task": "risk", "labels": list(labels), "label2id": {l: i for i, l in enumerate(labels)},
    }))


@pytest.fixture
def env(tmp_path):
    """A dataset, a deployed (legacy) checkpoint and an eligible run."""

    data = _write(tmp_path / "data.jsonl", fixture_dataset())
    records = [json.loads(line) for line in data.read_text().splitlines()]
    fingerprint = dataset_fingerprint(data, records)
    _, split = make_split(records, fingerprint, seed=1)

    models = tmp_path / "models"
    deployed = models / "inlegalbert_risk"
    _classifier_files(deployed / "best", RISK_LABELS, weights=b"legacy-weights")
    (deployed / "metrics.json").write_text(json.dumps({"macro_f1": 0.49, "n_test": 14}))

    run = models / "experiments" / "risk" / "run-1"
    _classifier_files(run / "best", RISK_LABELS, weights=b"candidate-weights")
    (run / "split.json").write_text(json.dumps(split))
    metrics = {
        "task": "risk",
        "split_name": "test",
        "labels": list(RISK_LABELS),
        "macro_f1": 0.9,
        "accuracy": 0.9,
        "n_test": 150,
        "n_samples": 150,
        "labels_present": list(RISK_LABELS),
        "labels_predicted": list(RISK_LABELS),
        "selected_seed": 42,
        "include_unreviewed": False,
        "data_selection": {"include_unreviewed": False},
        "dataset": fingerprint,
        "checkpoint_id": checkpoint_fingerprint(run / "best"),
    }
    (run / "metrics.json").write_text(json.dumps(metrics))
    return {"data": data, "models": models, "deployed": deployed, "run": run, "metrics": metrics}


def _plan(env, **kwargs):
    kwargs.setdefault("load_check", False)
    return promo.inspect_run(
        "risk", env["run"], models_root=env["models"], data_path=env["data"], thresholds=GATE, **kwargs
    )


def _set_metrics(env, **changes):
    metrics = {**env["metrics"], **changes}
    (env["run"] / "metrics.json").write_text(json.dumps(metrics))


# --------------------------------------------------------------------------- #
# Checks                                                                      #
# --------------------------------------------------------------------------- #


def test_eligible_run_passes_every_check(env):
    plan = _plan(env)
    assert plan.ok, [(c.name, c.detail) for c in plan.failures()]
    assert {c.name for c in plan.checks} >= {
        "run_layout", "run_location", "metrics_scope", "metrics_complete", "reviewed_labels_only",
        "labels", "checkpoint_identity", "dataset_hash_recorded", "dataset_file_matches",
        "quality_gate", "not_already_deployed",
    }


def _mutate_unreviewed(env):
    _set_metrics(env, include_unreviewed=True, data_selection={"include_unreviewed": True})


def _mutate_labels(env):
    _classifier_files(env["run"] / "best", ["LABEL_0", "LABEL_1", "LABEL_2"], weights=b"candidate-weights")


def _mutate_weights(env):
    (env["run"] / "best" / "model.safetensors").write_bytes(b"tampered-after-evaluation")


def _mutate_gate(env):
    _set_metrics(env, macro_f1=0.5)


def _mutate_never_predicts_high(env):
    _set_metrics(env, labels_predicted=["LOW", "MEDIUM"])


def _mutate_task(env):
    _set_metrics(env, task="category")


def _mutate_split_missing(env):
    (env["run"] / "split.json").unlink()


def _mutate_dataset_hash(env):
    _set_metrics(env, dataset={**env["metrics"]["dataset"], "sha256": "0" * 64})


def _mutate_unfinished(env):
    metrics = dict(env["metrics"])
    metrics.pop("selected_seed")
    (env["run"] / "metrics.json").write_text(json.dumps(metrics))


@pytest.mark.parametrize(
    "mutate,failed",
    [
        (_mutate_unreviewed, "reviewed_labels_only"),
        (_mutate_labels, "labels"),
        (_mutate_weights, "checkpoint_identity"),
        (_mutate_gate, "quality_gate"),
        (_mutate_never_predicts_high, "quality_gate"),
        (_mutate_task, "metrics_scope"),
        (_mutate_split_missing, "run_layout"),
        (_mutate_dataset_hash, "dataset_hash_recorded"),
        (_mutate_unfinished, "metrics_complete"),
    ],
)
def test_each_failed_check_blocks_promotion(env, mutate, failed):
    mutate(env)
    plan = _plan(env)
    assert not plan.ok
    assert failed in {c.name for c in plan.failures()}
    before = promo.tree_hashes(env["deployed"])
    with pytest.raises(promo.PromotionError, match="Refusing to promote"):
        promo.promote(plan)
    assert promo.tree_hashes(env["deployed"]) == before
    assert not (env["models"] / promo.BACKUP_DIRNAME).exists()


def test_wrong_or_edited_dataset_file_is_refused(env, tmp_path):
    other = _write(tmp_path / "other.jsonl", fixture_dataset()[:-1])
    plan = promo.inspect_run("risk", env["run"], models_root=env["models"], data_path=other,
                             thresholds=GATE, load_check=False)
    assert "dataset_file_matches" in {c.name for c in plan.failures()}


def test_run_inside_deployed_folder_is_refused(env):
    plan = promo.inspect_run("risk", env["deployed"], models_root=env["models"], data_path=env["data"],
                             thresholds=GATE, load_check=False)
    assert "run_location" in {c.name for c in plan.failures()} or "run_layout" in {c.name for c in plan.failures()}


def test_baseline_must_be_beaten_on_the_same_split(env, tmp_path):
    baseline = tmp_path / "baseline"
    baseline.mkdir()
    (baseline / "split.json").write_text((env["run"] / "split.json").read_text())

    def with_mean(mean):
        (baseline / "summary.json").write_text(json.dumps({"test_aggregate": {"macro_f1": {"mean": mean}}}))
        return {c.name: c.ok for c in _plan(env, baseline_run=baseline).checks}["beats_baseline"]

    assert with_mean(0.5) is True
    assert with_mean(0.95) is False
    split = json.loads((baseline / "split.json").read_text())
    split["record_ids"]["test"] = split["record_ids"]["test"][1:]
    (baseline / "split.json").write_text(json.dumps(split))
    assert with_mean(0.5) is False


def test_load_check_rejects_unloadable_weights(env):
    plan = _plan(env, load_check=True)
    check = {c.name: c for c in plan.checks}["load_check"]
    assert check.ok is False  # placeholder bytes are not a loadable model


def test_load_check_accepts_a_real_classifier(env):
    torch = pytest.importorskip("torch")
    transformers = pytest.importorskip("transformers")
    best = env["run"] / "best"
    vocab = best / "vocab.txt"
    vocab.write_text("[PAD]\n[UNK]\n[CLS]\n[SEP]\n[MASK]\nagreement\nparty\n")
    tok_cls = getattr(transformers, "BertTokenizerFast", None) or transformers.BertTokenizer
    tok_cls(vocab_file=str(vocab)).save_pretrained(str(best))
    config = transformers.BertConfig(
        vocab_size=7, hidden_size=16, num_hidden_layers=1, num_attention_heads=2, intermediate_size=32,
        num_labels=3, id2label=dict(enumerate(RISK_LABELS)), label2id={l: i for i, l in enumerate(RISK_LABELS)},
    )
    torch.manual_seed(0)
    (best / "model.safetensors").unlink()
    transformers.BertForSequenceClassification(config).save_pretrained(str(best))
    _set_metrics(env, checkpoint_id=checkpoint_fingerprint(best))
    plan = _plan(env, load_check=True)
    assert plan.ok, [(c.name, c.detail) for c in plan.failures()]


# --------------------------------------------------------------------------- #
# Promote / rollback                                                          #
# --------------------------------------------------------------------------- #


def test_promote_backs_up_then_replaces_and_app_gate_accepts(env):
    original = promo.tree_hashes(env["deployed"])
    candidate = promo.tree_hashes(env["run"] / "best")
    record = promo.promote(_plan(env), note="fixture")

    deployed = env["deployed"]
    assert promo.tree_hashes(deployed / "best") == candidate
    assert json.loads((deployed / "metrics.json").read_text())["checkpoint_id"] == record["checkpoint_id"]
    assert json.loads((deployed / "promotion.json").read_text())["backup_id"] == record["backup_id"]

    manifest = promo.verify_backup(env["models"], "risk", record["backup_id"])
    assert manifest["files"] == original
    assert manifest["reason"] == "pre-promotion"
    assert promo.read_history(env["models"], "risk")[-1]["action"] == "promote"
    assert evaluate_checkpoint("risk", env["models"], GATE).status == STATUS_APPROVED
    # The run itself is untouched and no staging/aside folders are left.
    assert promo.tree_hashes(env["run"] / "best") == candidate
    assert not [p for p in env["models"].iterdir() if p.name.startswith(".")]


def test_promoting_the_deployed_checkpoint_again_is_refused(env):
    promo.promote(_plan(env))
    plan = _plan(env)
    assert "not_already_deployed" in {c.name for c in plan.failures()}


def test_rollback_restores_and_can_be_undone(env):
    original = promo.tree_hashes(env["deployed"])
    record = promo.promote(_plan(env))
    promoted = promo.tree_hashes(env["deployed"])

    entry = promo.rollback(env["models"], "risk")
    assert entry["restored_backup_id"] == record["backup_id"]
    assert promo.tree_hashes(env["deployed"]) == original
    assert promo.verify_backup(env["models"], "risk", entry["backup_id"])["files"] == promoted

    promo.rollback(env["models"], "risk")  # undo the rollback
    assert promo.tree_hashes(env["deployed"]) == promoted
    assert [h["action"] for h in promo.read_history(env["models"], "risk")] == ["promote", "rollback", "rollback"]
    assert len(promo.list_backups(env["models"], "risk")) == 3  # nothing deleted


def test_first_promotion_without_deployed_checkpoint_and_its_rollback(env):
    import shutil

    shutil.rmtree(env["deployed"])
    record = promo.promote(_plan(env))
    assert promo.verify_backup(env["models"], "risk", record["backup_id"])["empty"] is True
    promo.rollback(env["models"], "risk")
    assert not env["deployed"].exists()


def test_corrupted_backup_is_not_restored(env):
    record = promo.promote(_plan(env))
    backup = env["models"] / promo.BACKUP_DIRNAME / "risk" / record["backup_id"] / "checkpoint"
    (backup / "metrics.json").write_text("{}")
    before = promo.tree_hashes(env["deployed"])
    with pytest.raises(promo.PromotionError, match="integrity"):
        promo.rollback(env["models"], "risk")
    assert promo.tree_hashes(env["deployed"]) == before


def test_failed_swap_keeps_the_previous_checkpoint(env, monkeypatch):
    original = promo.tree_hashes(env["deployed"])
    real_replace = os.replace
    calls = {"n": 0}

    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] == 2:  # moving the staged candidate into place
            raise PermissionError("file in use")
        return real_replace(src, dst)

    monkeypatch.setattr(promo.os, "replace", flaky)
    with pytest.raises(promo.PromotionError, match="still in place"):
        promo.promote(_plan(env))
    assert promo.tree_hashes(env["deployed"]) == original
    assert promo.list_backups(env["models"], "risk")  # backup was taken first
    assert promo.read_history(env["models"], "risk") == []
    assert not [p for p in env["models"].iterdir() if p.name.startswith(".")]


def test_concurrent_operation_is_blocked_by_lock(env):
    plan = _plan(env)
    lock = env["models"] / promo.BACKUP_DIRNAME / "risk" / ".lock"
    lock.parent.mkdir(parents=True)
    lock.write_text("{}")
    with pytest.raises(promo.PromotionError, match="holds"):
        promo.promote(plan)


def test_deployed_change_after_checks_is_detected(env):
    plan = _plan(env)
    (env["deployed"] / "best" / "config.json").write_text(
        (env["deployed"] / "best" / "config.json").read_text() + " "
    )
    with pytest.raises(promo.PromotionError, match="changed since the checks"):
        promo.promote(plan)


# --------------------------------------------------------------------------- #
# CLI                                                                         #
# --------------------------------------------------------------------------- #


def _cli(env, *extra):
    return _script().main([
        "promote", "--task", "risk", "--run", str(env["run"]), "--data", str(env["data"]),
        "--models-root", str(env["models"]), "--skip-load-check", *extra,
    ])


def test_cli_is_a_dry_run_without_confirm(env, capsys):
    before = promo.tree_hashes(env["models"])
    assert _cli(env) == 0
    assert "Dry run only" in capsys.readouterr().out
    assert promo.tree_hashes(env["models"]) == before


def test_cli_promote_rollback_and_history(env, capsys):
    script = _script()
    original = promo.tree_hashes(env["deployed"])
    assert _cli(env, "--confirm") == 0
    assert "Backup of the previous state" in capsys.readouterr().out
    root = ["--task", "risk", "--models-root", str(env["models"])]
    assert script.main(["rollback", *root]) == 0  # dry run
    assert promo.tree_hashes(env["deployed"]) != original
    assert script.main(["rollback", *root, "--confirm"]) == 0
    assert promo.tree_hashes(env["deployed"]) == original
    assert script.main(["history", *root]) == 0
    out = capsys.readouterr().out
    assert "promote" in out and "rollback" in out


def test_cli_can_only_tighten_the_gate(env):
    assert _cli(env, "--min-macro-f1", "0.95") == 1
    _set_metrics(env, macro_f1=0.65)
    assert _cli(env, "--min-macro-f1", "0.5") == 1  # app minimum 0.70 still applies


def test_cli_refuses_ineligible_run_with_confirm(env):
    _mutate_gate(env)
    before = promo.tree_hashes(env["models"])
    assert _cli(env, "--confirm") == 1
    assert promo.tree_hashes(env["models"]) == before


def test_repository_models_untouched_by_history_command():
    models = REPO / "models"
    if not models.exists():
        pytest.skip("no models folder")
    before = sorted(p.name for p in models.iterdir())
    assert _script().main(["history", "--task", "risk"]) == 0
    assert sorted(p.name for p in models.iterdir()) == before
