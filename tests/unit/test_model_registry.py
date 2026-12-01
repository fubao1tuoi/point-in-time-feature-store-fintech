import json
from pathlib import Path

import pytest

from pit_feature_store.model_registry import ModelRegistryError, prepare_model_release


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def _fixture(tmp_path: Path) -> dict[str, Path]:
    bundle = tmp_path / "models"
    bundle.mkdir()
    model = bundle / "pit.cbm"
    model.write_bytes(b"approved-model")
    importance = bundle / "importance.csv"
    importance.write_text("feature,importance\na,1\n", encoding="utf-8")
    preprocessor = tmp_path / "preprocessor.json"
    _write_json(preprocessor, {"version": 1})
    import hashlib

    def sha(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    _write_json(
        bundle / "model_manifest.json",
        {
            "run_id": "models_test",
            "model_bundle_version": 1,
            "data_usage": {"training_dataset_version": 1},
            "contracts": {"preprocessing_artifact_sha256": sha(preprocessor)},
            "variants": {
                "raw_plus_pit_mvp": {
                    "model_file": model.name,
                    "model_sha256": sha(model),
                    "feature_importance_file": importance.name,
                    "feature_names": [f"f{i}" for i in range(55)],
                }
            },
        },
    )
    evaluation = tmp_path / "evaluation.json"
    metric = {
        "roc_auc": 0.8,
        "pr_auc_average_precision": 0.3,
        "recall_at_fpr": {
            "0.01": {"score_threshold": 0.9, "observed_fpr": 0.009, "recall": 0.2}
        },
    }
    _write_json(
        evaluation,
        {
            "model_training_run_id": "models_test",
            "results": {
                "validation": {"raw_plus_pit_mvp": metric},
                "internal_test": {"raw_plus_pit_mvp": metric},
            },
        },
    )
    reproducibility = tmp_path / "repro.json"
    _write_json(reproducibility, {"manifest_version": 1})
    training = tmp_path / "training.json"
    _write_json(training, {"features": {"pit_train_fill_values": {}}})
    return {
        "bundle": bundle,
        "preprocessor": preprocessor,
        "evaluation": evaluation,
        "reproducibility": reproducibility,
        "model": model,
        "training": training,
    }


def test_prepares_a_55_feature_release_with_validation_threshold(tmp_path: Path) -> None:
    paths = _fixture(tmp_path)
    release = prepare_model_release(
        model_bundle_dir=paths["bundle"],
        preprocessing_artifact=paths["preprocessor"],
        evaluation_report_path=paths["evaluation"],
        reproducibility_manifest_path=paths["reproducibility"],
        training_dataset_manifest_path=paths["training"],
    )
    assert release.run_id == "models_test"
    assert len(release.feature_names) == 55
    assert release.decision_policy["score_threshold"] == 0.9
    assert len(release.artifacts) == 7


def test_rejects_changed_model_bytes(tmp_path: Path) -> None:
    paths = _fixture(tmp_path)
    paths["model"].write_bytes(b"tampered")
    with pytest.raises(ModelRegistryError, match="model checksum mismatch"):
        prepare_model_release(
            model_bundle_dir=paths["bundle"],
            preprocessing_artifact=paths["preprocessor"],
            evaluation_report_path=paths["evaluation"],
            reproducibility_manifest_path=paths["reproducibility"],
            training_dataset_manifest_path=paths["training"],
        )


def test_rejects_evaluation_from_another_training_run(tmp_path: Path) -> None:
    paths = _fixture(tmp_path)
    content = json.loads(paths["evaluation"].read_text(encoding="utf-8"))
    content["model_training_run_id"] = "different_run"
    _write_json(paths["evaluation"], content)
    with pytest.raises(ModelRegistryError, match="not produced from this model"):
        prepare_model_release(
            model_bundle_dir=paths["bundle"],
            preprocessing_artifact=paths["preprocessor"],
            evaluation_report_path=paths["evaluation"],
            reproducibility_manifest_path=paths["reproducibility"],
            training_dataset_manifest_path=paths["training"],
        )
