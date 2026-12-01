output "data_bucket_uri" {
  description = "Private PIT data bucket URI."
  value       = google_storage_bucket.data.url
}

output "artifact_registry_uri" {
  description = "Artifact Registry Docker repository URI."
  value       = google_artifact_registry_repository.pipeline.registry_uri
}

output "runner_service_account_email" {
  description = "Cloud Run runtime identity."
  value       = google_service_account.runner.email
}

output "builder_service_account_email" {
  description = "Cloud Build identity."
  value       = google_service_account.builder.email
}

output "features_job_id" {
  description = "Managed Cloud Run feature job resource ID."
  value       = google_cloud_run_v2_job.features.id
}

output "incremental_features_job_id" {
  description = "Rolling daily/backfill Cloud Run Job resource ID."
  value       = google_cloud_run_v2_job.incremental_features.id
}

output "fraud_scoring_job_id" {
  description = "Cloud Run fraud scoring job resource ID."
  value       = google_cloud_run_v2_job.fraud_scoring.id
}

output "bigquery_dataset_id" {
  description = "BigQuery operations dataset."
  value       = google_bigquery_dataset.operations.dataset_id
}

output "monitoring_dashboard_id" {
  description = "Cloud Monitoring dashboard resource ID."
  value       = google_monitoring_dashboard.pipeline.id
}

output "daily_workflow_id" {
  description = "Rolling daily/backfill Workflow resource ID."
  value       = google_workflows_workflow.daily_pipeline.id
}

output "daily_scheduler_name" {
  description = "Paused-by-default daily Scheduler trigger."
  value       = google_cloud_scheduler_job.daily_trigger.name
}
