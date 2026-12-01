"""Validate and publish an immutable trained-model bundle to GCS."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from pit_feature_store.cloud_publish import PublishConflictError


class ModelRegistryError(ValueError):
    """Raised when a model bundle cannot safely become active."""


class ModelArtifact(BaseModel):
    relative_path: str
    source_path: str
    size_bytes: int = Field(gt=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class ModelReleaseManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contract_version: int = 1
    state: str
    model_name: str
    model_version: int = Field(ge=1)
    run_id: str
    training_run_id: str
    active_variant: str
    created_at_utc: str
    feature_table_version: int = Field(ge=1)
    training_dataset_version: int = Field(ge=1)
    feature_names: list[str] = Field(min_length=1)
    decision_policy: dict[str, Any]
    metrics: dict[str, float]
    artifacts: list[ModelArtifact] = Field(min_length=1)


class ActiveModelCatalog(BaseModel):
    contract_version: int = 1
    model_name: str
    model_version: int = Field(ge=1)
    run_id: str
    training_run_id: str
    active_variant: str
    published_manifest_object: str
    model_object: str
    preprocessing_object: str
    training_dataset_manifest_object: str
    feature_table_version: int = Field(ge=1)
    training_dataset_version: int = Field(ge=1)
    feature_names: list[str] = Field(min_length=1)
    decision_policy: dict[str, Any]
    updated_at_utc: str
    previous_run_id: str | None = None


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_object(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ModelRegistryError(f"required artifact is missing: {path}")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ModelRegistryError(f"expected JSON object: {path}")
    return value


def _artifact(path: Path, relative_path: str) -> ModelArtifact:
    if not path.is_file() or path.stat().st_size == 0:
        raise ModelRegistryError(f"model artifact is missing or empty: {path}")
    return ModelArtifact(
        relative_path=relative_path,
        source_path=str(path),
        size_bytes=path.stat().st_size,
        sha256=_sha256(path),
    )


def prepare_model_release(
    *,
    model_bundle_dir: Path,
    preprocessing_artifact: Path,
    evaluation_report_path: Path,
    reproducibility_manifest_path: Path,
    training_dataset_manifest_path: Path,
    active_variant: str = "raw_plus_pit_mvp",
    target_fpr: str = "0.01",
    release_run_id: str | None = None,
) -> ModelReleaseManifest:
    """Reconcile local lineage and return a publishable model release."""

    model_manifest_path = model_bundle_dir / "model_manifest.json"
    model_manifest = _read_object(model_manifest_path)
    _read_object(preprocessing_artifact)
    evaluation = _read_object(evaluation_report_path)
    _read_object(reproducibility_manifest_path)
    training_dataset_manifest = _read_object(training_dataset_manifest_path)

    variants = model_manifest.get("variants", {})
    if active_variant not in variants:
        raise ModelRegistryError(f"active model variant does not exist: {active_variant}")
    variant = variants[active_variant]
    model_path = model_bundle_dir / variant["model_file"]
    actual_model_sha = _sha256(model_path)
    if actual_model_sha != variant["model_sha256"]:
        raise ModelRegistryError(f"model checksum mismatch: {active_variant}")

    expected_preprocessor_sha = model_manifest["contracts"]["preprocessing_artifact_sha256"]
    if _sha256(preprocessing_artifact) != expected_preprocessor_sha:
        raise ModelRegistryError("preprocessing artifact checksum does not match model manifest")
    if evaluation.get("model_training_run_id") != model_manifest.get("run_id"):
        raise ModelRegistryError("evaluation report was not produced from this model training run")

    validation_metrics = evaluation["results"]["validation"][active_variant]
    try:
        operating_point = validation_metrics["recall_at_fpr"][target_fpr]
    except KeyError as exc:
        raise ModelRegistryError(
            f"evaluation report has no validation Recall@FPR target {target_fpr}"
        ) from exc

    artifacts = [
        _artifact(model_manifest_path, "model_bundle/model_manifest.json"),
        _artifact(model_path, f"model_bundle/{model_path.name}"),
        _artifact(
            model_bundle_dir / variant["feature_importance_file"],
            f"model_bundle/{variant['feature_importance_file']}",
        ),
        _artifact(preprocessing_artifact, "preprocessing/preprocessor.json"),
        _artifact(evaluation_report_path, "evaluation/evaluation_report.json"),
        _artifact(
            reproducibility_manifest_path,
            "lineage/reproducibility_manifest.json",
        ),
    ]
    feature_names = list(variant["feature_names"])
    if len(feature_names) != 55 or len(feature_names) != len(set(feature_names)):
        raise ModelRegistryError("active PIT model must expose 55 unique model features")
    pit_features = [
        name
        for name in feature_names
        if (name.startswith("card_") or name.startswith("card_addr_"))
        and not name.endswith("__missing")
    ]
    pit_fill_values = training_dataset_manifest.get("features", {}).get(
        "pit_train_fill_values", {}
    )
    if set(pit_fill_values) != set(pit_features):
        raise ModelRegistryError(
            "training dataset manifest PIT fill values do not match active model features"
        )
    artifacts.append(
        _artifact(
            training_dataset_manifest_path,
            "training/training_dataset_manifest.json",
        )
    )

    return ModelReleaseManifest(
        state="PUBLISHED",
        model_name="fraud_detection",
        model_version=int(model_manifest["model_bundle_version"]),
        run_id=release_run_id or str(model_manifest["run_id"]),
        training_run_id=str(model_manifest["run_id"]),
        active_variant=active_variant,
        created_at_utc=_now(),
        feature_table_version=1,
        training_dataset_version=int(model_manifest["data_usage"]["training_dataset_version"]),
        feature_names=feature_names,
        decision_policy={
            "metric": "recall_at_fpr",
            "selection_split": "validation",
            "target_fpr": float(target_fpr),
            "score_threshold": float(operating_point["score_threshold"]),
            "observed_fpr": float(operating_point["observed_fpr"]),
            "recall": float(operating_point["recall"]),
        },
        metrics={
            "validation_roc_auc": float(validation_metrics["roc_auc"]),
            "validation_pr_auc": float(validation_metrics["pr_auc_average_precision"]),
            "internal_test_roc_auc": float(
                evaluation["results"]["internal_test"][active_variant]["roc_auc"]
            ),
            "internal_test_pr_auc": float(
                evaluation["results"]["internal_test"][active_variant][
                    "pr_auc_average_precision"
                ]
            ),
        },
        artifacts=artifacts,
    )


def publish_model_release(
    release: ModelReleaseManifest,
    *,
    bucket_name: str,
    storage_prefix: str = "published",
) -> dict[str, Any]:
    """Upload immutable artifacts and atomically select the active model."""

    from google.api_core.exceptions import NotFound, PreconditionFailed
    from google.cloud import storage

    client = storage.Client()
    bucket = client.bucket(bucket_name)
    prefix = storage_prefix.strip("/")
    run_prefix = (
        f"{prefix}/models/{release.model_name}/v{release.model_version}/runs/{release.run_id}"
    )
    catalog_object = f"{prefix}/catalog/models/{release.model_name}/active.json"
    published_object = f"{run_prefix}/manifests/PUBLISHED.json"

    catalog_blob = bucket.blob(catalog_object)
    previous_catalog: dict[str, Any] | None = None
    expected_generation = 0
    try:
        previous_catalog = json.loads(catalog_blob.download_as_text().lstrip("\ufeff"))
        catalog_blob.reload()
        expected_generation = int(catalog_blob.generation)
        if previous_catalog.get("run_id") == release.run_id:
            return {
                "status": "ALREADY_PUBLISHED",
                "run_id": release.run_id,
                "catalog_generation": expected_generation,
            }
    except NotFound:
        previous_catalog = None

    for artifact in release.artifacts:
        target = bucket.blob(f"{run_prefix}/artifacts/{artifact.relative_path}")
        target.metadata = {"sha256": artifact.sha256}
        try:
            target.upload_from_filename(
                artifact.source_path,
                if_generation_match=0,
                checksum="md5",
            )
        except PreconditionFailed as exc:
            raise PublishConflictError(
                f"immutable model artifact already exists: {target.name}"
            ) from exc

    published_blob = bucket.blob(published_object)
    try:
        published_blob.upload_from_string(
            release.model_dump_json(indent=2) + "\n",
            content_type="application/json",
            if_generation_match=0,
        )
    except PreconditionFailed as exc:
        raise PublishConflictError(
            f"immutable model manifest already exists: {published_object}"
        ) from exc

    model_relative = next(
        item.relative_path
        for item in release.artifacts
        if item.relative_path.endswith(".cbm")
    )
    catalog = ActiveModelCatalog(
        model_name=release.model_name,
        model_version=release.model_version,
        run_id=release.run_id,
        training_run_id=release.training_run_id,
        active_variant=release.active_variant,
        published_manifest_object=published_object,
        model_object=f"{run_prefix}/artifacts/{model_relative}",
        preprocessing_object=f"{run_prefix}/artifacts/preprocessing/preprocessor.json",
        training_dataset_manifest_object=(
            f"{run_prefix}/artifacts/training/training_dataset_manifest.json"
        ),
        feature_table_version=release.feature_table_version,
        training_dataset_version=release.training_dataset_version,
        feature_names=release.feature_names,
        decision_policy=release.decision_policy,
        updated_at_utc=_now(),
        previous_run_id=(None if previous_catalog is None else previous_catalog.get("run_id")),
    )
    try:
        catalog_blob.upload_from_string(
            catalog.model_dump_json(indent=2) + "\n",
            content_type="application/json",
            if_generation_match=expected_generation,
        )
    except PreconditionFailed as exc:
        raise PublishConflictError("active model catalog changed during publish") from exc
    catalog_blob.reload()
    return {
        "status": "PUBLISHED",
        "run_id": release.run_id,
        "active_variant": release.active_variant,
        "catalog_object": catalog_object,
        "catalog_generation": int(catalog_blob.generation),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Publish an approved model bundle to GCS")
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--storage-prefix", default="published")
    parser.add_argument("--model-bundle-dir", type=Path, default=Path("models/fraud_detection/v1"))
    parser.add_argument(
        "--preprocessing-artifact",
        type=Path,
        default=Path("artifacts/preprocessing/v1/preprocessor.json"),
    )
    parser.add_argument(
        "--evaluation-report",
        type=Path,
        default=Path("reports/generated/model_evaluation/v1/evaluation_report.json"),
    )
    parser.add_argument(
        "--reproducibility-manifest",
        type=Path,
        default=Path("reports/generated/milestone_seven/v1/reproducibility_manifest.json"),
    )
    parser.add_argument(
        "--training-dataset-manifest",
        type=Path,
        default=Path(
            "data/training/model_dataset/v1/manifests/"
            "training_20261111T163043_401e6d53.json"
        ),
    )
    parser.add_argument("--release-run-id")
    parser.add_argument("--active-variant", default="raw_plus_pit_mvp")
    parser.add_argument("--target-fpr", default="0.01")
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args(argv)

    release = prepare_model_release(
        model_bundle_dir=args.model_bundle_dir,
        preprocessing_artifact=args.preprocessing_artifact,
        evaluation_report_path=args.evaluation_report,
        reproducibility_manifest_path=args.reproducibility_manifest,
        training_dataset_manifest_path=args.training_dataset_manifest,
        active_variant=args.active_variant,
        target_fpr=args.target_fpr,
        release_run_id=args.release_run_id,
    )
    if args.validate_only:
        print(release.model_dump_json(indent=2))
        return 0
    result = publish_model_release(
        release,
        bucket_name=args.bucket,
        storage_prefix=args.storage_prefix,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
