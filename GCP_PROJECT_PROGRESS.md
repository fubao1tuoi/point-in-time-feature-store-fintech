# GCP Deployment Progress Tracker

> Đây là checklist riêng cho giai đoạn đưa Point-in-Time Correct Feature Store lên Google Cloud.
> Sau mỗi task, chỉ tick `[x]` khi đã có bằng chứng chạy thật hoặc validation tương ứng. Giải
> thích chi tiết được lưu tại
> [`docs/GCP_IMPLEMENTATION_LOG.md`](./docs/GCP_IMPLEMENTATION_LOG.md); kiến trúc nằm tại
> [`docs/GCP_CLOUD_PIPELINE_ARCHITECTURE.md`](./docs/GCP_CLOUD_PIPELINE_ARCHITECTURE.md).

## 1. Trạng thái hiện tại

```text
Giai đoạn hiện tại : Tuần 3 — Infrastructure as Code
Đã hoàn thành       : Cloud config + Docker + GCP foundation + Cloud Run/GCS smoke tests
Đang làm tiếp       : Chốt image theo Git SHA → full-data cloud feasibility spike
Mục tiêu gần nhất   : chạy Bronze/Silver/PIT trên dữ liệu thật ở Cloud Run
Chưa xử lý          : Raw IEEE-CIS và full-data cloud feasibility spike
```

## 2. Luồng triển khai tổng thể

```text
Cloud project, billing và budget
        ↓
Cloud configuration + structured logging
        ↓
Docker local validation
        ↓
GCS + Artifact Registry + service accounts
        ↓
Cloud Build → versioned container image
        ↓
Cloud Run + GCS read/write smoke tests
        ↓
Terraform import và drift control             ✓
        ↓
Cloud-safe publish contract
        ↓
Bronze/Silver/PIT full-data feasibility
        ↓
Workflows + Scheduler + backfill
        ↓
BigQuery + Monitoring + demo
```

## 3. Tuần 3 — Container hóa và cloud foundation

### 3.0. Project, billing và cost guardrail

- [x] Tạo project `pit-feature-store-dev`.
- [x] Liên kết billing account.
- [x] Tạo monthly budget và email thresholds.
- [x] Chọn region chính `asia-southeast1`.
- [x] Xác nhận project `ACTIVE`, billing enabled và không có compute chạy nền.
- [x] Cấu hình `gcloud` đúng account/project/Cloud Run region.

**Bằng chứng:**

- [`docs/GCP_WEEK3_1_CLOUD_CONFIGURATION.md`](./docs/GCP_WEEK3_1_CLOUD_CONFIGURATION.md)
- `gcloud projects describe`: lifecycle `ACTIVE`.
- `gcloud billing projects describe`: `billingEnabled=true`.

### 3.1. Cloud configuration và logging contract

- [x] Tạo `configs/cloud/dev.yaml` không chứa secret.
- [x] Tách project, region, bucket và runtime root qua environment variables.
- [x] Chuẩn hóa container paths thành POSIX `/mnt/pit-data/...` trên cả Windows/Linux.
- [x] Validate naming, bucket, labels, paths và version bằng Pydantic.
- [x] Chuẩn hóa JSON log fields: run, stage, date, version, rows, duration, status.
- [x] Unit tests cloud configuration và structured logging pass.
- [x] Validator chạy thành công trong Docker Linux container.

**Bằng chứng:**

- [`configs/cloud/dev.yaml`](./configs/cloud/dev.yaml)
- [`src/pit_feature_store/cloud_configuration.py`](./src/pit_feature_store/cloud_configuration.py)
- [`src/pit_feature_store/structured_logging.py`](./src/pit_feature_store/structured_logging.py)
- Kết quả: `4 passed`, Ruff pass, validator `status=success`.

### 3.2. Docker

- [x] Viết multi-stage Dockerfile cho Linux amd64.
- [x] Tách `runtime` và `test` targets.
- [x] Không copy raw data, outputs, `.venv`, PDF hoặc credential vào image.
- [x] Cài system dependency cần cho CatBoost.
- [x] Container chạy non-root bằng UID/GID `10001:10001`.
- [x] Entrypoint cho phép gọi các pipeline commands khác nhau.
- [x] Future-event invariance demo pass trong runtime container.
- [x] Full test suite pass trong test container khi mount required artifacts read-only.
- [x] Ruff pass trong container.

**Bằng chứng:**

- [`Dockerfile`](./Dockerfile)
- [`.dockerignore`](./.dockerignore)
- [`docker/entrypoint.sh`](./docker/entrypoint.sh)
- Kết quả: `96 passed`; future-event demo `PASS`; user `10001:10001`.

### 3.3. APIs, storage và Artifact Registry

- [x] Bật toàn bộ APIs cần cho tuần 3–5.
- [x] Xác nhận organization policies cho phép dùng services.
- [x] Tạo private data bucket tại `ASIA-SOUTHEAST1`.
- [x] Bật uniform bucket-level access và public access prevention.
- [x] Bật object versioning và soft delete 7 ngày.
- [x] Áp lifecycle cho noncurrent versions và `staging/tmp/failed` prefixes.
- [x] Tạo Artifact Registry Docker repository.
- [x] Bật immutable tags.
- [x] Giữ vulnerability scanning tắt trong MVP để tránh chi phí ngoài phạm vi.

**Bằng chứng:**

- [`configs/cloud/storage_lifecycle_dev.json`](./configs/cloud/storage_lifecycle_dev.json)
- Bucket: `pit-feature-store-dev-pit-data-dev`.
- Repository: `asia-southeast1-docker.pkg.dev/pit-feature-store-dev/pit-feature-store`.

### 3.4. Service accounts và least-privilege IAM

- [x] Tạo `pit-runner-dev` cho Cloud Run Jobs.
- [x] Chỉ cấp runner `roles/storage.objectUser` trên data bucket.
- [x] Tạo `pit-builder-dev` cho Cloud Build.
- [x] Chỉ cấp builder Artifact Registry writer trên đúng repository.
- [x] Cấp builder Logs Writer và Service Usage Consumer.
- [x] Cấp builder quyền chỉ đọc Cloud Build source bucket.
- [x] Không tạo service-account JSON key.

**Bằng chứng:** IAM bindings được kiểm tra bằng `gcloud ... get-iam-policy` sau khi tạo.

### 3.5. Cloud Build và publish image

- [x] Tạo `.gcloudignore` loại data, artifact, PDF và credential khỏi source archive.
- [x] Tạo `cloudbuild.yaml` dùng custom builder service account.
- [x] Build runtime image trên Google Cloud.
- [x] Chạy future-event invariance trước khi publish.
- [x] Kiểm tra non-root user trước khi publish.
- [x] Ghi build logs vào Cloud Logging.
- [x] Publish image theo immutable Cloud Build ID.
- [x] Pull image từ Artifact Registry về local và chạy demo thành công.
- [x] Build/publish image mới bằng Git commit SHA `19b48614ab43`.

**Bằng chứng:**

- Build ID: `583532b6-d303-403b-ae86-f5018a0bb027`.
- Duration: `2m34s`; status: `SUCCESS`.
- Digest: `sha256:007eb0a769c083efa48b45a6ffad4e2649c8be1b58959530d65e081895efd00d`.
- [`cloudbuild.yaml`](./cloudbuild.yaml)

### 3.6. Cloud Run feasibility smoke tests

- [x] Tạo job `pit-features` pin image bằng digest.
- [x] Dùng custom runtime service account.
- [x] Chốt smoke resources: `1 CPU / 1 GiB`, retries `0`, timeout `600s`.
- [x] Future-event invariance pass trên Cloud Run.
- [x] Log ứng dụng xuất hiện trong Cloud Logging.
- [x] Mount GCS read/write vào non-root container bằng UID/GID `10001`.
- [x] Cloud Run ghi file vào mount và đọc lại thành công.
- [x] CLI đọc đúng object được Cloud Run tạo.
- [x] Xóa smoke object và temporary smoke job sau kiểm tra.
- [x] Deploy image `19b48614ab43` bằng Terraform; execution mới pass và post-deploy plan zero drift.

**Bằng chứng:**

- PIT execution: `pit-features-5c8xt`, `1/1` task complete.
- Git-SHA image execution: `pit-features-rgjq9`, `1/1`, PIT demo `PASS`.
- Storage execution: `pit-storage-smoke-w2fps`, output `cloud-run-storage-write-ok`.

### 3.7. Terraform hóa hạ tầng hiện có

- [x] Tạo `infra/terraform/` và pin Google provider bằng lock file.
- [x] Khai báo APIs, data bucket, lifecycle, Artifact Registry và service accounts.
- [x] Khai báo non-authoritative IAM members.
- [x] Khai báo Cloud Run job pin bằng image digest.
- [x] Thêm `prevent_destroy`, `force_destroy=false` và API abandon policy.
- [x] Thêm example backend/tfvars không chứa secret.
- [x] Thêm idempotent PowerShell import script.
- [x] `terraform fmt` và `terraform validate` pass.
- [x] Tạo private remote-state bucket riêng.
- [x] Bật versioning cho remote-state bucket.
- [x] Thiết lập Application Default Credentials cho Terraform.
- [x] Khởi tạo GCS backend.
- [x] Import toàn bộ existing resources vào state.
- [x] Chạy plan và xác nhận không có destroy/replace ngoài ý muốn.
- [x] Xử lý mọi drift an toàn và đạt plan ổn định.

**Bằng chứng hiện tại:**

- [`infra/terraform/README.md`](./infra/terraform/README.md)
- Provider: `hashicorp/google v8.12.0`.
- `terraform validate`: `Success! The configuration is valid.`

### 3.8. Full-data cloud feasibility spike

- [x] Chốt cloud source/storage configuration: mount data bucket tại `/app/data`.
- [x] Upload 4 raw IEEE-CIS files vào private GCS prefix; size local/GCS khớp.
- [x] Kiểm tra raw sizes/SHA-256 trên Cloud Run; execution `pit-raw-audit-b96r2` pass 4/4.
- [x] Chạy Bronze full-data trên Cloud Run; execution `pit-ingest-cpqkg` pass trong 84.501s.
- [x] Chạy Silver transformation trên Cloud Run; retry `pit-silver-full-g75xw` pass 1,097,231 rows.
- [x] Chẩn đoán Silver attempt `pit-silver-full-fnj7b`: compute/DQ pass, directory rename trên GCS
  FUSE fail; thêm `copy-validate` publish strategy, tests và Ruff pass.
- [x] Chạy PIT full-data feasibility tại giới hạn `8 vCPU / 32 GiB`; execution
  `pit-features-full-4x77d` OOM ở stage tính feature.
- [x] Ghi CPU, memory, duration, bytes read/written và chi phí ước tính.
- [x] Chốt **NO-GO** cho implementation PIT in-memory hiện tại trên Cloud Run Jobs; cần tối ưu
  thuật toán hoặc chuyển phần compute nặng sang BigQuery/Dataflow/Dataproc.
- [x] Refactor PIT materializer: xử lý từng ngày, chạy primary/secondary tuần tự và xóa ngay
  intermediate Parquet sau mỗi partition.
- [x] Build image mới và retry full-data PIT với DuckDB memory limit `20GB`; execution
  `pit-features-full-v5mzx` hoàn thành `1/1`, không OOM.
- [x] Reconcile output: `1,097,231` rows/unique IDs, `365` daily partitions, `20` PIT features và
  manifest `status=success`.
- [x] Chốt **GO có điều kiện**: Cloud Run phù hợp cho daily PIT và backfill quy mô hiện tại sau tối
  ưu; full backfill mất khoảng 2 giờ 40 phút nên không nên chạy lại thường xuyên.

## 4. Tuần 4 — Cloud-safe publish, daily pipeline và backfill

### 4.1. GCS publish contract

- [x] Viết `cloud_publish.py` với immutable run paths, state manifests và typed validation evidence.
- [x] Viết optimistic catalog update dùng GCS `if_generation_match`.
- [x] Viết consumer resolver chỉ chấp nhận manifest `PUBLISHED`.
- [x] Unit-test failure isolation, valid publish, stale generation conflict và immutable state files.
- [x] Chạy GCS contract smoke; execution `pit-publish-contract-smoke-hsv7h` trả `PASS`.
- [ ] Tích hợp publisher vào output của Bronze, Silver và PIT jobs.
- [x] Ghi PIT outputs vào immutable `runs/<run_id>/` prefixes.
- [x] Thêm manifest states: `STAGING`, `PUBLISHED`, `FAILED`.
- [x] Validate schema/rows/checksum trước khi publish PIT features.
- [x] Thêm partition catalog pointer với generation precondition.
- [x] Consumer resolver đọc qua catalog/manifest.
- [x] Không dùng directory rename làm atomic publish trên GCS.

### 4.2. Daily incremental contract

- [x] Chốt lịch chạy mỗi ngày với rolling observation window ba ngày gần nhất.
- [x] Chốt daily run ghi run prefix mới; không xóa partition active trước validation/publish.
- [x] Incremental PIT job nhận `processing_date` UTC, `run_id` và version.
- [ ] Ingest chỉ xử lý raw partition được yêu cầu.
- [ ] Silver chỉ publish affected date partition.
- [x] PIT job chỉ tạo observation partitions được yêu cầu nhưng đọc đủ history cần thiết.
- [ ] Scoring chỉ xử lý batch mới bằng approved model version.
- [x] Rerun cùng `run_id` trả `ALREADY_PUBLISHED`; run mới thay pointer thay vì append duplicate.

### 4.3. Backfill contract

- [x] Chốt manual backfill nhận khoảng ngày cần thay thế; `end_date` dùng exclusive boundary.
- [x] Chốt safe replacement: publish run mới rồi đổi partition catalog pointers; không delete-first.
- [x] Workflow nhận start/end date, reason và requested_by.
- [x] Xác định affected observations/history.
- [x] Ghi replacement vào run prefix mới.
- [x] Validate trước khi đổi catalog pointer.
- [x] Có rollback CLI về run đã publish trước đó.
- [x] Chống hai backfill publish chồng phạm vi bằng catalog generation precondition.

### 4.4. Workflows và Scheduler

- [x] Tạo incremental feature Cloud Run Job cho phạm vi sản phẩm PIT Tuần 4.
- [x] Workflow gọi feature job với daily hoặc backfill arguments.
- [x] Workflow chờ job hoàn thành, propagate failure và có transient retry policy.
- [x] Khai báo workflow/scheduler service accounts tối thiểu.
- [x] Khai báo Scheduler kích hoạt daily workflow; mặc định paused trước acceptance.
- [x] Daily `run_id` xác định theo processing date/version để chống duplicate invocation.
- [x] Chạy acceptance thật: GCS smoke, daily, idempotent rerun, overlapping daily, backfill,
  rollback và Scheduler đều pass.

### 4.5. Kết luận Tuần 4

- [x] Daily PIT chạy rolling ba ngày theo UTC và chỉ publish sau validation.
- [x] Rerun cùng ngày không tạo duplicate.
- [x] Backfill thay partition pointers an toàn và rollback được.
- [x] Scheduler gọi Workflow, Workflow gọi Cloud Run Job thành công.
- [x] Scheduler được trả về `PAUSED` vì IEEE-CIS là dữ liệu lịch sử, chưa có daily source thật.
- [x] Terraform-managed resources khớp cấu hình sau acceptance.

Các mục ingest partition, Silver incremental và scoring daily ở trên là phần mở rộng khi có nguồn
daily/model serving thật; không thuộc acceptance của PIT feature table đã chốt cho Tuần 4.

## 5. Tuần 5 — Serving, observability và demo

### 5.0. Model registry

- [x] Audit training dataset v1: 590.540 labeled rows, unique `TransactionID`, 55 model features,
  không thiếu PIT rows và không còn null model values.
- [x] Audit SHA-256 của `raw_baseline` và `raw_plus_pit_mvp` theo model manifest.
- [x] Chọn `raw_plus_pit_mvp` làm active variant; decision threshold lấy trên validation tại
  target FPR 1% (`0.9069188733809237`).
- [x] Viết `publish-model-bundle` để validate lineage/checksum và publish immutable model bundle.
- [x] Unit-test model release hợp lệ, model bị sửa byte và evaluation sai training run.
- [x] Publish model run `models_20261112T035049_3b581318` lên GCS.
- [x] Tạo `published/catalog/models/fraud_detection/active.json` với 55-feature contract.
- [x] Viết model resolver chỉ chấp nhận active catalog trỏ tới PUBLISHED model manifest cùng run,
  version, variant và 55-feature contract.
- [x] Viết feature partition resolver chỉ chấp nhận ngày có trong active partition catalog, manifest
  PUBLISHED, đúng feature version và đủ 20 PIT columns.
- [x] Unit-test missing date, non-PUBLISHED run, thiếu PIT column và catalog/manifest disagreement.
- [x] Đối chiếu catalog thật trên GCS: các ngày 11–13/01/2017 đều PUBLISHED, version 1 và đủ 20 PIT
  columns cho active model.
- [x] Viết scoring engine resolve model/partition contract, ghép Silver với PIT theo `TransactionID`,
  tạo đúng 55 model inputs và chạy CatBoost inference.
- [x] Dùng preprocessing và PIT fill values đã fit trên training period; không fit lại trên batch score.
- [x] Reconcile row count, unique grain, event time, null, probability range và ghi prediction manifest.
- [x] Đóng gói training preprocessing manifest vào immutable serving release v2 và chuyển active
  model catalog bằng generation precondition.
- [x] Khai báo Terraform cho Cloud Run scoring job; validate và plan chỉ có `1 add, 0 change, 0 destroy`.
- [x] Build image theo Git SHA `b28ff989...`, pin digest `sha256:628cf0d3...` và apply Terraform.
- [x] Chạy Cloud Run scoring acceptance `pit-fraud-scoring-f5rq4` cho ngày 13/01/2017 thành công.
- [x] Đối chiếu local/cloud: 4.164 rows, 0 label mismatch, score delta tối đa xấp xỉ `5,55e-17`.

### 5.1. BigQuery

- [x] Tạo dataset `pit_feature_store_ops` tại `asia-southeast1`, cùng location với data bucket.
- [x] Tạo bảng partitioned/clustered: `daily_scores`, `quality_summary` và `scoring_runs`.
- [x] Load acceptance run ngày 13/01/2017: 4.164 rows, 4.164 unique IDs, 77 predicted fraud.
- [x] Ghi run manifest và quality summary idempotent bằng `MERGE`; quality status `PASS`.
- [x] Viết `docs/sql/demo_daily_scores.sql` phục vụ demo.
- [x] Không expose raw card/email/device columns; bảng serving chỉ giữ ID, time, score và lineage.
- [x] Tạo `active_score_partitions` để mỗi observation date chỉ có một scoring run active.
- [x] Tạo consumer view `active_daily_scores` loại bỏ daily/backfill duplicates khỏi serving query.
- [x] Chỉ chuyển active pointer sau khi tất cả quality checks của scoring run đều `PASS`.

### 5.2. Monitoring

- [x] Tạo dashboard cho execution result, running jobs, billable runtime, memory, retry và missing
  partitions; link rows/freshness sang BigQuery quality summary.
- [x] Tạo email notification channel và alert Cloud Run ERROR.
- [x] Tạo log-based metric/alert khi thiếu active partition.
- [x] Tạo OOM log alert và P99 memory >90% trong 5 phút.
- [x] Chốt `_Default` log retention 30 ngày; chưa thêm exclusion vì dev log volume hiện nhỏ.

### 5.3. Correctness comparison và demo

- [x] So sánh raw checksum cloud/local.
- [x] So sánh Silver rows/unique IDs.
- [x] So sánh PIT feature values và semantic fingerprints.
- [x] So sánh training splits, predictions và evaluation metrics.
- [x] Demo D → D+1 future invariance.
- [x] Demo late-event backfill.
- [x] Demo failed run không publish partial output.
- [x] Hoàn thiện cloud runbook, cost report và demo script.

## 6. Việc tiếp theo

```text
1. Tạo private GCS remote-state bucket.
2. Bật state versioning.
3. Thiết lập ADC.
4. terraform init với backend.dev.hcl.
5. Import existing resources bằng import_existing.ps1.
6. Review terraform plan; tuyệt đối chưa apply nếu có destroy/replace.
```

## 7. Quy tắc cập nhật tracker

- Chỉ tick `[x]` khi có file, test, command output hoặc cloud execution làm bằng chứng.
- Viết code xong không đồng nghĩa resource cloud đã được tạo/import.
- Smoke test pass không đồng nghĩa full-data pipeline pass.
- Không commit/push nếu chưa được yêu cầu rõ ràng.
- Không chạy `terraform apply` khi plan chưa được review.
- Mỗi thay đổi cloud quan trọng phải cập nhật cả tracker và implementation log.
