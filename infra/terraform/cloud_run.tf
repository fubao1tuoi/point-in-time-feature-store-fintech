resource "google_cloud_run_v2_job" "features" {
  project             = var.project_id
  name                = var.features_job_name
  location            = var.region
  deletion_protection = true
  labels              = local.labels

  template {
    task_count = 1
    labels     = local.labels

    template {
      service_account = google_service_account.runner.email
      max_retries     = 0
      timeout         = "600s"

      containers {
        image = var.features_image

        resources {
          limits = {
            cpu    = "1"
            memory = "1Gi"
          }
        }

        env {
          name  = "GCP_PROJECT_ID"
          value = var.project_id
        }
        env {
          name  = "GCP_REGION"
          value = var.region
        }
        env {
          name  = "GCP_DATA_BUCKET"
          value = var.data_bucket_name
        }
        env {
          name  = "PIT_DATA_ROOT"
          value = "/mnt/pit-data"
        }
      }
    }
  }

  lifecycle {
    prevent_destroy = true
    # These fields identify the client that last updated the job. They are
    # operational metadata written by gcloud, not part of the desired job contract.
    ignore_changes = [client, client_version]
  }

  depends_on = [
    google_project_service.required["run.googleapis.com"],
    google_storage_bucket_iam_member.runner_data_object_user,
  ]
}
