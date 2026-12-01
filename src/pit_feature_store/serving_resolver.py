"""Resolve only active, validated model and PIT feature inputs for scoring."""

from __future__ import annotations

import argparse
import json
from datetime import date
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from pit_feature_store.cloud_publish import (
    GCSObjectStore,
    ManifestState,
    PartitionCatalog,
    RunManifest,
    StoredText,
)
from pit_feature_store.model_registry import ActiveModelCatalog, ModelReleaseManifest


class ServingResolutionError(ValueError):
    """Raised when active serving inputs are missing or incompatible."""


class ReadableObjectStore(Protocol):
    def read_text(self, path: str) -> StoredText: ...


class ResolvedFeaturePartition(BaseModel):
    observation_date: str
    feature_run_id: str
    data_prefix: str
    published_manifest_path: str
    row_count: int = Field(gt=0)
    semantic_fingerprint: str


class ScoringResolutionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contract_version: int = 1
    model_catalog_generation: int
    feature_catalog_generation: int
    model: ActiveModelCatalog
    model_path: str
    preprocessing_path: str
    training_dataset_manifest_path: str
    raw_feature_names: list[str]
    pit_feature_names: list[str]
    missing_indicator_names: list[str]
    partitions: list[ResolvedFeaturePartition] = Field(min_length=1)


def _json_text(value: str) -> str:
    """Accept UTF-8 JSON with or without the BOM sometimes written by PowerShell."""

    return value.lstrip("\ufeff")


def _relative_to_store(path: str, storage_prefix: str) -> str:
    """Accept catalog paths with or without the configured GCS prefix."""

    clean = path.lstrip("/")
    prefix = storage_prefix.strip("/")
    if prefix and clean.startswith(f"{prefix}/"):
        return clean[len(prefix) + 1 :]
    return clean


def _feature_groups(feature_names: list[str]) -> tuple[list[str], list[str], list[str]]:
    missing = [name for name in feature_names if name.endswith("__missing")]
    pit = [
        name
        for name in feature_names
        if (name.startswith("card_") or name.startswith("card_addr_"))
        and not name.endswith("__missing")
    ]
    raw = [name for name in feature_names if name not in set(pit + missing)]
    if (len(raw), len(pit), len(missing)) != (15, 20, 20):
        raise ServingResolutionError(
            "active model feature contract must resolve to 15 raw, 20 PIT and "
            f"20 missing-indicator columns; got raw={len(raw)}, pit={len(pit)}, "
            f"missing={len(missing)}"
        )
    expected_missing = {f"{name}__missing" for name in pit}
    if set(missing) != expected_missing:
        raise ServingResolutionError("PIT missing indicators do not align with PIT feature names")
    return raw, pit, missing


def resolve_scoring_inputs(
    store: ReadableObjectStore,
    *,
    observation_dates: list[str],
    storage_prefix: str = "published",
) -> ScoringResolutionPlan:
    """Build one immutable model/feature input plan for a scoring execution."""

    if not observation_dates or len(observation_dates) != len(set(observation_dates)):
        raise ServingResolutionError("observation_dates must be non-empty and unique")
    try:
        normalized_dates = sorted(
            date.fromisoformat(value).isoformat() for value in observation_dates
        )
    except ValueError as exc:
        raise ServingResolutionError("observation_dates must use YYYY-MM-DD") from exc

    model_catalog_object = store.read_text("catalog/models/fraud_detection/active.json")
    model_catalog = ActiveModelCatalog.model_validate_json(_json_text(model_catalog_object.text))
    model_manifest_path = _relative_to_store(
        model_catalog.published_manifest_object, storage_prefix
    )
    model_manifest = ModelReleaseManifest.model_validate_json(
        _json_text(store.read_text(model_manifest_path).text)
    )
    if model_manifest.state != "PUBLISHED":
        raise ServingResolutionError("active model catalog does not resolve to PUBLISHED state")
    if (
        model_manifest.run_id != model_catalog.run_id
        or model_manifest.model_version != model_catalog.model_version
        or model_manifest.active_variant != model_catalog.active_variant
        or model_manifest.feature_names != model_catalog.feature_names
    ):
        raise ServingResolutionError("active model catalog and published manifest disagree")
    run_root = model_manifest_path.removesuffix("/manifests/PUBLISHED.json")
    model_object = _relative_to_store(model_catalog.model_object, storage_prefix)
    preprocessing_object = _relative_to_store(
        model_catalog.preprocessing_object, storage_prefix
    )
    training_manifest_object = _relative_to_store(
        model_catalog.training_dataset_manifest_object, storage_prefix
    )
    if not model_object.startswith(f"{run_root}/artifacts/") or not model_object.endswith(
        ".cbm"
    ):
        raise ServingResolutionError("active model object is outside the published model run")
    if preprocessing_object != f"{run_root}/artifacts/preprocessing/preprocessor.json":
        raise ServingResolutionError(
            "active preprocessing object is outside the published model run"
        )
    if training_manifest_object != (
        f"{run_root}/artifacts/training/training_dataset_manifest.json"
    ):
        raise ServingResolutionError(
            "active training manifest object is outside the published model run"
        )
    artifact_paths = {item.relative_path for item in model_manifest.artifacts}
    if (
        model_object.removeprefix(f"{run_root}/artifacts/") not in artifact_paths
        or "preprocessing/preprocessor.json" not in artifact_paths
        or "training/training_dataset_manifest.json" not in artifact_paths
    ):
        raise ServingResolutionError("active catalog references artifacts absent from manifest")

    raw_features, pit_features, missing_indicators = _feature_groups(
        model_catalog.feature_names
    )
    feature_catalog_object = store.read_text(
        f"catalog/transaction_features/v{model_catalog.feature_table_version}/partitions.json"
    )
    feature_catalog = PartitionCatalog.model_validate_json(
        _json_text(feature_catalog_object.text)
    )
    if (
        feature_catalog.dataset != "transaction_features"
        or feature_catalog.data_version != model_catalog.feature_table_version
    ):
        raise ServingResolutionError("feature catalog version is incompatible with active model")

    resolved: list[ResolvedFeaturePartition] = []
    for observation_date in normalized_dates:
        reference = feature_catalog.partitions.get(observation_date)
        if reference is None:
            raise ServingResolutionError(
                f"active feature catalog has no partition for {observation_date}"
            )
        manifest_path = _relative_to_store(reference.published_manifest_path, storage_prefix)
        manifest = RunManifest.model_validate_json(
            _json_text(store.read_text(manifest_path).text)
        )
        if manifest.state != ManifestState.PUBLISHED or manifest.run_id != reference.run_id:
            raise ServingResolutionError(
                f"feature partition {observation_date} does not resolve to a PUBLISHED run"
            )
        if manifest.data_version != model_catalog.feature_table_version:
            raise ServingResolutionError(
                f"feature partition {observation_date} uses version {manifest.data_version}, "
                f"but model requires {model_catalog.feature_table_version}"
            )
        if manifest.validation is None:
            raise ServingResolutionError(
                f"feature partition {observation_date} has no validation evidence"
            )
        missing_columns = sorted(set(pit_features) - set(manifest.validation.schema_columns))
        if missing_columns:
            raise ServingResolutionError(
                f"feature partition {observation_date} is missing model PIT columns: "
                f"{missing_columns}"
            )
        resolved.append(
            ResolvedFeaturePartition(
                observation_date=observation_date,
                feature_run_id=reference.run_id,
                data_prefix=_relative_to_store(reference.data_prefix, storage_prefix),
                published_manifest_path=manifest_path,
                row_count=manifest.validation.row_count,
                semantic_fingerprint=manifest.validation.semantic_fingerprint,
            )
        )

    return ScoringResolutionPlan(
        model_catalog_generation=model_catalog_object.generation,
        feature_catalog_generation=feature_catalog_object.generation,
        model=model_catalog,
        model_path=model_object,
        preprocessing_path=preprocessing_object,
        training_dataset_manifest_path=training_manifest_object,
        raw_feature_names=raw_features,
        pit_feature_names=pit_features,
        missing_indicator_names=missing_indicators,
        partitions=resolved,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Resolve active model and feature inputs")
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--storage-prefix", default="published")
    parser.add_argument("--observation-date", action="append", required=True)
    args = parser.parse_args(argv)
    store = GCSObjectStore(args.bucket, args.storage_prefix)
    plan = resolve_scoring_inputs(
        store,
        observation_dates=args.observation_date,
        storage_prefix=args.storage_prefix,
    )
    print(json.dumps(plan.model_dump(mode="json"), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
