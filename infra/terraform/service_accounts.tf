resource "google_service_account" "runner" {
  project         = var.project_id
  account_id      = var.runner_service_account_id
  display_name    = "PIT Feature Store Cloud Run Runner"
  description     = "Runtime identity for PIT Feature Store Cloud Run Jobs"
  disabled        = false
  deletion_policy = "PREVENT"

  lifecycle {
    prevent_destroy = true
  }

  depends_on = [google_project_service.required["iam.googleapis.com"]]
}

resource "google_service_account" "builder" {
  project         = var.project_id
  account_id      = var.builder_service_account_id
  display_name    = "PIT Feature Store Cloud Build Builder"
  description     = "Builds and publishes PIT Feature Store container images"
  disabled        = false
  deletion_policy = "PREVENT"

  lifecycle {
    prevent_destroy = true
  }

  depends_on = [google_project_service.required["iam.googleapis.com"]]
}
