"""Contract tests for immutable run publication and catalog visibility."""

from __future__ import annotations

import hashlib

import pytest

from pit_feature_store.cloud_publish import (
    CloudPublisher,
    ManifestState,
    OutputFile,
    PublishConflictError,
    PublishContractError,
    RunValidation,
    StoredText,
)


class MemoryObjectStore:
    def __init__(self) -> None:
        self.objects: dict[str, StoredText] = {}
        self.generation = 0

    def create_text(self, path: str, text: str) -> int:
        if path in self.objects:
            raise PublishConflictError(path)
        self.generation += 1
        self.objects[path] = StoredText(text, self.generation)
        return self.generation

    def read_text(self, path: str) -> StoredText:
        return self.objects[path]

    def replace_text(self, path: str, text: str, expected_generation: int) -> int:
        current = self.objects.get(path)
        actual = 0 if current is None else current.generation
        if actual != expected_generation:
            raise PublishConflictError(path)
        self.generation += 1
        self.objects[path] = StoredText(text, self.generation)
        return self.generation


def _validation() -> RunValidation:
    return RunValidation(
        row_count=2,
        unique_key_count=2,
        schema_columns=["TransactionID", "feature"],
        files=[
            OutputFile(
                relative_path="observation_date=2017-01-02/part.parquet",
                size_bytes=10,
                sha256=hashlib.sha256(b"fixture").hexdigest(),
            )
        ],
        semantic_fingerprint="rows=2;xor64=123",
    )


def test_failed_or_staging_run_is_never_visible_to_consumer() -> None:
    store = MemoryObjectStore()
    publisher = CloudPublisher(store, "transaction_features", 1)
    publisher.begin("run-1", "2017-01-02")
    publisher.fail("run-1", "quality check failed", "2017-01-02")

    assert publisher.catalog_path not in store.objects
    with pytest.raises(KeyError):
        publisher.resolve()


def test_validated_run_becomes_visible_through_catalog_only() -> None:
    store = MemoryObjectStore()
    publisher = CloudPublisher(store, "transaction_features", 1)
    publisher.begin("run-1", "2017-01-02")

    published, pointer, generation = publisher.publish(
        "run-1", _validation(), expected_catalog_generation=0
    )
    resolved_pointer, resolved_manifest, resolved_generation = publisher.resolve()

    assert published.state == ManifestState.PUBLISHED
    assert resolved_manifest.validation.row_count == 2
    assert resolved_pointer == pointer
    assert resolved_generation == generation


def test_stale_catalog_generation_cannot_overwrite_newer_publish() -> None:
    store = MemoryObjectStore()
    publisher = CloudPublisher(store, "transaction_features", 1)
    publisher.begin("run-1")
    _, _, generation = publisher.publish(
        "run-1", _validation(), expected_catalog_generation=0
    )
    publisher.begin("run-2")
    publisher.publish("run-2", _validation(), expected_catalog_generation=generation)
    publisher.begin("run-3")

    with pytest.raises(PublishConflictError):
        publisher.publish("run-3", _validation(), expected_catalog_generation=generation)

    pointer, _, _ = publisher.resolve()
    assert pointer.run_id == "run-2"


def test_run_state_documents_are_immutable() -> None:
    store = MemoryObjectStore()
    publisher = CloudPublisher(store, "transaction_features", 1)
    publisher.begin("run-1")

    with pytest.raises(PublishConflictError):
        publisher.begin("run-1")


def test_partition_publish_replaces_only_requested_dates() -> None:
    store = MemoryObjectStore()
    publisher = CloudPublisher(store, "transaction_features", 1)
    publisher.begin("run-1")
    _, first_catalog, first_generation = publisher.publish_partitions(
        "run-1",
        _validation(),
        ["2017-01-07", "2017-01-08", "2017-01-09"],
        expected_catalog_generation=0,
        reason="daily",
    )
    publisher.begin("run-2")
    _, second_catalog, _ = publisher.publish_partitions(
        "run-2",
        _validation(),
        ["2017-01-08", "2017-01-09", "2017-01-10"],
        expected_catalog_generation=first_generation,
        reason="daily",
    )

    assert first_catalog.partitions["2017-01-07"].run_id == "run-1"
    assert second_catalog.partitions["2017-01-07"].run_id == "run-1"
    assert second_catalog.partitions["2017-01-08"].run_id == "run-2"
    assert second_catalog.partitions["2017-01-10"].run_id == "run-2"


def test_partition_rollback_restores_previous_reference() -> None:
    store = MemoryObjectStore()
    publisher = CloudPublisher(store, "transaction_features", 1)
    publisher.begin("run-1")
    _, first_catalog, generation_1 = publisher.publish_partitions(
        "run-1",
        _validation(),
        ["2017-01-10"],
        expected_catalog_generation=0,
        reason="initial",
    )
    old_reference = first_catalog.partitions["2017-01-10"]
    publisher.begin("run-2")
    _, _, generation_2 = publisher.publish_partitions(
        "run-2",
        _validation(),
        ["2017-01-10"],
        expected_catalog_generation=generation_1,
        reason="backfill",
    )

    rolled_back, _ = publisher.rollback_partitions(
        {"2017-01-10": old_reference},
        expected_catalog_generation=generation_2,
        reason="rollback failed backfill",
    )

    assert rolled_back.partitions["2017-01-10"] == old_reference


def test_stale_partition_catalog_generation_blocks_overlapping_backfill() -> None:
    store = MemoryObjectStore()
    publisher = CloudPublisher(store, "transaction_features", 1)
    publisher.begin("run-1")
    _, _, generation = publisher.publish_partitions(
        "run-1", _validation(), ["2017-01-10"], expected_catalog_generation=0,
        reason="initial",
    )
    publisher.begin("backfill-a")
    publisher.begin("backfill-b")
    publisher.publish_partitions(
        "backfill-a", _validation(), ["2017-01-10"],
        expected_catalog_generation=generation, reason="backfill A",
    )

    with pytest.raises(PublishConflictError):
        publisher.publish_partitions(
            "backfill-b", _validation(), ["2017-01-10"],
            expected_catalog_generation=generation, reason="backfill B",
        )


def test_resolve_partition_rejects_unknown_date() -> None:
    store = MemoryObjectStore()
    publisher = CloudPublisher(store, "transaction_features", 1)
    publisher.begin("run-1")
    publisher.publish_partitions(
        "run-1", _validation(), ["2017-01-10"], expected_catalog_generation=0,
        reason="initial",
    )

    with pytest.raises(PublishContractError, match="partition is not published"):
        publisher.resolve_partition("2017-01-11")
