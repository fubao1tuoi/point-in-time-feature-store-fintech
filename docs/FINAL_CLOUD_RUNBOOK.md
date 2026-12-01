# Final cloud runbook

## Daily end-to-end

Scheduler gọi Workflow. Workflow xác định ba ngày `[D-3, D)`, chạy PIT feature job, đợi publish thành
công, rồi chạy CatBoost scoring. Scoring resolve active model/feature catalog, ghi immutable output lên
GCS, publish idempotent vào BigQuery và tạo quality summary.

```powershell
$projectId = "pit-feature-store-dev"
$region = "asia-southeast1"
$payload = @{
  mode = "daily"
  processing_date = "2017-01-15"
  requested_by = "manual-demo"
  reason = "end-to-end acceptance"
} | ConvertTo-Json -Compress
gcloud workflows run pit-daily-pipeline --project=$projectId --location=$region --data=$payload
```

```powershell
gcloud run jobs executions list --job=pit-features-incremental `
  --project=$projectId --region=$region --limit=3
gcloud run jobs executions list --job=pit-fraud-scoring `
  --project=$projectId --region=$region --limit=3
bq --project_id=$projectId query --use_legacy_sql=false @docs/sql/demo_daily_scores.sql
```

## Backfill

`end_date` là exclusive; ví dụ sau tính lại 08 và 09/01:

```powershell
$payload = @{
  mode = "backfill"; start_date = "2017-01-08"; end_date = "2017-01-10"
  run_id = "backfill_20170108_20170110_demo_v1"
  requested_by = "manual-demo"; reason = "late event correction"
} | ConvertTo-Json -Compress
gcloud workflows run pit-daily-pipeline --project=$projectId --location=$region --data=$payload
```

## Khi job lỗi

1. Xem Workflow execution graph và bước fail.
2. Mở Cloud Run execution tương ứng, đọc log theo execution name.
3. Không sửa/xóa immutable run đã publish.
4. Run fail trước publish không đổi catalog; sửa nguyên nhân rồi dùng run ID mới.
5. Rollback phải truyền expected catalog generation để tránh ghi đè update mới hơn.

## Cost guardrails

- Có thể giữ Scheduler `PAUSED` trong môi trường demo.
- Luôn filter `observation_date` khi query BigQuery.
- Không build image cho daily run; chỉ build khi code thay đổi.
- Theo dõi bucket versions và Artifact Registry images hàng tuần.
- Xem dashboard/alerts trước và sau backfill dài.

