"""Tests for rolling three-day and manual backfill range contracts."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from pit_feature_store.incremental_features import (
    IncrementalFeatureError,
    _build_validation,
    resolve_processing_range,
)


def test_daily_range_is_three_days_ending_at_processing_date() -> None:
    result = resolve_processing_range(
        "daily",
        processing_date="2026-11-11",
        start_date=None,
        end_date=None,
        rolling_days=3,
    )

    assert result.start.isoformat() == "2026-11-08"
    assert result.end.isoformat() == "2026-11-11"
    assert result.partition_dates == ["2026-11-08", "2026-11-09", "2026-11-10"]


def test_backfill_end_date_is_exclusive() -> None:
    result = resolve_processing_range(
        "backfill",
        processing_date=None,
        start_date="2026-11-10",
        end_date="2026-11-12",
        rolling_days=3,
    )

    assert result.partition_dates == ["2026-11-10", "2026-11-11"]


@pytest.mark.parametrize(
    ("mode", "processing_date", "start_date", "end_date"),
    [
        ("daily", None, None, None),
        ("daily", "2026-11-11", "2026-11-08", None),
        ("backfill", "2026-11-11", "2026-11-10", "2026-11-12"),
        ("backfill", None, "2026-11-12", "2026-11-10"),
    ],
)
def test_invalid_ranges_fail_before_computation(
    mode: str,
    processing_date: str | None,
    start_date: str | None,
    end_date: str | None,
) -> None:
    with pytest.raises(IncrementalFeatureError):
        resolve_processing_range(
            mode,
            processing_date=processing_date,
            start_date=start_date,
            end_date=end_date,
            rolling_days=3,
        )


def test_build_validation_reconciles_partitioned_parquet(tmp_path: Path) -> None:
    partition = tmp_path / "observation_date=2026-11-10"
    partition.mkdir()
    output = partition / "part_0.parquet"
    connection = duckdb.connect()
    connection.execute(
        "COPY (SELECT 1::BIGINT AS TransactionID, 2::BIGINT AS feature) "
        f"TO '{output.as_posix()}' (FORMAT PARQUET)"
    )
    connection.close()

    validation = _build_validation(tmp_path)

    assert validation.row_count == validation.unique_key_count == 1
    assert validation.schema_columns == ["TransactionID", "feature", "observation_date"]
    assert validation.files[0].relative_path == (
        "observation_date=2026-11-10/part_0.parquet"
    )
