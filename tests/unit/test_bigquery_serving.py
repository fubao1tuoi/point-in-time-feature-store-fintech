from __future__ import annotations

import pytest

from pit_feature_store.bigquery_serving import BigQueryServingError, _identifier


def test_bigquery_identifier_accepts_project_and_dataset_names() -> None:
    assert _identifier("pit-feature-store-dev") == "pit-feature-store-dev"
    assert _identifier("pit_feature_store_ops") == "pit_feature_store_ops"


@pytest.mark.parametrize("value", ["bad.name", "bad`name", "1bad", "bad name"])
def test_bigquery_identifier_rejects_sql_injection(value: str) -> None:
    with pytest.raises(BigQueryServingError):
        _identifier(value)
