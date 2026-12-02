# HƯỚNG DẪN DEMO PIT FEATURE STORE — TUẦN 3 VÀ TUẦN 4

Tài liệu này dùng khi trình bày project. Demo gồm hai phần độc lập:

1. demo bằng Terminal để chứng minh bằng lệnh và output;
2. demo trên Google Cloud Console để người xem thấy các dịch vụ và execution thực tế.

## 1. Chuẩn bị trước buổi demo

### 1.1. Điều kiện

- Đăng nhập đúng tài khoản `baophung0401@gmail.com`.
- Project là `pit-feature-store-dev`.
- Docker Desktop không bắt buộc nếu chỉ demo cloud.
- Google Cloud CLI đã đăng nhập.
- Scheduler phải kết thúc ở trạng thái `PAUSED`.
- Không xóa các GCS prefixes chứa acceptance evidence.

### 1.2. Mở Terminal

```powershell
cd "D:\AITC VinUni\Fintech project"
& "D:\AITC VinUni\.venv\Scripts\Activate.ps1"

$projectId = "pit-feature-store-dev"
$region = "asia-southeast1"
$bucketName = "pit-feature-store-dev-pit-data-dev"
$workflow = "pit-daily-pipeline"
$job = "pit-features-incremental"
$scheduler = "pit-daily-trigger"
$catalogUri = "gs://$bucketName/published/catalog/transaction_features/v1/partitions.json"
```

Xác nhận context:

```powershell
gcloud auth list --filter=status:ACTIVE --format="value(account)"
gcloud config get-value project
```

## 2. Phần A — Demo trên Terminal

### A1. Giới thiệu image và hạ tầng

Nói ngắn gọn:

> Code được đóng gói thành một Docker image bất biến. Cloud Run đọc image theo digest, vì vậy có thể
> truy ngược chính xác code nào đã tạo dữ liệu.

Chạy:

```powershell
gcloud artifacts docker images describe `
  "asia-southeast1-docker.pkg.dev/pit-feature-store-dev/pit-feature-store/pipeline@sha256:684a25af46a82e0abff90a5445005406adaacf22a8e9157627de694ff46dc5bf" `
  --project="$projectId"
```

### A2. Chứng minh Terraform không drift

```powershell
cd "D:\AITC VinUni\Fintech project\infra\terraform"

terraform validate
terraform plan -var-file="dev.auto.tfvars" -detailed-exitcode
$LASTEXITCODE
```

Kỳ vọng:

```text
No changes
0
```

Ý nghĩa: hạ tầng thật trên GCP đang khớp với code Terraform.

### A3. Xem các cloud resources

```powershell
gcloud workflows describe $workflow `
  --project="$projectId" `
  --location="$region" `
  --format="yaml(name,state,serviceAccount)"
```

```powershell
gcloud run jobs describe $job `
  --project="$projectId" `
  --region="$region" `
  --format="yaml(metadata.name,spec.template.spec.template.spec.serviceAccountName,spec.template.spec.template.spec.containers)"
```

```powershell
gcloud scheduler jobs describe $scheduler `
  --project="$projectId" `
  --location="$region" `
  --format="yaml(state,schedule,timeZone)"
```

Nhấn mạnh Scheduler đang `PAUSED` vì IEEE-CIS là dữ liệu lịch sử.

### A4. Xem active partition catalog

```powershell
$catalog = gcloud storage cat $catalogUri | ConvertFrom-Json

$catalog.partitions.PSObject.Properties |
  Sort-Object Name |
  Select-Object Name, @{Name="RunId"; Expression={$_.Value.run_id}} |
  Format-Table -AutoSize
```

Giải thích:

- mỗi dòng là một observation date;
- `RunId` cho biết phiên bản hiện đang active;
- consumer đọc catalog, không tự chọn folder mới nhất;
- đổi pointer nhanh và an toàn hơn xóa/ghi đè Parquet.

### A5. Demo immutable manifests

```powershell
gcloud storage ls --recursive `
  "gs://$bucketName/published/datasets/transaction_features/v1/runs/daily_20170112_v1/**"
```

```powershell
gcloud storage cat `
  "gs://$bucketName/published/datasets/transaction_features/v1/runs/daily_20170112_v1/manifests/PUBLISHED.json"
```

Nêu rõ run chỉ được catalog sử dụng sau khi có `PUBLISHED.json`.

### A6. Demo idempotency nhanh

Run `daily_20170112_v1` đã publish và hiện sở hữu các ngày 09–11. Gọi lại cùng ngày sẽ trả
`ALREADY_PUBLISHED` mà không tính lại.

```powershell
$demoArgs = @{
  mode            = "daily"
  processing_date = "2017-01-12"
  requested_by    = "terminal-demo"
  reason          = "idempotency demo"
} | ConvertTo-Json -Compress

$accessToken = (gcloud auth print-access-token).Trim()
$executionUri = "https://workflowexecutions.googleapis.com/v1/projects/$projectId/locations/$region/workflows/$workflow/executions"

$requestBody = @{
  argument     = $demoArgs
  callLogLevel = "LOG_ERRORS_ONLY"
} | ConvertTo-Json -Compress

$execution = Invoke-RestMethod `
  -Method Post `
  -Uri $executionUri `
  -Headers @{Authorization = "Bearer $accessToken"} `
  -ContentType "application/json" `
  -Body $requestBody

$execution.name
```

Đợi khoảng 20–30 giây rồi đọc log:

```powershell
Start-Sleep -Seconds 25

gcloud run jobs logs read $job `
  --project="$projectId" `
  --region="$region" `
  --limit=20
```

Kỳ vọng:

```text
status = ALREADY_PUBLISHED
run_id = daily_20170112_v1
```

### A7. Xem bằng chứng backfill và rollback

Không cần chạy lại compute trong mọi buổi demo. Xem evidence đã có:

```powershell
gcloud storage ls --recursive `
  "gs://$bucketName/published/datasets/transaction_features/v1/runs/backfill_20170108_20170110_v1/**"
```

Output backfill vẫn tồn tại, trong khi catalog ngày 08–09 đã rollback về `daily_20170111_v1`.

Giải thích:

```text
Backfill tạo version mới
→ catalog chuyển sang version mới
→ rollback chỉ chuyển pointer về version cũ
→ cả hai version vẫn còn để audit
```

### A8. Xem lịch sử executions

```powershell
gcloud workflows executions list $workflow `
  --project="$projectId" `
  --location="$region" `
  --limit=10
```

```powershell
gcloud run jobs executions list `
  --job="$job" `
  --project="$projectId" `
  --region="$region" `
  --limit=10
```

## 3. Phần B — Demo và theo dõi trên Google Cloud Console

### B1. Mở đúng project

1. Truy cập Google Cloud Console.
2. Chọn project **PIT Feature Store**.
3. Kiểm tra Project ID là `pit-feature-store-dev`.

Nên mở sẵn các tab sau trước khi trình bày:

- Cloud Run → Jobs;
- Workflows;
- Cloud Scheduler;
- Cloud Storage → Buckets;
- Artifact Registry;
- Cloud Build → History;
- Logging → Logs Explorer.

### B2. Artifact Registry — image có version

Đi theo đường dẫn:

```text
Artifact Registry
→ Repositories
→ pit-feature-store
→ pipeline
```

Chỉ vào image digest `sha256:684a25...c5bf` và giải thích image được build từ Git commit
`b6ef8ae1...`. Cloud Run dùng digest thay vì tag mutable.

### B3. Cloud Run Job — tài nguyên và execution

Đi theo đường dẫn:

```text
Cloud Run
→ Jobs
→ pit-features-incremental
```

Trình bày:

- image digest;
- 8 CPU và 32 GiB RAM;
- service account `pit-runner-dev`;
- timeout 6 giờ;
- GCS volume mount `/app/data`;
- execution history.

Mở execution thành công gần nhất và chọn tab Logs. Tìm các dòng:

```text
[partition 1/3]
[partition 2/3]
[partition 3/3]
status: PUBLISHED
```

### B4. Workflows — luồng điều phối

Đi theo đường dẫn:

```text
Workflows
→ pit-daily-pipeline
→ Executions
```

Mở execution:

```text
d0758d74-1262-4778-a4fa-2ba18ce7a96b
```

Cho người xem thấy:

- input có `mode=daily`;
- `processing_date=2017-01-12`;
- trạng thái `SUCCEEDED`;
- kết quả chứa Cloud Run execution;
- thời gian bắt đầu/kết thúc.

Giải thích Workflow chịu trách nhiệm truyền tham số, chờ job hoàn tất và propagate failure.

### B5. Cloud Scheduler — lịch daily

Đi theo đường dẫn:

```text
Cloud Scheduler
→ pit-daily-trigger
```

Cho thấy:

```text
Schedule : 30 0 * * *
Timezone : UTC
State    : PAUSED
Target   : Workflows Executions API
```

Không nhấn **Resume** trong demo thông thường. Dataset không có dữ liệu ngày hiện tại.

### B6. Cloud Storage — run prefix và catalog

Đi theo đường dẫn:

```text
Cloud Storage
→ Buckets
→ pit-feature-store-dev-pit-data-dev
→ published
```

Mở lần lượt:

```text
datasets/transaction_features/v1/runs/
catalog/transaction_features/v1/partitions.json
```

Trong một run, chỉ ra:

- `data/v1/observation_date=.../part_0.parquet`;
- `manifests/STAGING.json`;
- `manifests/PUBLISHED.json`.

Trong catalog, chỉ ra mỗi ngày trỏ tới một `run_id` cụ thể.

### B7. Cloud Build — nguồn gốc image

Đi theo đường dẫn:

```text
Cloud Build
→ History
→ build 7f6c4b1c-d768-40e9-898f-6cadff514448
```

Cho thấy build `SUCCESS`, thời gian khoảng 3 phút 05 giây và image tag bằng Git commit SHA.

### B8. Logs Explorer — theo dõi lỗi và thành công

Đi theo đường dẫn:

```text
Logging
→ Logs Explorer
```

Query Cloud Run Job:

```text
resource.type="cloud_run_job"
resource.labels.job_name="pit-features-incremental"
resource.labels.location="asia-southeast1"
```

Có thể thêm:

```text
textPayload:"PUBLISHED"
```

hoặc:

```text
severity>=ERROR
```

Giải thích Logs Explorer là nơi điều tra khi Workflow báo fail hoặc container exit non-zero.

## 4. Kịch bản trình bày gợi ý 10–15 phút

| Thời lượng | Nội dung |
| --- | --- |
| 2 phút | Bài toán PIT correctness và lý do cần feature store |
| 2 phút | Kiến trúc Scheduler → Workflow → Cloud Run → GCS |
| 3 phút | Terminal: Terraform no drift, catalog và manifests |
| 2 phút | Terminal: idempotent rerun hoặc xem backfill evidence |
| 4 phút | Console: Workflow execution, Cloud Run logs, GCS catalog |
| 1 phút | Kết quả, giới hạn và bước tiếp theo |

## 5. Các câu giải thích ngắn khi demo

### Vì sao không ghi đè trực tiếp Parquet?

Vì job có thể fail giữa chừng. Ghi vào run mới và chỉ đổi catalog sau validation giúp consumer không
bao giờ đọc partial output.

### Vì sao daily tính lại ba ngày?

Để hấp thụ dữ liệu đến muộn trong ba ngày gần nhất. Phần observations bị giới hạn ba ngày nhưng mỗi
feature vẫn đọc đủ lịch sử trước prediction time.

### Vì sao backfill không xóa dữ liệu cũ trước?

Nếu compute mới fail sau khi đã xóa, hệ thống sẽ mất active data. Safe backfill giữ version cũ cho
tới khi version mới pass validation.

### Rollback có tính lại feature không?

Không. Rollback chỉ chuyển catalog pointer về run cũ đã publish nên rất nhanh.

### Vì sao Scheduler đang paused?

Dataset IEEE-CIS là dữ liệu lịch sử. Khi có nguồn daily thật, bỏ historical date override và unpause
Scheduler.

## 6. Checklist kết thúc demo

- [ ] Scheduler vẫn `PAUSED`.
- [ ] Không có temporary smoke/rollback job đang tồn tại.
- [ ] Không xóa run prefixes hoặc catalog.
- [ ] Không đưa credential/token vào ảnh chụp hoặc báo cáo.
- [ ] Nếu đã chạy demo mới, lưu execution ID vào implementation log.
