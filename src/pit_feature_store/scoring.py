"""Build a leakage-safe scoring dataset and run CatBoost inference."""

from __future__ import annotations

import argparse
import hashlib
import json
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from pit_feature_store.bigquery_serving import publish_scoring_run
from pit_feature_store.cloud_publish import GCSObjectStore
from pit_feature_store.serving_resolver import ScoringResolutionPlan, resolve_scoring_inputs


class ScoringError(ValueError):
    """Raised when scoring inputs violate the serving contract."""


ScoreFunction = Callable[[Any, list[str], list[int]], Any]


def resolve_observation_dates(
    *,
    explicit_dates: list[str] | None = None,
    processing_date: str | None = None,
    rolling_days: int = 3,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[str]:
    """Resolve daily or backfill arguments into sorted observation dates."""

    values = list(explicit_dates or [])
    if processing_date:
        if rolling_days < 1:
            raise ScoringError("rolling_days must be at least one")
        end = date.fromisoformat(processing_date)
        values.extend(
            (end - timedelta(days=offset)).isoformat()
            for offset in range(rolling_days, 0, -1)
        )
    if bool(start_date) != bool(end_date):
        raise ScoringError("start_date and end_date must be provided together")
    if start_date and end_date:
        current = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
        if current >= end:
            raise ScoringError("start_date must be earlier than end_date")
        while current < end:
            values.append(current.isoformat())
            current += timedelta(days=1)
    if not values:
        raise ScoringError(
            "provide observation_date, processing_date, or start_date/end_date"
        )
    return sorted(set(values))


def _quote(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _literal(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ScoringError(f"required scoring artifact is missing: {path}")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ScoringError(f"expected JSON object: {path}")
    return value


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _categorical_expression(
    column: str, statistics: dict[str, Any], missing_token: str, unknown_token: str
) -> str:
    identifier = _quote(column)
    retained = list(statistics["categories"])[2:]
    if retained:
        known_values = ", ".join(_literal(str(value)) for value in retained)
        known = f"CAST(j.{identifier} AS VARCHAR) IN ({known_values})"
    else:
        known = "FALSE"
    return (
        f"CASE WHEN j.{identifier} IS NULL THEN {_literal(missing_token)} "
        f"WHEN {known} THEN CAST(j.{identifier} AS VARCHAR) "
        f"ELSE {_literal(unknown_token)} END AS {identifier}"
    )


def _default_score(model_path: Path) -> ScoreFunction:
    try:
        from catboost import CatBoostClassifier, Pool
    except ImportError as exc:  # pragma: no cover - depends on runtime image
        raise ScoringError("CatBoost is required to run model inference") from exc

    model = CatBoostClassifier()
    model.load_model(model_path)

    def predict(frame: Any, columns: list[str], categorical_indices: list[int]) -> Any:
        return model.predict_proba(
            Pool(frame[columns], cat_features=categorical_indices)
        )[:, 1]

    return predict


def score_resolved_partitions(
    *,
    plan: ScoringResolutionPlan,
    silver_source_glob: str,
    published_mount_root: Path,
    model_path: Path | None,
    preprocessing_artifact_path: Path | None,
    training_dataset_manifest_path: Path | None,
    output_root: Path,
    scoring_run_id: str | None = None,
    score_function: ScoreFunction | None = None,
) -> dict[str, Any]:
    """Join Silver + published PIT features, apply train-fitted preprocessing and score."""

    started = datetime.now(UTC)
    run_id = scoring_run_id or f"score_{started.strftime('%Y%m%dT%H%M%S')}_{uuid.uuid4().hex[:8]}"
    output_dir = output_root / run_id
    if output_dir.exists():
        existing_manifest = output_dir / "scoring_manifest.json"
        if not existing_manifest.is_file():
            raise ScoringError(
                f"incomplete immutable scoring run already exists: {output_dir}"
            )
        existing = _load_json(existing_manifest)
        expected_dates = [partition.observation_date for partition in plan.partitions]
        if (
            existing.get("state") != "SUCCESS"
            or existing.get("scoring_run_id") != run_id
            or existing.get("observation_dates") != expected_dates
        ):
            raise ScoringError(f"conflicting immutable scoring run: {output_dir}")
        existing["status"] = "ALREADY_PUBLISHED"
        return existing

    model_path = model_path or published_mount_root / plan.model_path
    preprocessing_artifact_path = (
        preprocessing_artifact_path or published_mount_root / plan.preprocessing_path
    )
    training_dataset_manifest_path = (
        training_dataset_manifest_path
        or published_mount_root / plan.training_dataset_manifest_path
    )
    preprocessor = _load_json(preprocessing_artifact_path)
    training_manifest = _load_json(training_dataset_manifest_path)
    pit_fill_values = training_manifest.get("features", {}).get("pit_train_fill_values", {})
    if set(pit_fill_values) != set(plan.pit_feature_names):
        raise ScoringError("training manifest PIT fill values do not match active model contract")
    numeric = preprocessor.get("numeric_features", {})
    categorical = preprocessor.get("categorical_features", {})
    if list(numeric) + list(categorical) != plan.raw_feature_names:
        raise ScoringError("preprocessing raw feature order differs from active model contract")
    if not model_path.is_file():
        raise ScoringError(f"active model file is missing: {model_path}")

    dates = [partition.observation_date for partition in plan.partitions]
    feature_files: list[str] = []
    for partition in plan.partitions:
        partition_root = published_mount_root / partition.data_prefix
        candidates = sorted(partition_root.rglob("*.parquet"))
        if not candidates:
            raise ScoringError(
                f"no Parquet files for {partition.observation_date}: {partition_root}"
            )
        feature_files.extend(str(path) for path in candidates)

    db = duckdb.connect()
    try:
        db.execute("SET TimeZone='UTC'")
        db.execute(
            "CREATE TEMP VIEW silver_scoring AS SELECT * FROM read_parquet("
            f"{_literal(silver_source_glob)}, hive_partitioning=true)"
        )
        feature_file_list = ", ".join(_literal(path) for path in feature_files)
        db.execute(
            "CREATE TEMP VIEW pit_scoring AS SELECT * FROM read_parquet("
            f"[{feature_file_list}], hive_partitioning=true)"
        )
        date_values = ", ".join(_literal(value) for value in dates)
        db.execute(
            f"""
            CREATE TEMP TABLE joined_scoring AS
            SELECT s.TransactionID, s.event_time AS prediction_time,
                   CAST(s.event_time AS DATE) AS observation_date,
                   {', '.join(f's.{_quote(c)}' for c in plan.raw_feature_names)},
                   {', '.join(f'f.{_quote(c)}' for c in plan.pit_feature_names)},
                   f.event_time AS feature_event_time
            FROM silver_scoring s
            JOIN pit_scoring f USING (TransactionID)
            WHERE CAST(s.event_time AS DATE) IN ({date_values})
            """
        )
        feature_rows, feature_unique = db.execute(
            "SELECT COUNT(*)::BIGINT, COUNT(DISTINCT TransactionID)::BIGINT FROM pit_scoring"
        ).fetchone()
        joined_rows, unique_ids, time_mismatches = db.execute(
            """
            SELECT COUNT(*)::BIGINT, COUNT(DISTINCT TransactionID)::BIGINT,
                   COUNT(*) FILTER (
                       WHERE prediction_time IS DISTINCT FROM feature_event_time
                   )::BIGINT
            FROM joined_scoring
            """
        ).fetchone()
        if (
            feature_rows != feature_unique
            or joined_rows != feature_rows
            or unique_ids != joined_rows
            or time_mismatches
        ):
            raise ScoringError(
                "Silver/PIT scoring join reconciliation failed: "
                f"features={feature_rows}/{feature_unique}, "
                f"rows={joined_rows}, unique={unique_ids}, "
                f"time_mismatches={time_mismatches}"
            )

        raw_expressions = [
            f"COALESCE(j.{_quote(column)}, {statistics['fill_value']}) AS {_quote(column)}"
            for column, statistics in numeric.items()
        ] + [
            _categorical_expression(
                column,
                statistics,
                str(preprocessor["missing_category_token"]),
                str(preprocessor["unknown_category_token"]),
            )
            for column, statistics in categorical.items()
        ]
        pit_expressions = [
            f"COALESCE(j.{_quote(column)}, {pit_fill_values[column]}) AS {_quote(column)}"
            for column in plan.pit_feature_names
        ]
        missing_expressions = [
            f"CAST(j.{_quote(column)} IS NULL AS TINYINT) AS {_quote(column + '__missing')}"
            for column in plan.pit_feature_names
        ]
        db.execute(
            f"""
            CREATE TEMP TABLE scoring_dataset AS
            SELECT j.TransactionID, j.prediction_time, j.observation_date,
                   {', '.join(raw_expressions + pit_expressions + missing_expressions)}
            FROM joined_scoring j
            ORDER BY j.prediction_time, j.TransactionID
            """
        )
        null_sum = " + ".join(
            f"CAST({_quote(column)} IS NULL AS INTEGER)" for column in plan.model.feature_names
        )
        null_count = db.execute(f"SELECT SUM({null_sum}) FROM scoring_dataset").fetchone()[0]
        if null_count:
            raise ScoringError(f"scoring dataset contains {null_count} null model values")
        frame = db.execute("SELECT * FROM scoring_dataset").to_arrow_table().to_pandas()
    finally:
        db.close()

    categorical_indices = [
        index for index, column in enumerate(plan.model.feature_names) if column in categorical
    ]
    predictor = score_function or _default_score(model_path)
    scores = np.asarray(
        predictor(frame, plan.model.feature_names, categorical_indices), dtype=float
    )
    if len(scores) != len(frame):
        raise ScoringError("model returned a different number of scores than input rows")
    if not np.isfinite(scores).all() or ((scores < 0) | (scores > 1)).any():
        raise ScoringError("model returned non-finite scores or scores outside [0, 1]")
    threshold = float(plan.model.decision_policy["score_threshold"])
    scored_at = datetime.now(UTC)
    frame = frame[["TransactionID", "prediction_time", "observation_date"]].copy()
    frame["fraud_score"] = scores
    frame["predicted_label"] = (frame["fraud_score"] >= threshold).astype("int8")
    frame["threshold"] = threshold
    frame["model_version"] = plan.model.model_version
    frame["model_run_id"] = plan.model.run_id
    frame["feature_version"] = plan.model.feature_table_version
    run_by_date = {item.observation_date: item.feature_run_id for item in plan.partitions}
    frame["feature_run_id"] = frame["observation_date"].astype(str).map(run_by_date)
    frame["scoring_run_id"] = run_id
    frame["scored_at_utc"] = scored_at

    output_dir.mkdir(parents=True)
    prediction_path = output_dir / "predictions.parquet"
    pq.write_table(
        pa.Table.from_pandas(frame, preserve_index=False),
        prediction_path,
        compression="zstd",
    )
    manifest = {
        "state": "SUCCESS",
        "scoring_run_id": run_id,
        "started_at_utc": started.isoformat(),
        "completed_at_utc": scored_at.isoformat(),
        "observation_dates": dates,
        "row_count": len(frame),
        "unique_transaction_ids": int(frame["TransactionID"].nunique()),
        "positive_predictions": int(frame["predicted_label"].sum()),
        "decision_threshold": threshold,
        "model_run_id": plan.model.run_id,
        "model_version": plan.model.model_version,
        "feature_table_version": plan.model.feature_table_version,
        "feature_runs": run_by_date,
        "model_catalog_generation": plan.model_catalog_generation,
        "feature_catalog_generation": plan.feature_catalog_generation,
        "feature_contract": {"raw": 15, "pit": 20, "pit_missing": 20, "total": 55},
        "preprocessing_sha256": _sha256(preprocessing_artifact_path),
        "training_dataset_manifest_sha256": _sha256(training_dataset_manifest_path),
        "model_sha256": _sha256(model_path),
        "prediction_object": str(prediction_path),
        "prediction_sha256": _sha256(prediction_path),
    }
    manifest_path = output_dir / "scoring_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build a 55-column scoring dataset and infer fraud"
    )
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--storage-prefix", default="published")
    parser.add_argument("--observation-date", action="append")
    parser.add_argument("--processing-date")
    parser.add_argument("--rolling-days", type=int, default=3)
    parser.add_argument("--start-date")
    parser.add_argument("--end-date")
    parser.add_argument("--silver-source-glob", required=True)
    parser.add_argument("--published-mount-root", type=Path, required=True)
    parser.add_argument("--model-path", type=Path)
    parser.add_argument("--preprocessing-artifact", type=Path)
    parser.add_argument("--training-dataset-manifest", type=Path)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--scoring-run-id")
    parser.add_argument("--bigquery-project")
    parser.add_argument("--bigquery-dataset")
    args = parser.parse_args(argv)
    try:
        observation_dates = resolve_observation_dates(
            explicit_dates=args.observation_date,
            processing_date=args.processing_date,
            rolling_days=args.rolling_days,
            start_date=args.start_date,
            end_date=args.end_date,
        )
    except (ScoringError, ValueError) as exc:
        parser.error(str(exc))
    plan = resolve_scoring_inputs(
        GCSObjectStore(args.bucket, args.storage_prefix),
        observation_dates=observation_dates,
        storage_prefix=args.storage_prefix,
    )
    if bool(args.bigquery_project) != bool(args.bigquery_dataset):
        parser.error("--bigquery-project and --bigquery-dataset must be provided together")
    result = score_resolved_partitions(
        plan=plan,
        silver_source_glob=args.silver_source_glob,
        published_mount_root=args.published_mount_root,
        model_path=args.model_path,
        preprocessing_artifact_path=args.preprocessing_artifact,
        training_dataset_manifest_path=args.training_dataset_manifest,
        output_root=args.output_root,
        scoring_run_id=args.scoring_run_id,
    )
    if args.bigquery_project:
        prediction_path = Path(result["prediction_object"])
        mount_base = args.published_mount_root.parent
        relative_prediction = prediction_path.relative_to(mount_base)
        manifest_path = prediction_path.parent / "scoring_manifest.json"
        relative_manifest = manifest_path.relative_to(mount_base)
        result["bigquery"] = publish_scoring_run(
            result,
            project_id=args.bigquery_project,
            dataset_id=args.bigquery_dataset,
            prediction_uri=f"gs://{args.bucket}/{relative_prediction.as_posix()}",
            manifest_uri=f"gs://{args.bucket}/{relative_manifest.as_posix()}",
        )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
