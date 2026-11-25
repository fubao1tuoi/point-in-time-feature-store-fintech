locals {
  required_services = toset([
    "artifactregistry.googleapis.com",
    "bigquery.googleapis.com",
    "cloudbuild.googleapis.com",
    "cloudresourcemanager.googleapis.com",
    "cloudscheduler.googleapis.com",
    "iam.googleapis.com",
    "logging.googleapis.com",
    "monitoring.googleapis.com",
    "orgpolicy.googleapis.com",
    "run.googleapis.com",
    "serviceusage.googleapis.com",
    "storage.googleapis.com",
    "workflowexecutions.googleapis.com",
    "workflows.googleapis.com",
  ])

  labels = {
    application = "pit-feature-store"
    environment = var.environment
  }

  runner_email  = "${var.runner_service_account_id}@${var.project_id}.iam.gserviceaccount.com"
  builder_email = "${var.builder_service_account_id}@${var.project_id}.iam.gserviceaccount.com"
}
