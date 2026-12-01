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

resource "google_cloud_run_v2_job" "incremental_features" {
  project             = var.project_id
  name                = var.incremental_features_job_name
  location            = var.region
  deletion_protection = true
  labels              = merge(local.labels, { stage = "incremental-features" })

  template {
    task_count = 1
    labels     = merge(local.labels, { stage = "incremental-features" })

    template {
      service_account = google_service_account.runner.email
      max_retries     = 0
      timeout         = "21600s"

      containers {
        name    = "pipeline"
        image   = var.features_image
        command = ["run-incremental-features"]
        args    = ["--help"]

        resources {
          limits = {
            cpu    = "8"
            memory = "32Gi"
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

        volume_mounts {
          name       = "pit-data"
          mount_path = "/app/data"
        }
      }

      volumes {
        name = "pit-data"
        gcs {
          bucket    = var.data_bucket_name
          read_only = false
        }
      }
    }
  }

  lifecycle {
    prevent_destroy = true
    ignore_changes  = [client, client_version]
  }

  depends_on = [
    google_project_service.required["run.googleapis.com"],
    google_storage_bucket_iam_member.runner_data_object_user,
  ]
}

resource "google_cloud_run_v2_job" "fraud_scoring" {
  project             = var.project_id
  name                = var.scoring_job_name
  location            = var.region
  deletion_protection = true
  labels              = merge(local.labels, { stage = "fraud-scoring" })

  template {
    task_count = 1
    labels     = merge(local.labels, { stage = "fraud-scoring" })

    template {
      service_account = google_service_account.runner.email
      max_retries     = 0
      timeout         = "3600s"

      containers {
        name    = "pipeline"
        image   = var.features_image
        command = ["score-fraud"]
        args    = ["--help"]

        resources {
          limits = {
            cpu    = "4"
            memory = "16Gi"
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

        volume_mounts {
          name       = "pit-data"
          mount_path = "/app/data"
        }
      }

      volumes {
        name = "pit-data"
        gcs {
          bucket    = var.data_bucket_name
          read_only = false
        }
      }
    }
  }

  lifecycle {
    prevent_destroy = true
    ignore_changes  = [client, client_version]
  }

  depends_on = [
    google_project_service.required["run.googleapis.com"],
    google_storage_bucket_iam_member.runner_data_object_user,
  ]
}
