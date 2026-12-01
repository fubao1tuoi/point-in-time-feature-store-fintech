resource "google_project_iam_member" "workflow_log_writer" {
  project = var.project_id
  role    = "roles/logging.logWriter"
  member  = "serviceAccount:${google_service_account.workflow.email}"
}

resource "google_cloud_run_v2_job_iam_member" "workflow_incremental_job_developer" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_job.incremental_features.name
  role     = "roles/run.developer"
  member   = "serviceAccount:${google_service_account.workflow.email}"
}

resource "google_cloud_run_v2_job_iam_member" "workflow_scoring_job_developer" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_job.fraud_scoring.name
  role     = "roles/run.developer"
  member   = "serviceAccount:${google_service_account.workflow.email}"
}

# Workflows waits for the long-running Cloud Run operation after starting a job.
# Job-level run.developer allows the override execution, while operations are a
# project-level resource and require run.operations.get from Cloud Run Viewer.
resource "google_project_iam_member" "workflow_run_viewer" {
  project = var.project_id
  role    = "roles/run.viewer"
  member  = "serviceAccount:${google_service_account.workflow.email}"
}

resource "google_workflows_workflow" "daily_pipeline" {
  project         = var.project_id
  name            = var.workflow_name
  region          = var.region
  description     = "PIT features, fraud scoring, BigQuery serving and parameterized backfill"
  service_account = google_service_account.workflow.id
  labels          = local.labels

  source_contents = templatefile("${path.module}/workflows/pit_daily_pipeline.yaml.tftpl", {
    project_id       = var.project_id
    region           = var.region
    job_name         = google_cloud_run_v2_job.incremental_features.name
    scoring_job_name = google_cloud_run_v2_job.fraud_scoring.name
    bucket_name      = var.data_bucket_name
    bigquery_dataset = var.bigquery_dataset_id
    feature_version  = 1
  })

  depends_on = [
    google_project_service.required["workflows.googleapis.com"],
    google_cloud_run_v2_job_iam_member.workflow_incremental_job_developer,
    google_cloud_run_v2_job_iam_member.workflow_scoring_job_developer,
    google_project_iam_member.workflow_log_writer,
    google_project_iam_member.workflow_run_viewer,
  ]
}

resource "google_project_iam_member" "scheduler_workflow_invoker" {
  project = var.project_id
  role    = "roles/workflows.invoker"
  member  = "serviceAccount:${google_service_account.scheduler.email}"
}

resource "google_cloud_scheduler_job" "daily_trigger" {
  project          = var.project_id
  region           = var.region
  name             = var.scheduler_name
  description      = "Trigger the rolling three-day PIT workflow once per UTC day"
  schedule         = var.scheduler_schedule
  time_zone        = "UTC"
  paused           = var.scheduler_paused
  attempt_deadline = "320s"

  retry_config {
    retry_count          = 1
    min_backoff_duration = "30s"
    max_backoff_duration = "300s"
  }

  http_target {
    http_method = "POST"
    uri         = "https://workflowexecutions.googleapis.com/v1/projects/${var.project_id}/locations/${var.region}/workflows/${google_workflows_workflow.daily_pipeline.name}/executions"
    headers     = { "Content-Type" = "application/json" }
    body = base64encode(jsonencode({
      argument = jsonencode(merge(
        { mode = "daily" },
        var.scheduler_processing_date_override == null ? {} : {
          processing_date = var.scheduler_processing_date_override
          requested_by    = "cloud-scheduler-manual-acceptance"
          reason          = "historical scheduler acceptance test"
        }
      ))
    }))

    oauth_token {
      service_account_email = google_service_account.scheduler.email
      scope                 = "https://www.googleapis.com/auth/cloud-platform"
    }
  }

  depends_on = [
    google_project_service.required["cloudscheduler.googleapis.com"],
    google_project_iam_member.scheduler_workflow_invoker,
  ]
}
