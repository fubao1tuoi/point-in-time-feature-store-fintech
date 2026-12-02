resource "google_bigquery_dataset" "operations" {
  project                    = var.project_id
  dataset_id                 = var.bigquery_dataset_id
  friendly_name              = "PIT Feature Store Operations"
  description                = "Versioned fraud scores, scoring runs and data-quality summaries."
  location                   = var.region
  delete_contents_on_destroy = false
  max_time_travel_hours      = 168
  labels                     = local.labels

  depends_on = [google_project_service.required["bigquery.googleapis.com"]]
}

resource "google_bigquery_table" "daily_scores" {
  project             = var.project_id
  dataset_id          = google_bigquery_dataset.operations.dataset_id
  table_id            = "daily_scores"
  description         = "One versioned fraud score per transaction and scoring run."
  deletion_protection = true

  time_partitioning {
    type  = "DAY"
    field = "observation_date"
  }
  clustering = ["predicted_label", "model_version", "scoring_run_id"]

  schema = jsonencode([
    { name = "TransactionID", type = "INT64", mode = "NULLABLE" },
    { name = "prediction_time", type = "TIMESTAMP", mode = "NULLABLE" },
    { name = "observation_date", type = "DATE", mode = "NULLABLE" },
    { name = "fraud_score", type = "FLOAT64", mode = "NULLABLE" },
    { name = "predicted_label", type = "INT64", mode = "NULLABLE" },
    { name = "threshold", type = "FLOAT64", mode = "NULLABLE" },
    { name = "model_version", type = "INT64", mode = "NULLABLE" },
    { name = "model_run_id", type = "STRING", mode = "NULLABLE" },
    { name = "feature_version", type = "INT64", mode = "NULLABLE" },
    { name = "feature_run_id", type = "STRING", mode = "NULLABLE" },
    { name = "scoring_run_id", type = "STRING", mode = "NULLABLE" },
    { name = "scored_at_utc", type = "TIMESTAMP", mode = "NULLABLE" },
  ])
}

resource "google_bigquery_table" "scoring_runs" {
  project             = var.project_id
  dataset_id          = google_bigquery_dataset.operations.dataset_id
  table_id            = "scoring_runs"
  description         = "One audit row per immutable scoring execution."
  deletion_protection = true

  time_partitioning {
    type  = "DAY"
    field = "started_at_utc"
  }
  clustering = ["state", "model_version"]

  schema = jsonencode([
    { name = "scoring_run_id", type = "STRING", mode = "REQUIRED" },
    { name = "state", type = "STRING", mode = "REQUIRED" },
    { name = "started_at_utc", type = "TIMESTAMP", mode = "REQUIRED" },
    { name = "completed_at_utc", type = "TIMESTAMP", mode = "NULLABLE" },
    { name = "observation_start", type = "DATE", mode = "REQUIRED" },
    { name = "observation_end", type = "DATE", mode = "REQUIRED" },
    { name = "row_count", type = "INT64", mode = "REQUIRED" },
    { name = "unique_transaction_ids", type = "INT64", mode = "REQUIRED" },
    { name = "positive_predictions", type = "INT64", mode = "REQUIRED" },
    { name = "model_version", type = "INT64", mode = "REQUIRED" },
    { name = "model_run_id", type = "STRING", mode = "REQUIRED" },
    { name = "feature_version", type = "INT64", mode = "REQUIRED" },
    { name = "prediction_sha256", type = "STRING", mode = "REQUIRED" },
    { name = "manifest_uri", type = "STRING", mode = "REQUIRED" },
  ])
}

resource "google_bigquery_table" "quality_summary" {
  project             = var.project_id
  dataset_id          = google_bigquery_dataset.operations.dataset_id
  table_id            = "quality_summary"
  description         = "Reconciliation and score-distribution checks for each observation date."
  deletion_protection = true

  time_partitioning {
    type  = "DAY"
    field = "observation_date"
  }
  clustering = ["status", "scoring_run_id"]

  schema = jsonencode([
    { name = "observation_date", type = "DATE", mode = "REQUIRED" },
    { name = "scoring_run_id", type = "STRING", mode = "REQUIRED" },
    { name = "input_rows", type = "INT64", mode = "REQUIRED" },
    { name = "output_rows", type = "INT64", mode = "REQUIRED" },
    { name = "unique_transaction_ids", type = "INT64", mode = "REQUIRED" },
    { name = "positive_predictions", type = "INT64", mode = "REQUIRED" },
    { name = "min_fraud_score", type = "FLOAT64", mode = "REQUIRED" },
    { name = "max_fraud_score", type = "FLOAT64", mode = "REQUIRED" },
    { name = "null_score_count", type = "INT64", mode = "REQUIRED" },
    { name = "status", type = "STRING", mode = "REQUIRED" },
    { name = "checked_at_utc", type = "TIMESTAMP", mode = "REQUIRED" },
  ])
}

resource "google_bigquery_table" "active_score_partitions" {
  project             = var.project_id
  dataset_id          = google_bigquery_dataset.operations.dataset_id
  table_id            = "active_score_partitions"
  description         = "One active scoring run pointer per observation date."
  deletion_protection = true

  schema = jsonencode([
    { name = "observation_date", type = "DATE", mode = "REQUIRED" },
    { name = "active_scoring_run_id", type = "STRING", mode = "REQUIRED" },
    { name = "feature_run_id", type = "STRING", mode = "REQUIRED" },
    { name = "model_run_id", type = "STRING", mode = "REQUIRED" },
    { name = "model_version", type = "INT64", mode = "REQUIRED" },
    { name = "feature_version", type = "INT64", mode = "REQUIRED" },
    { name = "activated_at_utc", type = "TIMESTAMP", mode = "REQUIRED" },
    { name = "activation_reason", type = "STRING", mode = "REQUIRED" },
  ])
}

resource "google_bigquery_table" "active_daily_scores" {
  project             = var.project_id
  dataset_id          = google_bigquery_dataset.operations.dataset_id
  table_id            = "active_daily_scores"
  description         = "Consumer view exposing only the active scoring run for each date."
  deletion_protection = true

  view {
    use_legacy_sql = false
    query          = <<-SQL
      SELECT scores.*
      FROM `${var.project_id}.${var.bigquery_dataset_id}.daily_scores` AS scores
      JOIN `${var.project_id}.${var.bigquery_dataset_id}.active_score_partitions` AS active
        ON scores.observation_date = active.observation_date
       AND scores.scoring_run_id = active.active_scoring_run_id
    SQL
  }

  depends_on = [
    google_bigquery_table.daily_scores,
    google_bigquery_table.active_score_partitions,
  ]
}

resource "google_bigquery_dataset_iam_member" "runner_data_editor" {
  project    = var.project_id
  dataset_id = google_bigquery_dataset.operations.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${google_service_account.runner.email}"
}

resource "google_project_iam_member" "runner_bigquery_job_user" {
  project = var.project_id
  role    = "roles/bigquery.jobUser"
  member  = "serviceAccount:${google_service_account.runner.email}"
}
