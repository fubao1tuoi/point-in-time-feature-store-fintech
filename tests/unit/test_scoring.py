import json
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from pit_feature_store.model_registry import ActiveModelCatalog
from pit_feature_store.scoring import (
    ScoringError,
    resolve_observation_dates,
    score_resolved_partitions,
)
from pit_feature_store.serving_resolver import (
    ResolvedFeaturePartition,
    ScoringResolutionPlan,
)

MODEL_FEATURES = [
    "TransactionAmt", "ProductCD", "card1", "card2", "card3", "card4", "card5",
    "card6", "addr1", "addr2", "P_emaildomain", "R_emaildomain", "DeviceType",
    "DeviceInfo", "entity_resolution_level",
    "card_addr_txn_count_1h", "card_addr_txn_count_24h", "card_addr_txn_count_7d",
    "card_addr_amount_sum_1h", "card_addr_amount_sum_24h", "card_addr_amount_sum_7d",
    "card_addr_amount_avg_24h", "card_addr_amount_max_7d",
    "card_addr_seconds_since_previous_txn", "card_addr_distinct_product_count_7d",
    "card_txn_count_1h", "card_txn_count_24h", "card_txn_count_7d",
    "card_amount_sum_1h", "card_amount_sum_24h", "card_amount_sum_7d",
    "card_amount_avg_24h", "card_amount_max_7d", "card_seconds_since_previous_txn",
    "card_distinct_product_count_7d",
]
MODEL_FEATURES += [f"{name}__missing" for name in MODEL_FEATURES[15:]]


def _fixtures(tmp_path: Path, *, mismatched_time: bool = False):
    raw = MODEL_FEATURES[:15]
    pit = MODEL_FEATURES[15:35]
    missing = MODEL_FEATURES[35:]
    date = "2017-01-08"
    silver_dir = tmp_path / "silver"
    feature_dir = tmp_path / "published" / "run/data/v1" / f"observation_date={date}"
    silver_dir.mkdir()
    feature_dir.mkdir(parents=True)
    event_times = ["2017-01-08T01:00:00Z", "2017-01-08T02:00:00Z"]
    silver = {"TransactionID": [1, 2], "event_time": event_times, "TransactionAmt": [10.0, None]}
    for column in raw[1:]:
        silver[column] = [None, "known"]
    pq.write_table(pa.table(silver), silver_dir / "silver.parquet")
    feature_times = list(event_times)
    if mismatched_time:
        feature_times[1] = "2017-01-08T03:00:00Z"
    features = {"TransactionID": [1, 2], "event_time": feature_times}
    for index, column in enumerate(pit):
        features[column] = [None if index >= 6 else 0, float(index + 1)]
    pq.write_table(pa.table(features), feature_dir / "features.parquet")

    preprocessor = {
        "missing_category_token": "__MISSING__",
        "unknown_category_token": "__UNKNOWN__",
        "numeric_features": {"TransactionAmt": {"fill_value": 68.95}},
        "categorical_features": {
            column: {"categories": ["__MISSING__", "__UNKNOWN__", "known"]}
            for column in raw[1:]
        },
    }
    preprocessor_path = tmp_path / "preprocessor.json"
    preprocessor_path.write_text(json.dumps(preprocessor), encoding="utf-8")
    training_manifest_path = tmp_path / "training.json"
    training_manifest_path.write_text(
        json.dumps({"features": {"pit_train_fill_values": {name: 0 for name in pit}}}),
        encoding="utf-8",
    )
    model_path = tmp_path / "model.cbm"
    model_path.write_bytes(b"model")
    catalog = ActiveModelCatalog(
        model_name="fraud_detection",
        model_version=1,
        run_id="model-run",
        training_run_id="training-run",
        active_variant="raw_plus_pit_mvp",
        published_manifest_object="models/run/PUBLISHED.json",
        model_object="models/run/model.cbm",
        preprocessing_object="models/run/preprocessor.json",
        training_dataset_manifest_object="models/run/training.json",
        feature_table_version=1,
        training_dataset_version=1,
        feature_names=MODEL_FEATURES,
        decision_policy={"score_threshold": 0.8},
        updated_at_utc="2026-12-01T00:00:00Z",
    )
    plan = ScoringResolutionPlan(
        model_catalog_generation=10,
        feature_catalog_generation=20,
        model=catalog,
        model_path="models/run/model.cbm",
        preprocessing_path="models/run/preprocessor.json",
        training_dataset_manifest_path="models/run/training.json",
        raw_feature_names=raw,
        pit_feature_names=pit,
        missing_indicator_names=missing,
        partitions=[
            ResolvedFeaturePartition(
                observation_date=date,
                feature_run_id="feature-run",
                data_prefix=f"run/data/v1/observation_date={date}",
                published_manifest_path="run/PUBLISHED.json",
                row_count=2,
                semantic_fingerprint="rows=2;xor64=1",
            )
        ],
    )
    return plan, silver_dir, preprocessor_path, training_manifest_path, model_path


def test_builds_55_features_and_scores_without_label(tmp_path: Path) -> None:
    plan, silver, preprocessor, training_manifest, model = _fixtures(tmp_path)
    observed = {}

    def predictor(frame, columns, categorical_indices):
        observed["columns"] = list(columns)
        observed["categorical_indices"] = list(categorical_indices)
        observed["missing"] = int(frame["card_addr_amount_avg_24h__missing"].iloc[0])
        return np.array([0.2, 0.9])

    result = score_resolved_partitions(
        plan=plan,
        silver_source_glob=str(silver / "*.parquet"),
        published_mount_root=tmp_path / "published",
        model_path=model,
        preprocessing_artifact_path=preprocessor,
        training_dataset_manifest_path=training_manifest,
        output_root=tmp_path / "scores",
        scoring_run_id="score-test",
        score_function=predictor,
    )
    assert result["row_count"] == 2
    assert result["positive_predictions"] == 1
    assert observed["columns"] == MODEL_FEATURES
    assert len(observed["categorical_indices"]) == 14
    assert observed["missing"] == 1
    output = pq.read_table(tmp_path / "scores/score-test/predictions.parquet")
    assert "isFraud" not in output.column_names
    assert output.column("predicted_label").to_pylist() == [0, 1]


def test_rejects_silver_feature_time_mismatch(tmp_path: Path) -> None:
    plan, silver, preprocessor, training_manifest, model = _fixtures(
        tmp_path, mismatched_time=True
    )
    try:
        score_resolved_partitions(
            plan=plan,
            silver_source_glob=str(silver / "*.parquet"),
            published_mount_root=tmp_path / "published",
            model_path=model,
            preprocessing_artifact_path=preprocessor,
            training_dataset_manifest_path=training_manifest,
            output_root=tmp_path / "scores",
            score_function=lambda *_: np.array([0.1, 0.2]),
        )
    except ScoringError as exc:
        assert "time_mismatches=1" in str(exc)
    else:
        raise AssertionError("time mismatch must fail scoring")


def test_rejects_fill_values_from_wrong_feature_contract(tmp_path: Path) -> None:
    plan, silver, preprocessor, training_manifest, model = _fixtures(tmp_path)
    training_manifest.write_text(
        json.dumps({"features": {"pit_train_fill_values": {"wrong": 0}}}),
        encoding="utf-8",
    )
    try:
        score_resolved_partitions(
            plan=plan,
            silver_source_glob=str(silver / "*.parquet"),
            published_mount_root=tmp_path / "published",
            model_path=model,
            preprocessing_artifact_path=preprocessor,
            training_dataset_manifest_path=training_manifest,
            output_root=tmp_path / "scores",
            score_function=lambda *_: np.array([0.1, 0.2]),
        )
    except ScoringError as exc:
        assert "PIT fill values" in str(exc)
    else:
        raise AssertionError("wrong PIT preprocessing contract must fail scoring")


def test_rejects_invalid_probability(tmp_path: Path) -> None:
    plan, silver, preprocessor, training_manifest, model = _fixtures(tmp_path)
    try:
        score_resolved_partitions(
            plan=plan,
            silver_source_glob=str(silver / "*.parquet"),
            published_mount_root=tmp_path / "published",
            model_path=model,
            preprocessing_artifact_path=preprocessor,
            training_dataset_manifest_path=training_manifest,
            output_root=tmp_path / "scores",
            score_function=lambda *_: np.array([0.1, 1.1]),
        )
    except ScoringError as exc:
        assert "outside [0, 1]" in str(exc)
    else:
        raise AssertionError("invalid probabilities must fail scoring")


def test_resolve_observation_dates_for_daily_and_backfill() -> None:
    assert resolve_observation_dates(
        processing_date="2017-01-15", rolling_days=3
    ) == ["2017-01-12", "2017-01-13", "2017-01-14"]
    assert resolve_observation_dates(
        start_date="2017-01-08", end_date="2017-01-10"
    ) == ["2017-01-08", "2017-01-09"]


def test_resolve_observation_dates_rejects_invalid_ranges() -> None:
    for arguments in (
        {},
        {"processing_date": "2017-01-10", "rolling_days": 0},
        {"start_date": "2017-01-10", "end_date": "2017-01-10"},
        {"start_date": "2017-01-10"},
    ):
        try:
            resolve_observation_dates(**arguments)
        except ScoringError:
            pass
        else:
            raise AssertionError(f"expected invalid date arguments: {arguments}")
