"""Idempotently publish one successful scoring run to BigQuery."""

from __future__ import annotations

import re
from typing import Any


class BigQueryServingError(ValueError):
    """Raised when a scoring manifest cannot be safely published."""


def _identifier(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", value):
        raise BigQueryServingError(f"invalid BigQuery identifier: {value}")
    return value


def _assert_quality_passed(
    *, expected_date_count: int, quality_row_count: int, passed_date_count: int
) -> None:
    if quality_row_count != expected_date_count or passed_date_count != expected_date_count:
        raise BigQueryServingError(
            "refusing to activate scoring run because quality checks did not pass "
            f"for every date: expected={expected_date_count}, "
            f"quality_rows={quality_row_count}, passed={passed_date_count}"
        )


def publish_scoring_run(
    manifest: dict[str, Any],
    *,
    project_id: str,
    dataset_id: str,
    prediction_uri: str,
    manifest_uri: str,
) -> dict[str, Any]:
    """Publish a scoring run and activate each date only after quality passes."""

    from google.cloud import bigquery

    project = _identifier(project_id)
    dataset = _identifier(dataset_id)
    run_id = str(manifest["scoring_run_id"])
    if manifest.get("state") != "SUCCESS" or not run_id:
        raise BigQueryServingError("only a successful named scoring run may be published")
    client = bigquery.Client(project=project)
    table = f"{project}.{dataset}.daily_scores"
    parameters = [bigquery.ScalarQueryParameter("run_id", "STRING", run_id)]
    count = list(
        client.query(
            f"SELECT COUNT(*) AS n FROM `{table}` WHERE scoring_run_id=@run_id",
            job_config=bigquery.QueryJobConfig(query_parameters=parameters),
        ).result()
    )[0].n
    status = "ALREADY_PUBLISHED"
    if count == 0:
        load_config = bigquery.LoadJobConfig(
            source_format=bigquery.SourceFormat.PARQUET,
            write_disposition=bigquery.WriteDisposition.WRITE_APPEND,
        )
        client.load_table_from_uri(
            prediction_uri,
            table,
            job_id=f"load_{re.sub(r'[^A-Za-z0-9_]', '_', run_id)}",
            job_config=load_config,
            location="asia-southeast1",
        ).result()
        status = "PUBLISHED"

    dates = list(manifest["observation_dates"])
    run_sql = f"""
    MERGE `{project}.{dataset}.scoring_runs` T
    USING (SELECT
      @run_id AS scoring_run_id, @state AS state,
      TIMESTAMP(@started) AS started_at_utc, TIMESTAMP(@completed) AS completed_at_utc,
      DATE(@start_date) AS observation_start, DATE(@end_date) AS observation_end,
      @row_count AS row_count, @unique_ids AS unique_transaction_ids,
      @positives AS positive_predictions, @model_version AS model_version,
      @model_run_id AS model_run_id, @feature_version AS feature_version,
      @prediction_sha AS prediction_sha256, @manifest_uri AS manifest_uri) S
    ON T.scoring_run_id=S.scoring_run_id WHEN NOT MATCHED THEN INSERT ROW
    """
    run_params = [
        bigquery.ScalarQueryParameter("run_id", "STRING", run_id),
        bigquery.ScalarQueryParameter("state", "STRING", manifest["state"]),
        bigquery.ScalarQueryParameter("started", "STRING", manifest["started_at_utc"]),
        bigquery.ScalarQueryParameter("completed", "STRING", manifest["completed_at_utc"]),
        bigquery.ScalarQueryParameter("start_date", "STRING", min(dates)),
        bigquery.ScalarQueryParameter("end_date", "STRING", max(dates)),
        bigquery.ScalarQueryParameter("row_count", "INT64", manifest["row_count"]),
        bigquery.ScalarQueryParameter(
            "unique_ids", "INT64", manifest["unique_transaction_ids"]
        ),
        bigquery.ScalarQueryParameter(
            "positives", "INT64", manifest["positive_predictions"]
        ),
        bigquery.ScalarQueryParameter("model_version", "INT64", manifest["model_version"]),
        bigquery.ScalarQueryParameter("model_run_id", "STRING", manifest["model_run_id"]),
        bigquery.ScalarQueryParameter(
            "feature_version", "INT64", manifest["feature_table_version"]
        ),
        bigquery.ScalarQueryParameter(
            "prediction_sha", "STRING", manifest["prediction_sha256"]
        ),
        bigquery.ScalarQueryParameter("manifest_uri", "STRING", manifest_uri),
    ]
    client.query(
        run_sql, job_config=bigquery.QueryJobConfig(query_parameters=run_params)
    ).result()

    quality_sql = f"""
    MERGE `{project}.{dataset}.quality_summary` T
    USING (SELECT observation_date, scoring_run_id, COUNT(*) AS input_rows,
      COUNT(*) AS output_rows, COUNT(DISTINCT TransactionID) AS unique_transaction_ids,
      COUNTIF(predicted_label=1) AS positive_predictions,
      MIN(fraud_score) AS min_fraud_score, MAX(fraud_score) AS max_fraud_score,
      COUNTIF(fraud_score IS NULL) AS null_score_count,
      IF(COUNT(*)>0 AND COUNT(*)=COUNT(DISTINCT TransactionID)
         AND COUNTIF(fraud_score IS NULL OR fraud_score<0 OR fraud_score>1)=0,
         'PASS','FAIL') AS status, CURRENT_TIMESTAMP() AS checked_at_utc
      FROM `{table}` WHERE scoring_run_id=@run_id
      GROUP BY observation_date, scoring_run_id) S
    ON T.observation_date=S.observation_date AND T.scoring_run_id=S.scoring_run_id
    WHEN NOT MATCHED THEN INSERT ROW
    """
    client.query(
        quality_sql,
        job_config=bigquery.QueryJobConfig(
            query_parameters=[
                bigquery.ScalarQueryParameter("run_id", "STRING", run_id),
            ]
        ),
    ).result()

    quality_result = list(
        client.query(
            f"""
            SELECT COUNT(*) AS quality_rows, COUNTIF(status='PASS') AS passed_dates
            FROM `{project}.{dataset}.quality_summary`
            WHERE scoring_run_id=@run_id
            """,
            job_config=bigquery.QueryJobConfig(query_parameters=parameters),
        ).result()
    )[0]
    _assert_quality_passed(
        expected_date_count=len(dates),
        quality_row_count=int(quality_result.quality_rows),
        passed_date_count=int(quality_result.passed_dates),
    )

    active_sql = f"""
    MERGE `{project}.{dataset}.active_score_partitions` T
    USING (
      SELECT observation_date, @run_id AS active_scoring_run_id,
        ANY_VALUE(feature_run_id) AS feature_run_id,
        @model_run_id AS model_run_id, @model_version AS model_version,
        @feature_version AS feature_version, CURRENT_TIMESTAMP() AS activated_at_utc,
        'successful scoring run with all quality checks PASS' AS activation_reason
      FROM `{table}`
      WHERE scoring_run_id=@run_id
      GROUP BY observation_date
    ) S
    ON T.observation_date=S.observation_date
    WHEN MATCHED THEN UPDATE SET
      active_scoring_run_id=S.active_scoring_run_id,
      feature_run_id=S.feature_run_id,
      model_run_id=S.model_run_id,
      model_version=S.model_version,
      feature_version=S.feature_version,
      activated_at_utc=S.activated_at_utc,
      activation_reason=S.activation_reason
    WHEN NOT MATCHED THEN INSERT ROW
    """
    active_parameters = [
        bigquery.ScalarQueryParameter("run_id", "STRING", run_id),
        bigquery.ScalarQueryParameter("model_run_id", "STRING", manifest["model_run_id"]),
        bigquery.ScalarQueryParameter("model_version", "INT64", manifest["model_version"]),
        bigquery.ScalarQueryParameter(
            "feature_version", "INT64", manifest["feature_table_version"]
        ),
    ]
    client.query(
        active_sql,
        job_config=bigquery.QueryJobConfig(query_parameters=active_parameters),
    ).result()
    return {
        "status": status,
        "scoring_run_id": run_id,
        "rows": int(manifest["row_count"]),
        "active_partition_dates": sorted(dates),
    }
