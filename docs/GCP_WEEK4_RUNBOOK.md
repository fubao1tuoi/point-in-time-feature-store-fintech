# Runbook Tuần 4 — Cloud-safe daily pipeline và backfill

## 1. Thứ tự thực hiện

```text
4.1 Publish contract
  → 4.2 Daily incremental contract
  → 4.3 Backfill/rollback contract
  → 4.4 Workflows và Scheduler
```

Không tạo Scheduler trước khi từng Cloud Run Job chạy thủ công thành công. Không cho consumer đọc
trực tiếp staging prefix hoặc chọn folder mới nhất theo tên.

## 2. Checkpoint 4.1A — kiểm tra code local

Mở Docker Desktop, sau đó chạy:

```powershell
cd "D:\AITC VinUni\Fintech project"
& "D:\AITC VinUni\.venv\Scripts\Activate.ps1"

docker build --target test --tag pit-feature-store:test .
docker run --rm pit-feature-store:test
docker run --rm pit-feature-store:test ruff check src tests
git diff --check
```

Kết quả tại thời điểm tạo contract:

```text
114 passed
Ruff passed
git diff --check passed
```

## 3. Checkpoint 4.1B — GCS contract smoke

Chỉ chạy sau khi code được review, commit và runtime image mới đã được build theo Git SHA. Smoke dùng
prefix riêng, không thay đổi catalog production:

```powershell
$projectId = "pit-feature-store-dev"
$region = "asia-southeast1"
$bucketName = "pit-feature-store-dev-pit-data-dev"
$runnerSa = "pit-runner-dev@$projectId.iam.gserviceaccount.com"
$job = "pit-publish-contract-smoke"

gcloud run jobs create $job `
  --project=$projectId `
  --region=$region `
  --image=$imageByDigest `
  --service-account=$runnerSa `
  --tasks=1 `
  --max-retries=0 `
  --task-timeout=10m `
  --cpu=1 `
  --memory=1Gi `
  --command="smoke-cloud-publish" `
  --args="--bucket,$bucketName,--prefix,smoke-tests/cloud-publish" `
  --labels="application=pit-feature-store,environment=dev,stage=publish-contract-smoke"

gcloud run jobs execute $job --project=$projectId --region=$region --wait
gcloud run jobs logs read $job --project=$projectId --region=$region --limit=100
```

Kỳ vọng:

```json
{
  "status": "PASS",
  "failed_run_visible": false,
  "published_run_id": "published-run"
}
```

Sau khi lưu execution ID làm bằng chứng, xóa temporary job nhưng giữ JSON objects để audit:

```powershell
gcloud run jobs delete $job --project=$projectId --region=$region --quiet
```

## 4. Trạng thái implementation

- PIT output đã dùng immutable run prefix, manifests và partition catalog.
- Daily mode nhận `processing_date`, mặc định tính lại ba observation dates trước đó.
- Backfill mode nhận `[start_date, end_date)`, validate rồi mới đổi partition pointers.
- Rollback CLI đổi các pointers được chọn về một run đã publish trước đó.
- Terraform đã khai báo incremental Cloud Run Job, Workflow, service accounts và Scheduler.
- Scheduler mặc định `paused = true`; chỉ mở sau khi các kiểm thử thủ công bên dưới pass.

Bronze và Silver hiện vẫn dùng layout Tuần 3. Publish contract Tuần 4 được áp dụng trước cho PIT
feature table — sản phẩm chính của đề tài. Việc mở rộng cùng contract xuống Bronze/Silver là hardening
tiếp theo, không được ghi nhận nhầm là đã hoàn thành.

## 5. Contract đã chốt cho daily rolling window

Scheduler chạy mỗi ngày một lần. Workflow tự tính:

```text
processing_start = UTC today - 3 days
processing_end   = UTC today
```

`processing_end` là exclusive. Ví dụ:

| Ngày workflow chạy | Observation partitions được tính lại |
| --- | --- |
| 10/11 | 07, 08, 09/11 |
| 11/11 | 08, 09, 10/11 |
| 12/11 | 09, 10, 11/11 |

Daily run không xóa active partitions trước. Nó ghi ba replacement partitions vào run prefix mới,
validate xong rồi mới đổi partition catalog pointers. Nếu run fail, ba pointers cũ không đổi.

## 6. Contract đã chốt cho manual backfill

Cloud Scheduler chỉ dùng cho lịch daily. Khi cần làm lại một hoặc nhiều ngày, operator execute
backfill Workflow và truyền khoảng ngày. Để làm lại 10 và 11/11:

```json
{
  "mode": "backfill",
  "start_date": "2026-11-10",
  "end_date": "2026-11-12",
  "reason": "missing source delivery",
  "requested_by": "baophung0401@gmail.com",
  "feature_version": 1
}
```

Workflow thực hiện:

```text
Tạo immutable run mới
→ tính lại đúng 10 và 11/11 với đủ history
→ validate
→ cập nhật pointers của 10 và 11/11
→ giữ output cũ để rollback
```

Nếu validation fail, pointers không đổi. Việc xóa vật lý output cũ chỉ do lifecycle/retention thực
hiện sau này, không nằm trên critical path của backfill.

## 7. Ngày dùng để acceptance test

IEEE-CIS là dữ liệu lịch sử, không có transaction ở ngày hiện tại. Vì vậy:

- chạy Workflow thủ công với `processing_date` nằm trong khoảng dữ liệu;
- đặt `scheduler_processing_date_override` trong `dev.auto.tfvars` khi test Scheduler;
- giữ Scheduler paused sau acceptance test, tránh chạy mỗi ngày vào ngày không có dữ liệu.

```hcl
scheduler_paused                    = true
scheduler_processing_date_override = "2017-01-12"
```

Khi có nguồn dữ liệu daily thật, bỏ override (`null`) rồi mới unpause Scheduler.

## 8. Acceptance result ngày 27/11/2026

- GCS publish smoke: pass; failed run invisible.
- Daily `2017-01-10`: publish 07–09, 11.502 rows.
- Idempotent rerun: `ALREADY_PUBLISHED`.
- Daily `2017-01-11`: rolling overlap 08–10, 11.692 rows.
- Backfill 08–09: publish 7.785 rows; catalog pointers thay an toàn.
- Rollback 08–09: pointers quay về `daily_20170111_v1`; backfill data vẫn được giữ.
- Scheduler `2017-01-12`: Workflow `SUCCEEDED`, publish 09–11, 11.351 rows.
- Scheduler cuối cùng: `PAUSED`.
