"""Daily rolling-window and manual backfill PIT feature publication."""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import duckdb

from pit_feature_store.cloud_publish import (
    CloudPublisher,
    GCSObjectStore,
    ManifestState,
    PartitionReference,
    PublishConflictError,
    RunValidation,
    inventory_directory,
)
from pit_feature_store.offline_store import (
    DEFAULT_PRIMARY_REGISTRY,
    DEFAULT_SECONDARY_REGISTRY,
    _semantic_fingerprint,
    _sql_literal,
    materialize_offline_feature_table,
)


class IncrementalFeatureError(ValueError):
    """Raised when rolling or backfill feature publication is unsafe."""


@dataclass(frozen=True)
class ProcessingRange:
    start: date
    end: date

    @property
    def partition_dates(self) -> list[str]:
        return [
            (self.start + timedelta(days=offset)).isoformat()
            for offset in range((self.end - self.start).days)
        ]

    @property
    def start_time(self) -> str:
        return f"{self.start.isoformat()}T00:00:00Z"

    @property
    def end_time(self) -> str:
        return f"{self.end.isoformat()}T00:00:00Z"


def resolve_processing_range(
    mode: str,
    *,
    processing_date: str | None,
    start_date: str | None,
    end_date: str | None,
    rolling_days: int,
) -> ProcessingRange:
    if mode == "daily":
        if not processing_date or start_date or end_date:
            raise IncrementalFeatureError(
                "daily mode requires processing_date and forbids start_date/end_date"
            )
        if rolling_days < 1:
            raise IncrementalFeatureError("rolling_days must be >= 1")
        end = date.fromisoformat(processing_date)
        return ProcessingRange(start=end - timedelta(days=rolling_days), end=end)
    if mode == "backfill":
        if processing_date or not start_date or not end_date:
            raise IncrementalFeatureError(
                "backfill mode requires start_date/end_date and forbids processing_date"
            )
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
        if start >= end:
            raise IncrementalFeatureError("backfill start_date must be before end_date")
        return ProcessingRange(start=start, end=end)
    raise IncrementalFeatureError(f"unsupported mode: {mode}")


def _build_validation(output_version: Path) -> RunValidation:
    parquet_glob = output_version / "observation_date=*" / "*.parquet"
    connection = duckdb.connect()
    try:
        connection.execute(
            "CREATE TEMP VIEW output AS SELECT * FROM read_parquet("
            f"{_sql_literal(parquet_glob)}, hive_partitioning=true)"
        )
        row_count, unique_ids = connection.execute(
            "SELECT COUNT(*), COUNT(DISTINCT TransactionID) FROM output"
        ).fetchone()
        columns = [row[0] for row in connection.execute("DESCRIBE output").fetchall()]
        fingerprint = _semantic_fingerprint(connection, "output")
    finally:
        connection.close()
    return RunValidation(
        row_count=int(row_count),
        unique_key_count=int(unique_ids),
        schema_columns=columns,
        files=inventory_directory(output_version),
        semantic_fingerprint=fingerprint,
    )


def run_incremental_features(
    *,
    source_glob: Path,
    mount_root: Path,
    bucket: str,
    storage_prefix: str,
    run_id: str,
    mode: str,
    processing_range: ProcessingRange,
    feature_version: int,
    reason: str,
    requested_by: str,
    primary: Path,
    secondary: Path,
    memory_limit: str,
) -> dict[str, object]:
    store = GCSObjectStore(bucket, storage_prefix)
    publisher = CloudPublisher(store, "transaction_features", feature_version)
    run_prefix = publisher.run_prefix(run_id)
    run_root = mount_root / run_prefix
    data_root = run_root / "data"
    partition_dates = processing_range.partition_dates
    try:
        publisher.begin(run_id, processing_range.end.isoformat())
    except PublishConflictError:
        resolved = []
        for partition_date in partition_dates:
            reference, _, _ = publisher.resolve_partition(partition_date)
            resolved.append(reference.run_id)
        if resolved and set(resolved) == {run_id}:
            return {"status": "ALREADY_PUBLISHED", "run_id": run_id}
        raise

    try:
        metrics = materialize_offline_feature_table(
            source_glob,
            data_root,
            primary,
            secondary,
            feature_table_version=feature_version,
            start_time=processing_range.start_time,
            end_time=processing_range.end_time,
            publish_strategy="copy-validate",
            memory_limit=memory_limit,
        )
        actual_dates = sorted(
            path.name.removeprefix("observation_date=")
            for path in metrics.output_path.glob("observation_date=*")
            if path.is_dir()
        )
        if actual_dates != partition_dates:
            raise IncrementalFeatureError(
                f"output partitions mismatch: expected={partition_dates}, actual={actual_dates}"
            )
        validation = _build_validation(metrics.output_path)
        generation_before = publisher.partition_catalog_generation()
        _, catalog, generation_after = publisher.publish_partitions(
            run_id,
            validation,
            partition_dates,
            expected_catalog_generation=generation_before,
            reason=f"{mode}: {reason}; requested_by={requested_by}",
        )
        return {
            "status": "PUBLISHED",
            "mode": mode,
            "run_id": run_id,
            "processing_start": processing_range.start.isoformat(),
            "processing_end_exclusive": processing_range.end.isoformat(),
            "partition_dates": partition_dates,
            "row_count": validation.row_count,
            "catalog_generation_before": generation_before,
            "catalog_generation_after": generation_after,
            "catalog_partition_count": len(catalog.partitions),
        }
    except Exception as exc:
        try:
            publisher.fail(run_id, f"{type(exc).__name__}: {exc}")
        except PublishConflictError:
            pass
        raise


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Publish rolling or backfill PIT features")
    parser.add_argument("--mode", choices=["daily", "backfill"], required=True)
    parser.add_argument("--processing-date")
    parser.add_argument("--start-date")
    parser.add_argument("--end-date")
    parser.add_argument("--rolling-days", type=int, default=3)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--reason", required=True)
    parser.add_argument("--requested-by", required=True)
    parser.add_argument("--feature-version", type=int, default=1)
    parser.add_argument("--source-glob", type=Path, required=True)
    parser.add_argument("--mount-root", type=Path, required=True)
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--storage-prefix", default="published")
    parser.add_argument("--primary", type=Path, default=DEFAULT_PRIMARY_REGISTRY)
    parser.add_argument("--secondary", type=Path, default=DEFAULT_SECONDARY_REGISTRY)
    parser.add_argument("--memory-limit", default="20GB")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    processing_range = resolve_processing_range(
        args.mode,
        processing_date=args.processing_date,
        start_date=args.start_date,
        end_date=args.end_date,
        rolling_days=args.rolling_days,
    )
    result = run_incremental_features(
        source_glob=args.source_glob,
        mount_root=args.mount_root,
        bucket=args.bucket,
        storage_prefix=args.storage_prefix,
        run_id=args.run_id,
        mode=args.mode,
        processing_range=processing_range,
        feature_version=args.feature_version,
        reason=args.reason,
        requested_by=args.requested_by,
        primary=args.primary,
        secondary=args.secondary,
        memory_limit=args.memory_limit,
    )
    print(json.dumps(result, indent=2))
    return 0


def rollback_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Rollback active feature partitions")
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--storage-prefix", default="published")
    parser.add_argument("--feature-version", type=int, default=1)
    parser.add_argument("--target-run-id", required=True)
    parser.add_argument("--partition-date", action="append", required=True)
    parser.add_argument("--expected-catalog-generation", type=int, required=True)
    parser.add_argument("--reason", required=True)
    return parser


def rollback_main(argv: list[str] | None = None) -> int:
    args = rollback_parser().parse_args(argv)
    publisher = CloudPublisher(
        GCSObjectStore(args.bucket, args.storage_prefix),
        "transaction_features",
        args.feature_version,
    )
    published_manifest_path = publisher.manifest_path(
        args.target_run_id, ManifestState.PUBLISHED
    )
    replacements = {
        partition_date: PartitionReference(
            run_id=args.target_run_id,
            published_manifest_path=published_manifest_path,
            data_prefix=(
                f"{publisher.run_prefix(args.target_run_id)}/data/"
                f"v{args.feature_version}/observation_date={partition_date}"
            ),
        )
        for partition_date in args.partition_date
    }
    catalog, generation = publisher.rollback_partitions(
        replacements,
        expected_catalog_generation=args.expected_catalog_generation,
        reason=args.reason,
    )
    print(
        json.dumps(
            {
                "status": "ROLLED_BACK",
                "target_run_id": args.target_run_id,
                "partition_dates": sorted(replacements),
                "catalog_generation": generation,
                "catalog_partition_count": len(catalog.partitions),
            },
            indent=2,
        )
    )
    return 0
