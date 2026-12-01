resource "google_monitoring_notification_channel" "email" {
  count        = var.monitoring_alert_email == "" ? 0 : 1
  project      = var.project_id
  display_name = "PIT Feature Store owner email"
  type         = "email"
  labels = {
    email_address = var.monitoring_alert_email
  }
  enabled = true
}

resource "google_logging_metric" "pipeline_failures" {
  project = var.project_id
  name    = "pit_pipeline_failures"
  filter  = <<-EOT
    resource.type="cloud_run_job"
    resource.labels.job_name=~"pit-.*"
    severity>=ERROR
  EOT
  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
  }
}

resource "google_logging_metric" "missing_partitions" {
  project = var.project_id
  name    = "pit_missing_partitions"
  filter  = <<-EOT
    resource.type="cloud_run_job"
    resource.labels.job_name=~"pit-.*"
    (textPayload=~"no partition|missing.*partition" OR jsonPayload.message=~"no partition|missing.*partition")
  EOT
  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
  }
}

resource "google_logging_metric" "oom_failures" {
  project = var.project_id
  name    = "pit_oom_failures"
  filter  = <<-EOT
    resource.type="cloud_run_job"
    resource.labels.job_name=~"pit-.*"
    (textPayload=~"memory limit was reached|out of memory|OOM" OR jsonPayload.message=~"memory limit was reached|out of memory|OOM")
  EOT
  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
  }
}

locals {
  monitoring_channels = [for channel in google_monitoring_notification_channel.email : channel.name]
}

resource "google_monitoring_alert_policy" "pipeline_failure" {
  project      = var.project_id
  display_name = "PIT pipeline Cloud Run failure"
  combiner     = "OR"
  enabled      = true

  conditions {
    display_name = "At least one ERROR log in a PIT Cloud Run Job"
    condition_threshold {
      filter          = "resource.type=\"cloud_run_job\" AND metric.type=\"logging.googleapis.com/user/${google_logging_metric.pipeline_failures.name}\""
      comparison      = "COMPARISON_GT"
      threshold_value = 0
      duration        = "0s"
      aggregations {
        alignment_period   = "60s"
        per_series_aligner = "ALIGN_SUM"
      }
    }
  }
  notification_channels = local.monitoring_channels
  alert_strategy {
    auto_close = "1800s"
  }
  documentation {
    content   = "A PIT Cloud Run Job emitted an ERROR. Inspect the execution logs before retrying or publishing."
    mime_type = "text/markdown"
  }
}

resource "google_monitoring_alert_policy" "missing_partition" {
  project      = var.project_id
  display_name = "PIT feature partition missing"
  combiner     = "OR"
  enabled      = true

  conditions {
    display_name = "Resolver could not find a required active partition"
    condition_threshold {
      filter          = "resource.type=\"cloud_run_job\" AND metric.type=\"logging.googleapis.com/user/${google_logging_metric.missing_partitions.name}\""
      comparison      = "COMPARISON_GT"
      threshold_value = 0
      duration        = "0s"
      aggregations {
        alignment_period   = "60s"
        per_series_aligner = "ALIGN_SUM"
      }
    }
  }
  notification_channels = local.monitoring_channels
  alert_strategy {
    auto_close = "1800s"
  }
}

resource "google_monitoring_alert_policy" "oom" {
  project      = var.project_id
  display_name = "PIT Cloud Run out of memory"
  combiner     = "OR"
  enabled      = true

  conditions {
    display_name = "Cloud Run reported memory exhaustion"
    condition_threshold {
      filter          = "resource.type=\"cloud_run_job\" AND metric.type=\"logging.googleapis.com/user/${google_logging_metric.oom_failures.name}\""
      comparison      = "COMPARISON_GT"
      threshold_value = 0
      duration        = "0s"
      aggregations {
        alignment_period   = "60s"
        per_series_aligner = "ALIGN_SUM"
      }
    }
  }
  notification_channels = local.monitoring_channels
  alert_strategy {
    auto_close = "1800s"
  }
}

resource "google_monitoring_alert_policy" "high_memory" {
  project      = var.project_id
  display_name = "PIT Cloud Run high memory utilization"
  combiner     = "OR"
  enabled      = true

  conditions {
    display_name = "P99 memory utilization above 90% for five minutes"
    condition_threshold {
      filter = join(" AND ", [
        "resource.type=\"cloud_run_job\"",
        "metric.type=\"run.googleapis.com/container/memory/utilizations\"",
      ])
      comparison      = "COMPARISON_GT"
      threshold_value = 0.9
      duration        = "300s"
      aggregations {
        alignment_period     = "60s"
        per_series_aligner   = "ALIGN_PERCENTILE_99"
        cross_series_reducer = "REDUCE_MAX"
        group_by_fields      = ["resource.label.job_name"]
      }
    }
  }
  notification_channels = local.monitoring_channels
  alert_strategy {
    auto_close = "1800s"
  }
}

resource "google_monitoring_dashboard" "pipeline" {
  project = var.project_id
  dashboard_json = jsonencode({
    displayName = "PIT Feature Store — Cloud Run Operations"
    mosaicLayout = {
      columns = 12
      tiles = [
        {
          xPos = 0, yPos = 0, width = 6, height = 4
          widget = {
            title = "Completed executions by result"
            xyChart = {
              dataSets = [{
                plotType = "STACKED_BAR"
                timeSeriesQuery = {
                  timeSeriesFilter = {
                    filter = "resource.type=\"cloud_run_job\" AND metric.type=\"run.googleapis.com/job/completed_execution_count\""
                    aggregation = {
                      alignmentPeriod    = "60s"
                      perSeriesAligner   = "ALIGN_SUM"
                      crossSeriesReducer = "REDUCE_SUM"
                      groupByFields      = ["resource.label.job_name", "metric.label.result"]
                    }
                  }
                }
              }]
              yAxis = { label = "executions", scale = "LINEAR" }
            }
          }
        },
        {
          xPos = 6, yPos = 0, width = 6, height = 4
          widget = {
            title = "Running executions"
            xyChart = {
              dataSets = [{
                plotType = "LINE"
                timeSeriesQuery = {
                  timeSeriesFilter = {
                    filter = "resource.type=\"cloud_run_job\" AND metric.type=\"run.googleapis.com/job/running_executions\""
                    aggregation = {
                      alignmentPeriod    = "60s"
                      perSeriesAligner   = "ALIGN_MAX"
                      crossSeriesReducer = "REDUCE_SUM"
                      groupByFields      = ["resource.label.job_name"]
                    }
                  }
                }
              }]
              yAxis = { label = "executions", scale = "LINEAR" }
            }
          }
        },
        {
          xPos = 0, yPos = 4, width = 6, height = 4
          widget = {
            title = "P99 memory utilization"
            xyChart = {
              dataSets = [{
                plotType = "LINE"
                timeSeriesQuery = {
                  timeSeriesFilter = {
                    filter = "resource.type=\"cloud_run_job\" AND metric.type=\"run.googleapis.com/container/memory/utilizations\""
                    aggregation = {
                      alignmentPeriod    = "60s"
                      perSeriesAligner   = "ALIGN_PERCENTILE_99"
                      crossSeriesReducer = "REDUCE_MAX"
                      groupByFields      = ["resource.label.job_name"]
                    }
                  }
                }
              }]
              yAxis      = { label = "utilization", scale = "LINEAR" }
              thresholds = [{ value = 0.9 }]
            }
          }
        },
        {
          xPos = 6, yPos = 4, width = 6, height = 4
          widget = {
            title = "Billable container time"
            xyChart = {
              dataSets = [{
                plotType = "LINE"
                timeSeriesQuery = {
                  timeSeriesFilter = {
                    filter = "resource.type=\"cloud_run_job\" AND metric.type=\"run.googleapis.com/container/billable_instance_time\""
                    aggregation = {
                      alignmentPeriod    = "60s"
                      perSeriesAligner   = "ALIGN_SUM"
                      crossSeriesReducer = "REDUCE_SUM"
                      groupByFields      = ["resource.label.job_name"]
                    }
                  }
                }
              }]
              yAxis = { label = "seconds", scale = "LINEAR" }
            }
          }
        },
        {
          xPos = 0, yPos = 8, width = 6, height = 4
          widget = {
            title = "Task attempts and retries"
            xyChart = {
              dataSets = [{
                plotType = "STACKED_BAR"
                timeSeriesQuery = {
                  timeSeriesFilter = {
                    filter = "resource.type=\"cloud_run_job\" AND metric.type=\"run.googleapis.com/job/completed_task_attempt_count\""
                    aggregation = {
                      alignmentPeriod    = "60s"
                      perSeriesAligner   = "ALIGN_SUM"
                      crossSeriesReducer = "REDUCE_SUM"
                      groupByFields      = ["resource.label.job_name", "metric.label.attempt", "metric.label.result"]
                    }
                  }
                }
              }]
              yAxis = { label = "task attempts", scale = "LINEAR" }
            }
          }
        },
        {
          xPos = 6, yPos = 8, width = 6, height = 4
          widget = {
            title = "Missing active partitions"
            xyChart = {
              dataSets = [{
                plotType = "STACKED_BAR"
                timeSeriesQuery = {
                  timeSeriesFilter = {
                    filter = "resource.type=\"cloud_run_job\" AND metric.type=\"logging.googleapis.com/user/pit_missing_partitions\""
                    aggregation = {
                      alignmentPeriod    = "60s"
                      perSeriesAligner   = "ALIGN_SUM"
                      crossSeriesReducer = "REDUCE_SUM"
                      groupByFields      = ["resource.label.job_name"]
                    }
                  }
                }
              }]
              yAxis = { label = "missing partition errors", scale = "LINEAR" }
            }
          }
        },
        {
          xPos = 0, yPos = 12, width = 12, height = 2
          widget = {
            title = "Rows and freshness evidence"
            text = {
              format  = "MARKDOWN"
              content = "Row reconciliation and observation-date freshness are stored in BigQuery `pit_feature_store_ops.quality_summary`. Use `docs/sql/demo_daily_scores.sql` for the demo query."
            }
          }
        }
      ]
    }
  })

  # Monitoring injects name, etag and targetAxis defaults into dashboard_json.
  lifecycle {
    ignore_changes = [dashboard_json]
  }
}
