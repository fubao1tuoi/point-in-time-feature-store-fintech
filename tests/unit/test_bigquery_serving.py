from __future__ import annotations

import pytest

from pit_feature_store.bigquery_serving import (
    BigQueryServingError,
    _assert_quality_passed,
    _identifier,
)


def test_bigquery_identifier_accepts_project_and_dataset_names() -> None:
    assert _identifier("pit-feature-store-dev") == "pit-feature-store-dev"
    assert _identifier("pit_feature_store_ops") == "pit_feature_store_ops"


@pytest.mark.parametrize("value", ["bad.name", "bad`name", "1bad", "bad name"])
def test_bigquery_identifier_rejects_sql_injection(value: str) -> None:
    with pytest.raises(BigQueryServingError):
        _identifier(value)


def test_quality_gate_accepts_all_dates_passed() -> None:
    _assert_quality_passed(
        expected_date_count=3, quality_row_count=3, passed_date_count=3
    )


@pytest.mark.parametrize(
    ("quality_rows", "passed_dates"),
    [(2, 2), (3, 2), (0, 0)],
)
def test_quality_gate_rejects_missing_or_failed_dates(
    quality_rows: int, passed_dates: int
) -> None:
    with pytest.raises(BigQueryServingError, match="refusing to activate"):
        _assert_quality_passed(
            expected_date_count=3,
            quality_row_count=quality_rows,
            passed_date_count=passed_dates,
        )
