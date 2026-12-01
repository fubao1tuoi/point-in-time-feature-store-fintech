variable "project_id" {
  description = "Existing Google Cloud project ID."
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", var.project_id))
    error_message = "project_id must be a valid Google Cloud project ID."
  }
}

variable "region" {
  description = "Primary region for storage, Artifact Registry and Cloud Run."
  type        = string
  default     = "asia-southeast1"
}

variable "environment" {
  description = "Deployment environment label."
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be dev, staging or prod."
  }
}

variable "data_bucket_name" {
  description = "Existing private bucket used by the PIT data platform."
  type        = string
}

variable "bigquery_dataset_id" {
  description = "BigQuery dataset for scores and operational evidence."
  type        = string
  default     = "pit_feature_store_ops"
}

variable "monitoring_alert_email" {
  description = "Email notification target for pipeline alerts; empty disables email delivery."
  type        = string
  default     = ""
}

variable "cloud_build_source_bucket_name" {
  description = "Existing bucket automatically created by gcloud builds submit."
  type        = string
}

variable "artifact_repository_id" {
  description = "Existing Artifact Registry Docker repository ID."
  type        = string
  default     = "pit-feature-store"
}

variable "runner_service_account_id" {
  description = "Runtime service account ID for Cloud Run Jobs."
  type        = string
  default     = "pit-runner-dev"
}

variable "builder_service_account_id" {
  description = "Build service account ID for Cloud Build."
  type        = string
  default     = "pit-builder-dev"
}

variable "features_job_name" {
  description = "Existing Cloud Run feature job name."
  type        = string
  default     = "pit-features"
}

variable "features_image" {
  description = "Immutable Artifact Registry image URI pinned by sha256 digest."
  type        = string

  validation {
    condition     = can(regex("@sha256:[0-9a-f]{64}$", var.features_image))
    error_message = "features_image must be pinned by an immutable sha256 digest."
  }
}

variable "incremental_features_job_name" {
  description = "Cloud Run Job used by daily rolling and manual backfill workflows."
  type        = string
  default     = "pit-features-incremental"
}

variable "scoring_job_name" {
  description = "Cloud Run Job name for daily fraud scoring."
  type        = string
  default     = "pit-fraud-scoring"
}

variable "workflow_name" {
  description = "Daily/backfill feature workflow name."
  type        = string
  default     = "pit-daily-pipeline"
}

variable "scheduler_name" {
  description = "Daily Cloud Scheduler trigger name."
  type        = string
  default     = "pit-daily-trigger"
}

variable "scheduler_schedule" {
  description = "UTC cron schedule for the rolling three-day pipeline."
  type        = string
  default     = "30 0 * * *"
}

variable "scheduler_paused" {
  description = "Keep the automatic trigger paused until manual workflow acceptance passes."
  type        = bool
  default     = true
}

variable "scheduler_processing_date_override" {
  description = "Optional historical UTC processing date used only for manual Scheduler acceptance with the static dataset."
  type        = string
  default     = null

  validation {
    condition     = var.scheduler_processing_date_override == null || can(regex("^\\d{4}-\\d{2}-\\d{2}$", var.scheduler_processing_date_override))
    error_message = "scheduler_processing_date_override must be null or YYYY-MM-DD."
  }
}
