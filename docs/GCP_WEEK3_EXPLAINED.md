# Giải thích triển khai Google Cloud — Tuần 3

Tài liệu này dùng để đọc lại hoặc giải thích quá trình chuyển Point-in-Time Correct Feature Store
từ local lên Google Cloud. Mỗi bước trình bày vấn đề, việc đã làm, lý do, cách kiểm chứng và giới
hạn. Checklist trạng thái nằm tại [`GCP_IMPLEMENTATION_LOG.md`](./GCP_IMPLEMENTATION_LOG.md).

## 1. Mục tiêu của Tuần 3

Sau Tuần 2, pipeline đã chạy được trên Windows local từ raw data đến Bronze, Silver, PIT features,
training dataset và model. Tuần 3 không viết lại logic đó mà xây nền móng để cùng code chạy nhất
quán trên cloud:

```text
Code Python/DuckDB đã kiểm chứng
  → cấu hình không phụ thuộc máy cá nhân
  → Docker image tái lập được
  → lưu image và data trên GCP
  → chạy container bằng Cloud Run Job
  → quản lý hạ tầng bằng Terraform
```

Hiện nền móng cloud đã hoạt động, nhưng raw IEEE-CIS chưa được upload và full pipeline chưa chạy
trên toàn bộ dữ liệu cloud.

## 2. Tạo GCP project, billing và budget

### Vấn đề và việc đã làm

Các tài nguyên cần một phạm vi quản lý chung. Ta đã tạo:

```text
Project name : PIT Feature Store
Project ID   : pit-feature-store-dev
Region       : asia-southeast1
Lifecycle    : ACTIVE
Billing      : enabled
```

Project được liên kết billing account và có monthly budget cùng các ngưỡng email cảnh báo.

### Tại sao cần

- Project cô lập tài nguyên, IAM, quota, logs và chi phí của đề tài.
- Chốt region sớm giúp storage và compute ở cùng khu vực.
- Budget alert không tự tắt dịch vụ nhưng cảnh báo khi chi phí tăng bất thường.

### Kiểm chứng

Đã xác nhận project `ACTIVE`, billing enabled, đúng project selector và chưa có compute chạy nền khi
bắt đầu.

## 3. Chuẩn hóa cloud configuration

### Vấn đề

Local dùng Windows path `D:\AITC VinUni\Fintech project\data`, còn Cloud Run dùng Linux path
`/mnt/pit-data`. Nếu path, project, region hoặc bucket bị viết cứng, code chỉ chạy được ở một môi
trường.

### Đã làm

- Tạo `configs/cloud/dev.yaml` làm non-secret cloud contract.
- Cho phép override bằng `GCP_PROJECT_ID`, `GCP_REGION`, `GCP_DATA_BUCKET`, `PIT_DATA_ROOT`.
- Validate naming, labels, versions và paths.
- Dùng POSIX path cho container kể cả khi validate từ Windows.

### Tại sao cần và kiểm chứng

Cùng code có thể chạy ở local, Docker hoặc cloud bằng cách đổi cấu hình thay vì sửa logic. Validator
đã pass trên local và Linux container; effective paths đều là `/mnt/pit-data/...`.

## 4. Chuẩn hóa structured logging

Log tự do dễ đọc bằng mắt nhưng khó tìm kiếm. Log đã được chuẩn hóa thành JSON với:

```text
timestamp_utc, run_id, stage, processing_date, version,
row_count, duration_seconds, status, message, extra
```

Nhờ vậy có thể lọc theo run, ngày, stage và trạng thái; sau này dùng để tạo dashboard/alert. Unit
tests và Ruff pass, validator trả `status=success`, log ứng dụng xuất hiện trong Cloud Logging.

## 5. Container hóa bằng Docker

### Vấn đề

Pipeline phụ thuộc Python, DuckDB, PyArrow, CatBoost và system libraries. `.venv` local không đảm
bảo môi trường cloud giống hệt.

### Đã làm

Dockerfile có ba stage:

- `builder`: build Python wheel;
- `runtime`: chỉ chứa dependency, code và config cần chạy;
- `test`: thêm pytest, Ruff và test sources.

Runtime chạy non-root bằng UID/GID `10001:10001`. Raw data, outputs, `.venv`, credentials và tài
liệu không cần thiết không được copy vào image.

### Tại sao cần và kiểm chứng

Image được kiểm tra local chính là môi trường chạy trên cloud, giảm lỗi “máy tao chạy được”. Non-root
giới hạn quyền của process. Kết quả:

```text
Full tests              : PASS
Ruff                    : PASS
Cloud config validation : PASS
Future-event invariance : PASS
```

Future-event invariance chứng minh feature của observation lúc 10:00 không đổi khi thêm event lúc
11:00.

## 6. Bật Google Cloud APIs

GCP chỉ cho dùng dịch vụ khi API tương ứng được bật. Ta đã bật APIs cho Storage, Artifact Registry,
Cloud Build, Cloud Run, IAM, Resource Manager, Workflows, Scheduler, BigQuery, Logging và Monitoring.

Lệnh bật cả danh sách APIs ban đầu báo `PERMISSION_DENIED`, dù account có role Owner và organization
policy cho phép. Từng API vẫn bật được; vấn đề liên quan cách PowerShell/gcloud nhận danh sách
arguments, không phải thiếu quyền. Cuối cùng toàn bộ API cần thiết đều enabled.

## 7. Tạo Cloud Storage data bucket

Đã tạo:

```text
gs://pit-feature-store-dev-pit-data-dev
Region: ASIA-SOUTHEAST1
Class : STANDARD
```

Các cơ chế bảo vệ gồm private access, uniform bucket-level access, public access prevention, object
versioning, soft delete 7 ngày và lifecycle dọn noncurrent versions cùng `staging/tmp/failed`.

Bucket là data lake dự kiến chứa raw, Bronze, Silver, offline features, training data, models,
reports, manifests và catalog. Versioning/soft delete giúp phục hồi object bị ghi đè hoặc xóa nhầm;
lifecycle kiểm soát chi phí. `gcloud storage buckets describe` đã xác nhận cấu hình.

## 8. Tạo Artifact Registry

Đã tạo Docker repository:

```text
asia-southeast1-docker.pkg.dev/pit-feature-store-dev/pit-feature-store
```

Repository dùng immutable tags. Image được pin bằng digest
`sha256:007eb0a769c083efa48b45a6ffad4e2649c8be1b58959530d65e081895efd00d`.

Digest xác định chính xác nội dung image và không thay đổi như tag `latest`, giúp tái tạo đúng môi
trường. Image đã được pull về local và chạy PIT demo thành công.

## 9. Tách service accounts và IAM

Đã tạo:

```text
pit-runner-dev  : runtime identity cho Cloud Run Jobs
pit-builder-dev : build identity cho Cloud Build
```

Runner chỉ có `roles/storage.objectUser` trên data bucket. Builder chỉ có quyền ghi đúng Artifact
Registry repository, ghi log, dùng service APIs và đọc Cloud Build source bucket.

Builder cần build/publish image nhưng không cần sửa data; runner cần đọc/ghi data nhưng không cần
quản lý image. Tách identity theo nguyên tắc least privilege giới hạn tác động khi có lỗi. Không tạo
service-account JSON key.

Cloud Build ban đầu không đọc được source archive và báo 403. Builder được thêm quyền chỉ đọc source
bucket, sau đó build thành công.

## 10. Build image bằng Cloud Build

Luồng build:

```text
Source code
  → Cloud Build
  → build runtime image
  → chạy PIT demo và non-root check
  → push Artifact Registry
```

Kết quả:

```text
Build ID : 583532b6-d303-403b-ae86-f5018a0bb027
Duration : 2m34s
Status   : SUCCESS
```

Build trên cloud có identity và logs riêng; image chỉ publish sau khi smoke checks pass.

Sau khi Terraform và tài liệu được commit, image tiếp theo được truy vết trực tiếp về source:

```text
Git commit : 19b48614ab431c4144956cc8e867a760aa5f6503
Image tag  : pipeline:19b48614ab43
Build ID   : 02e3408d-36e4-4d1b-9160-e48fa091b958
Digest     : sha256:ae353cc1bf34c82849aac3e2ec0955eceecf6b8e9bd7f35dc070c68cda1592f2
Status     : SUCCESS
PIT demo   : PASS
User       : 10001:10001
```

Tag Git SHA trả lời “image này đến từ code nào”; digest trả lời “nội dung image chính xác là gì”.
Image này sau đó được deploy bằng Terraform với plan chỉ đổi `containers.image`. Execution
`pit-features-rgjq9` hoàn thành `1/1`, PIT demo pass và post-deploy Terraform plan trả `No changes`
với exit code `0`.

## 11. Chạy Cloud Run PIT smoke job

Job `pit-features` dùng image theo digest, service account `pit-runner-dev`, 1 CPU, 1 GiB memory,
retries 0 và timeout 600 giây. Job tạo observation lúc 10:00, thêm future event lúc 11:00 rồi so
sánh 10 PIT features.

```text
Execution: 1/1 complete
Future-event invariance: PASS
```

Đây là kiểm tra nhỏ và rẻ để xác nhận image → Cloud Run → identity → logs hoạt động. Nó chưa chứng
minh full IEEE-CIS chạy vừa 1 GiB memory hoặc đạt runtime mong muốn.

## 12. Kiểm tra Cloud Run đọc/ghi GCS

Temporary smoke job đã thực hiện:

```text
Cloud Run
  → mount GCS tại /mnt/pit-data
  → ghi cloud-run-write-test.txt
  → đọc lại trong container
  → đọc lại bằng gcloud CLI
```

Nội dung `cloud-run-storage-write-ok` được đọc đúng. Điều này chứng minh runtime identity và GCS
mount hoạt động. Object và temporary job đã được xóa sau kiểm tra; job `pit-features` chính được giữ.

## 13. Viết Infrastructure as Code bằng Terraform

Tài nguyên tạo thủ công khó tái tạo, review và phát hiện thay đổi. `infra/terraform/` khai báo APIs,
data bucket/lifecycle, Artifact Registry, service accounts, non-authoritative IAM members và Cloud
Run feature job.

Safety controls gồm:

- `force_destroy=false`;
- `prevent_destroy`;
- `deletion_policy=PREVENT`;
- API `ABANDON` để không tự disable;
- không dùng authoritative project IAM policy.

Terraform code trở thành desired state; `terraform plan` cho biết hạ tầng thật khác code ở đâu trước
khi áp dụng thay đổi.

## 14. Remote Terraform state và ADC

Đã cấu hình:

```text
Backend type : GCS
State bucket : pit-feature-store-dev-tfstate
Prefix       : pit-feature-store/dev
Region       : ASIA-SOUTHEAST1
Versioning   : true
```

Terraform local dùng Application Default Credentials, không dùng JSON key. State lưu mapping giữa
resource trong code và resource thật. Remote state tránh phụ thuộc một máy; versioning cho phép phục
hồi. State bucket tách khỏi data bucket vì đây là metadata điều khiển hạ tầng.

## 15. Import tài nguyên hiện có

Các resource đã tạo thủ công trước Terraform. Nếu không import, Terraform có thể cố tạo trùng. Ta đã
import 25 resource addresses gồm APIs, bucket, repository, service accounts, IAM bindings và Cloud
Run Job. Import chỉ ghi mapping vào state, không sửa resource.

Hai lỗi đã xử lý:

1. `terraform state show` cho address chưa có ghi stderr; PowerShell với
   `$ErrorActionPreference="Stop"` biến nó thành `NativeCommandError`. Script chuyển sang đọc
   `terraform state list` một lần.
2. PowerShell bỏ inner quotes trong address `for_each`; script escape quotes trước khi gọi
   `terraform.exe`.

Script hiện idempotent: address đã có được `[skip]`, address thiếu được `[import]`.

## 16. Review, apply và kiểm tra drift

Plan đầu tiên:

```text
Plan: 0 to add, 19 to change, 0 to destroy
```

Không có destroy/replace nhưng chưa apply ngay. Review phát hiện Cloud Run labels, client metadata và
bucket lifecycle cần mô tả sát resource hiện tại hơn. Code được sửa rồi tạo plan lần hai.

Plan đã duyệt chỉ có update in-place có chủ đích: thêm chống xóa, giữ APIs không tự disable, chuẩn
hóa labels và đồng bộ lifecycle. Không có IAM removal, image replacement, CPU/memory change hay
environment-variable change.

Sau apply, acceptance test trả:

```text
No changes. Your infrastructure matches the configuration.
terraform -detailed-exitcode: 0
```

Điều này chứng minh tại thời điểm kiểm tra:

```text
Terraform code = remote state = hạ tầng GCP thực tế
```

Nếu sau này có người sửa resource thủ công, `terraform plan` sẽ phát hiện configuration drift.

## 17. Kết quả hiện tại và bước tiếp theo

### Đã hoàn thành

- project, billing, budget và region;
- cloud configuration và structured logging;
- Docker images và tests;
- private GCS data bucket và Artifact Registry;
- least-privilege IAM;
- Cloud Build và Cloud Run smoke tests;
- Cloud Run ↔ GCS read/write;
- Terraform remote state, import, apply và zero-drift plan.

### Chưa hoàn thành

- upload raw IEEE-CIS lên GCS;
- chạy Bronze/Silver/PIT full-data trên Cloud Run;
- đo runtime, peak memory, bytes đọc/ghi và chi phí;
- daily orchestration, Scheduler và backfill workflow;
- BigQuery serving và monitoring dashboard.

### Luồng tiếp theo

```text
Chốt source commit và image digest
  → upload raw data kèm checksum
  → chạy Bronze/Silver trên Cloud Run
  → chạy PIT materialization
  → đo hiệu năng và chi phí
  → quyết định Cloud Run có phù hợp full workload hay không
```
