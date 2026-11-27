"""Cloud-safe immutable run manifests and optimistic catalog publication."""

from __future__ import annotations

import argparse
import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, Field, model_validator


class PublishConflictError(RuntimeError):
    """Raised when an immutable object exists or a catalog generation changed."""


class PublishContractError(ValueError):
    """Raised when a manifest cannot safely become visible to consumers."""


class ManifestState(StrEnum):
    STAGING = "STAGING"
    PUBLISHED = "PUBLISHED"
    FAILED = "FAILED"


class OutputFile(BaseModel):
    relative_path: str
    size_bytes: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class RunValidation(BaseModel):
    row_count: int = Field(gt=0)
    unique_key_count: int = Field(gt=0)
    schema_columns: list[str] = Field(min_length=1)
    files: list[OutputFile] = Field(min_length=1)
    semantic_fingerprint: str

    @model_validator(mode="after")
    def validate_grain(self) -> RunValidation:
        if self.row_count != self.unique_key_count:
            raise ValueError("row_count must equal unique_key_count before publish")
        if len(self.schema_columns) != len(set(self.schema_columns)):
            raise ValueError("schema_columns must be unique")
        if len({item.relative_path for item in self.files}) != len(self.files):
            raise ValueError("output file paths must be unique")
        return self


class RunManifest(BaseModel):
    contract_version: int = 1
    dataset: str
    data_version: int = Field(ge=1)
    run_id: str
    state: ManifestState
    run_prefix: str
    processing_date: str | None = None
    created_at_utc: str
    message: str | None = None
    validation: RunValidation | None = None

    @model_validator(mode="after")
    def validate_state(self) -> RunManifest:
        if self.state == ManifestState.PUBLISHED and self.validation is None:
            raise ValueError("PUBLISHED manifest requires validation evidence")
        if self.state != ManifestState.PUBLISHED and self.validation is not None:
            raise ValueError("only PUBLISHED manifest may contain validation evidence")
        return self


class CatalogPointer(BaseModel):
    contract_version: int = 1
    dataset: str
    data_version: int = Field(ge=1)
    run_id: str
    published_manifest_path: str
    updated_at_utc: str
    previous_run_id: str | None = None


class PartitionReference(BaseModel):
    run_id: str
    published_manifest_path: str
    data_prefix: str


class PartitionCatalog(BaseModel):
    contract_version: int = 1
    dataset: str
    data_version: int = Field(ge=1)
    partitions: dict[str, PartitionReference] = Field(default_factory=dict)
    updated_at_utc: str
    previous_generation: int | None = None
    update_reason: str


@dataclass(frozen=True)
class StoredText:
    text: str
    generation: int


class ObjectStore(Protocol):
    def create_text(self, path: str, text: str) -> int: ...

    def read_text(self, path: str) -> StoredText: ...

    def replace_text(self, path: str, text: str, expected_generation: int) -> int: ...


class GCSObjectStore:
    """Minimal GCS adapter using object generations as optimistic locks."""

    def __init__(self, bucket: str, prefix: str = "") -> None:
        from google.cloud import storage

        self._bucket = storage.Client().bucket(bucket)
        self._prefix = prefix.strip("/")

    def _blob(self, path: str):
        name = "/".join(value for value in (self._prefix, path.lstrip("/")) if value)
        return self._bucket.blob(name)

    def create_text(self, path: str, text: str) -> int:
        blob = self._blob(path)
        try:
            blob.upload_from_string(
                text, content_type="application/json", if_generation_match=0
            )
        except Exception as exc:
            if getattr(exc, "code", None) in {409, 412}:
                raise PublishConflictError(f"immutable object already exists: {path}") from exc
            raise
        blob.reload()
        return int(blob.generation)

    def read_text(self, path: str) -> StoredText:
        blob = self._blob(path)
        text = blob.download_as_text()
        blob.reload()
        return StoredText(text=text, generation=int(blob.generation))

    def replace_text(self, path: str, text: str, expected_generation: int) -> int:
        blob = self._blob(path)
        try:
            blob.upload_from_string(
                text,
                content_type="application/json",
                if_generation_match=expected_generation,
            )
        except Exception as exc:
            if getattr(exc, "code", None) in {409, 412}:
                raise PublishConflictError(
                    f"catalog generation changed while publishing: {path}"
                ) from exc
            raise
        blob.reload()
        return int(blob.generation)


def _json(value: BaseModel) -> str:
    return json.dumps(value.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"


def _now() -> str:
    return datetime.now(UTC).isoformat()


def inventory_directory(directory: Path) -> list[OutputFile]:
    files: list[OutputFile] = []
    for path in sorted(item for item in directory.rglob("*") if item.is_file()):
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        files.append(
            OutputFile(
                relative_path=path.relative_to(directory).as_posix(),
                size_bytes=path.stat().st_size,
                sha256=digest.hexdigest(),
            )
        )
    if not files:
        raise PublishContractError(f"output directory contains no files: {directory}")
    return files


class CloudPublisher:
    """Publish only validated immutable runs through one optimistic catalog pointer."""

    def __init__(self, store: ObjectStore, dataset: str, data_version: int) -> None:
        self.store = store
        self.dataset = dataset
        self.data_version = data_version

    @property
    def catalog_path(self) -> str:
        return f"catalog/{self.dataset}/v{self.data_version}.json"

    @property
    def partition_catalog_path(self) -> str:
        return f"catalog/{self.dataset}/v{self.data_version}/partitions.json"

    def run_prefix(self, run_id: str) -> str:
        return f"datasets/{self.dataset}/v{self.data_version}/runs/{run_id}"

    def manifest_path(self, run_id: str, state: ManifestState) -> str:
        return f"{self.run_prefix(run_id)}/manifests/{state.value}.json"

    def begin(self, run_id: str, processing_date: str | None = None) -> RunManifest:
        manifest = RunManifest(
            dataset=self.dataset,
            data_version=self.data_version,
            run_id=run_id,
            state=ManifestState.STAGING,
            run_prefix=self.run_prefix(run_id),
            processing_date=processing_date,
            created_at_utc=_now(),
        )
        self.store.create_text(self.manifest_path(run_id, manifest.state), _json(manifest))
        return manifest

    def fail(self, run_id: str, message: str, processing_date: str | None = None) -> RunManifest:
        manifest = RunManifest(
            dataset=self.dataset,
            data_version=self.data_version,
            run_id=run_id,
            state=ManifestState.FAILED,
            run_prefix=self.run_prefix(run_id),
            processing_date=processing_date,
            created_at_utc=_now(),
            message=message,
        )
        self.store.create_text(self.manifest_path(run_id, manifest.state), _json(manifest))
        return manifest

    def publish(
        self,
        run_id: str,
        validation: RunValidation,
        *,
        expected_catalog_generation: int,
        processing_date: str | None = None,
    ) -> tuple[RunManifest, CatalogPointer, int]:
        staging = RunManifest.model_validate_json(
            self.store.read_text(
                self.manifest_path(run_id, ManifestState.STAGING)
            ).text
        )
        if staging.state != ManifestState.STAGING:
            raise PublishContractError("run must have a STAGING manifest before publish")

        published = staging.model_copy(
            update={
                "state": ManifestState.PUBLISHED,
                "created_at_utc": _now(),
                "processing_date": processing_date or staging.processing_date,
                "validation": validation,
            }
        )
        published_path = self.manifest_path(run_id, ManifestState.PUBLISHED)
        self.store.create_text(published_path, _json(published))

        previous_run_id = None
        if expected_catalog_generation != 0:
            current = CatalogPointer.model_validate_json(
                self.store.read_text(self.catalog_path).text
            )
            previous_run_id = current.run_id
        pointer = CatalogPointer(
            dataset=self.dataset,
            data_version=self.data_version,
            run_id=run_id,
            published_manifest_path=published_path,
            updated_at_utc=_now(),
            previous_run_id=previous_run_id,
        )
        generation = self.store.replace_text(
            self.catalog_path, _json(pointer), expected_catalog_generation
        )
        return published, pointer, generation

    def resolve(self) -> tuple[CatalogPointer, RunManifest, int]:
        catalog_object = self.store.read_text(self.catalog_path)
        pointer = CatalogPointer.model_validate_json(catalog_object.text)
        manifest = RunManifest.model_validate_json(
            self.store.read_text(pointer.published_manifest_path).text
        )
        if manifest.state != ManifestState.PUBLISHED or manifest.run_id != pointer.run_id:
            raise PublishContractError("catalog does not resolve to a valid PUBLISHED manifest")
        return pointer, manifest, catalog_object.generation

    def publish_partitions(
        self,
        run_id: str,
        validation: RunValidation,
        partition_dates: list[str],
        *,
        expected_catalog_generation: int,
        reason: str,
    ) -> tuple[RunManifest, PartitionCatalog, int]:
        if not partition_dates or len(partition_dates) != len(set(partition_dates)):
            raise PublishContractError("partition_dates must be non-empty and unique")
        staging = RunManifest.model_validate_json(
            self.store.read_text(
                self.manifest_path(run_id, ManifestState.STAGING)
            ).text
        )
        published = RunManifest.model_validate(
            staging.model_dump()
            | {
                "state": ManifestState.PUBLISHED,
                "created_at_utc": _now(),
                "validation": validation,
            }
        )
        published_path = self.manifest_path(run_id, ManifestState.PUBLISHED)
        self.store.create_text(published_path, _json(published))

        current_partitions: dict[str, PartitionReference] = {}
        if expected_catalog_generation != 0:
            stored = self.store.read_text(self.partition_catalog_path)
            if stored.generation != expected_catalog_generation:
                raise PublishConflictError("partition catalog generation changed before publish")
            current = PartitionCatalog.model_validate_json(stored.text)
            current_partitions = dict(current.partitions)
        for partition_date in partition_dates:
            current_partitions[partition_date] = PartitionReference(
                run_id=run_id,
                published_manifest_path=published_path,
                data_prefix=(
                    f"{self.run_prefix(run_id)}/data/v{self.data_version}/"
                    f"observation_date={partition_date}"
                ),
            )
        catalog = PartitionCatalog(
            dataset=self.dataset,
            data_version=self.data_version,
            partitions=current_partitions,
            updated_at_utc=_now(),
            previous_generation=(
                expected_catalog_generation or None
            ),
            update_reason=reason,
        )
        generation = self.store.replace_text(
            self.partition_catalog_path,
            _json(catalog),
            expected_catalog_generation,
        )
        return published, catalog, generation

    def resolve_partition(
        self, partition_date: str
    ) -> tuple[PartitionReference, RunManifest, int]:
        stored = self.store.read_text(self.partition_catalog_path)
        catalog = PartitionCatalog.model_validate_json(stored.text)
        if partition_date not in catalog.partitions:
            raise PublishContractError(f"partition is not published: {partition_date}")
        reference = catalog.partitions[partition_date]
        manifest = RunManifest.model_validate_json(
            self.store.read_text(reference.published_manifest_path).text
        )
        if manifest.state != ManifestState.PUBLISHED or manifest.run_id != reference.run_id:
            raise PublishContractError("partition does not resolve to a PUBLISHED manifest")
        return reference, manifest, stored.generation

    def partition_catalog_generation(self) -> int:
        try:
            return self.store.read_text(self.partition_catalog_path).generation
        except Exception as exc:
            if type(exc).__name__ in {"NotFound", "KeyError"}:
                return 0
            raise

    def rollback_partitions(
        self,
        replacements: dict[str, PartitionReference],
        *,
        expected_catalog_generation: int,
        reason: str,
    ) -> tuple[PartitionCatalog, int]:
        if not replacements:
            raise PublishContractError("rollback replacements cannot be empty")
        stored = self.store.read_text(self.partition_catalog_path)
        if stored.generation != expected_catalog_generation:
            raise PublishConflictError("partition catalog generation changed before rollback")
        current = PartitionCatalog.model_validate_json(stored.text)
        partitions = dict(current.partitions)
        for partition_date, reference in replacements.items():
            manifest = RunManifest.model_validate_json(
                self.store.read_text(reference.published_manifest_path).text
            )
            if manifest.state != ManifestState.PUBLISHED or manifest.run_id != reference.run_id:
                raise PublishContractError(
                    f"rollback target is not published: {partition_date}"
                )
            partitions[partition_date] = reference
        catalog = PartitionCatalog(
            dataset=self.dataset,
            data_version=self.data_version,
            partitions=partitions,
            updated_at_utc=_now(),
            previous_generation=expected_catalog_generation,
            update_reason=reason,
        )
        generation = self.store.replace_text(
            self.partition_catalog_path, _json(catalog), expected_catalog_generation
        )
        return catalog, generation


def run_gcs_smoke(bucket: str, prefix: str) -> dict[str, object]:
    """Exercise failure isolation, publish and catalog resolution in an isolated prefix."""
    smoke_prefix = f"{prefix.strip('/')}/{uuid.uuid4().hex}"
    store = GCSObjectStore(bucket, smoke_prefix)
    publisher = CloudPublisher(store, "contract_smoke", 1)
    failed_run = "failed-run"
    publisher.begin(failed_run, "2017-01-02")
    publisher.fail(failed_run, "deliberate smoke failure", "2017-01-02")
    try:
        publisher.resolve()
    except Exception as exc:
        if type(exc).__name__ not in {"NotFound", "KeyError"}:
            raise
    else:
        raise PublishContractError("failed run unexpectedly became catalog-visible")

    valid_run = "published-run"
    publisher.begin(valid_run, "2017-01-02")
    data_path = f"{publisher.run_prefix(valid_run)}/data/smoke.json"
    store.create_text(data_path, "{}")
    validation = RunValidation(
        row_count=1,
        unique_key_count=1,
        schema_columns=["TransactionID", "feature"],
        files=[
            OutputFile(
                relative_path="data/smoke.json",
                size_bytes=2,
                sha256=hashlib.sha256(b"{}").hexdigest(),
            )
        ],
        semantic_fingerprint="rows=1;xor64=smoke",
    )
    _, pointer, generation = publisher.publish(
        valid_run, validation, expected_catalog_generation=0
    )
    resolved_pointer, resolved_manifest, resolved_generation = publisher.resolve()
    if resolved_pointer != pointer or resolved_manifest.run_id != valid_run:
        raise PublishContractError("catalog did not resolve the published smoke run")
    return {
        "status": "PASS",
        "bucket": bucket,
        "prefix": smoke_prefix,
        "failed_run_visible": False,
        "published_run_id": valid_run,
        "catalog_generation": generation,
        "resolved_generation": resolved_generation,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Smoke-test cloud publish contracts")
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--prefix", default="smoke-tests/cloud-publish")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    print(json.dumps(run_gcs_smoke(args.bucket, args.prefix), indent=2))
    return 0
