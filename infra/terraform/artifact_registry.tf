resource "google_artifact_registry_repository" "pipeline" {
  project         = var.project_id
  location        = var.region
  repository_id   = var.artifact_repository_id
  description     = "Docker images for PIT Feature Store pipeline"
  format          = "DOCKER"
  mode            = "STANDARD_REPOSITORY"
  labels          = local.labels
  deletion_policy = "PREVENT"

  docker_config {
    immutable_tags = true
  }

  lifecycle {
    prevent_destroy = true
  }

  depends_on = [google_project_service.required["artifactregistry.googleapis.com"]]
}
