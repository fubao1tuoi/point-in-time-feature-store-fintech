resource "google_storage_bucket" "data" {
  project                     = var.project_id
  name                        = var.data_bucket_name
  location                    = upper(var.region)
  storage_class               = "STANDARD"
  force_destroy               = false
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  deletion_policy             = "PREVENT"

  versioning {
    enabled = true
  }

  soft_delete_policy {
    retention_duration_seconds = 604800
  }

  lifecycle_rule {
    action {
      type = "Delete"
    }
    condition {
      days_since_noncurrent_time = 7
      num_newer_versions         = 1
    }
  }

  lifecycle_rule {
    action {
      type = "Delete"
    }
    condition {
      age = 7
      # Preserve the existing Cloud Storage lifecycle semantics imported from GCP.
      with_state = "ANY"
      matches_prefix = [
        "failed/",
        "staging/",
        "tmp/",
      ]
    }
  }

  lifecycle {
    prevent_destroy = true
  }

  depends_on = [google_project_service.required["storage.googleapis.com"]]
}
