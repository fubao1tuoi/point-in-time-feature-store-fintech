terraform {
  required_version = ">= 1.14.0, < 2.0.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.0"
    }
  }

  # Backend values are supplied from backend.dev.hcl during terraform init.
  # State must never be committed to Git or stored in the data bucket.
  backend "gcs" {}
}
