import hashlib
import json

import pytest

from pit_feature_store.cloud_publish import (
    ManifestState,
    OutputFile,
    PartitionCatalog,
    PartitionReference,
    RunManifest,
    RunValidation,
    StoredText,
)
from pit_feature_store.model_registry import ActiveModelCatalog, ModelArtifact, ModelReleaseManifest
from pit_feature_store.serving_resolver import ServingResolutionError, resolve_scoring_inputs


class MemoryStore:
    def __init__(self) -> None:
        self.objects: dict[str, StoredText] = {}
        self.generation = 0

    def put(self, path: str, value: object) -> None:
        self.generation += 1
        text = value.model_dump_json() if hasattr(value, "model_dump_json") else json.dumps(value)
        self.objects[path] = StoredText(text, self.generation)

    def read_text(self, path: str) -> StoredText:
        return self.objects[path]


def _feature_names() -> list[str]:
    raw = [f"raw_{index}" for index in range(15)]
    primary = [f"card_addr_feature_{index}" for index in range(10)]
    secondary = [f"card_feature_{index}" for index in range(10)]
    pit = primary + secondary
    return raw + pit + [f"{name}__missing" for name in pit]


def _store() -> MemoryStore:
    store = MemoryStore()
    names = _feature_names()
    release = ModelReleaseManifest(
        state="PUBLISHED",
        model_name="fraud_detection",
        model_version=1,
        run_id="model-run",
        training_run_id="training-run",
        active_variant="raw_plus_pit_mvp",
        created_at_utc="2026-01-01T00:00:00+00:00",
        feature_table_version=1,
        training_dataset_version=1,
        feature_names=names,
        decision_policy={"score_threshold": 0.9},
        metrics={"internal_test_roc_auc": 0.8},
        artifacts=[
            ModelArtifact(
                relative_path="model.cbm",
                source_path="model.cbm",
                size_bytes=1,
                sha256=hashlib.sha256(b"x").hexdigest(),
            ),
            ModelArtifact(
                relative_path="preprocessing/preprocessor.json",
                source_path="preprocessor.json",
                size_bytes=1,
                sha256=hashlib.sha256(b"p").hexdigest(),
            ),
            ModelArtifact(
                relative_path="training/training_dataset_manifest.json",
                source_path="training.json",
                size_bytes=1,
                sha256=hashlib.sha256(b"t").hexdigest(),
            ),
        ],
    )
    store.put("models/run/manifests/PUBLISHED.json", release)
    store.put(
        "catalog/models/fraud_detection/active.json",
        ActiveModelCatalog(
            model_name="fraud_detection",
            model_version=1,
            run_id="model-run",
            training_run_id="training-run",
            active_variant="raw_plus_pit_mvp",
            published_manifest_object="published/models/run/manifests/PUBLISHED.json",
            model_object="published/models/run/artifacts/model.cbm",
            preprocessing_object="published/models/run/artifacts/preprocessing/preprocessor.json",
            training_dataset_manifest_object=(
                "published/models/run/artifacts/training/training_dataset_manifest.json"
            ),
            feature_table_version=1,
            training_dataset_version=1,
            feature_names=names,
            decision_policy={"score_threshold": 0.9},
            updated_at_utc="2026-01-01T00:00:00+00:00",
        ),
    )
    validation = RunValidation(
        row_count=2,
        unique_key_count=2,
        schema_columns=["TransactionID", *_feature_names()[15:35]],
        files=[
            OutputFile(
                relative_path="part.parquet",
                size_bytes=1,
                sha256=hashlib.sha256(b"x").hexdigest(),
            )
        ],
        semantic_fingerprint="rows=2;xor=1",
    )
    manifest = RunManifest(
        dataset="transaction_features",
        data_version=1,
        run_id="feature-run",
        state=ManifestState.PUBLISHED,
        run_prefix="datasets/transaction_features/v1/runs/feature-run",
        created_at_utc="2026-01-01T00:00:00+00:00",
        validation=validation,
    )
    store.put("feature-run/PUBLISHED.json", manifest)
    store.put(
        "catalog/transaction_features/v1/partitions.json",
        PartitionCatalog(
            dataset="transaction_features",
            data_version=1,
            partitions={
                "2017-01-10": PartitionReference(
                    run_id="feature-run",
                    published_manifest_path="feature-run/PUBLISHED.json",
                    data_prefix="datasets/features/observation_date=2017-01-10",
                )
            },
            updated_at_utc="2026-01-01T00:00:00+00:00",
            update_reason="test",
        ),
    )
    return store


def test_resolves_active_model_and_published_partition() -> None:
    plan = resolve_scoring_inputs(_store(), observation_dates=["2017-01-10"])
    assert plan.model.run_id == "model-run"
    assert len(plan.raw_feature_names) == 15
    assert len(plan.pit_feature_names) == 20
    assert len(plan.missing_indicator_names) == 20
    assert plan.partitions[0].feature_run_id == "feature-run"


def test_accepts_utf8_bom_from_powershell_generated_catalog() -> None:
    store = _store()
    path = "catalog/models/fraud_detection/active.json"
    active = store.objects[path]
    store.objects[path] = StoredText("\ufeff" + active.text, active.generation)
    plan = resolve_scoring_inputs(store, observation_dates=["2017-01-10"])
    assert plan.model.run_id == "model-run"


def test_rejects_date_that_is_not_active_in_feature_catalog() -> None:
    with pytest.raises(ServingResolutionError, match="no partition"):
        resolve_scoring_inputs(_store(), observation_dates=["2017-01-11"])


def test_rejects_non_published_feature_manifest() -> None:
    store = _store()
    manifest = RunManifest.model_validate_json(store.read_text("feature-run/PUBLISHED.json").text)
    failed = manifest.model_copy(update={"state": ManifestState.FAILED, "validation": None})
    store.put("feature-run/PUBLISHED.json", failed)
    with pytest.raises(ServingResolutionError, match="does not resolve to a PUBLISHED run"):
        resolve_scoring_inputs(store, observation_dates=["2017-01-10"])


def test_rejects_feature_schema_missing_a_model_pit_column() -> None:
    store = _store()
    manifest = RunManifest.model_validate_json(store.read_text("feature-run/PUBLISHED.json").text)
    validation = manifest.validation.model_copy(
        update={"schema_columns": manifest.validation.schema_columns[:-1]}
    )
    store.put("feature-run/PUBLISHED.json", manifest.model_copy(update={"validation": validation}))
    with pytest.raises(ServingResolutionError, match="missing model PIT columns"):
        resolve_scoring_inputs(store, observation_dates=["2017-01-10"])


def test_rejects_model_catalog_and_manifest_disagreement() -> None:
    store = _store()
    catalog = ActiveModelCatalog.model_validate_json(
        store.read_text("catalog/models/fraud_detection/active.json").text
    )
    store.put(
        "catalog/models/fraud_detection/active.json",
        catalog.model_copy(update={"run_id": "different-model-run"}),
    )
    with pytest.raises(ServingResolutionError, match="disagree"):
        resolve_scoring_inputs(store, observation_dates=["2017-01-10"])


def test_rejects_model_object_outside_published_run() -> None:
    store = _store()
    catalog = ActiveModelCatalog.model_validate_json(
        store.read_text("catalog/models/fraud_detection/active.json").text
    )
    store.put(
        "catalog/models/fraud_detection/active.json",
        catalog.model_copy(update={"model_object": "published/unapproved/model.cbm"}),
    )
    with pytest.raises(ServingResolutionError, match="outside the published model run"):
        resolve_scoring_inputs(store, observation_dates=["2017-01-10"])
