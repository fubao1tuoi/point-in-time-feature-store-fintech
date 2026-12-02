# GCP Implementation Log — Point-in-Time Correct Feature Store

## 1. Phạm vi

Tài liệu này ghi lại phần triển khai Google Cloud bắt đầu từ Tuần 3, sau khi 9 mốc local của
Tuần 2 đã hoàn thành. Nó tập trung vào:

- đã làm gì;
- tại sao cần làm;
- đã kiểm tra bằng cách nào;
- lỗi gặp phải và cách xử lý;
- giới hạn hiện tại;
- bước tiếp theo.

File này đồng thời là **implementation log và checklist nguồn** của giai đoạn cloud. Quy ước:

- `[x]`: đã có bằng chứng chạy thật hoặc validation thành công;
- `[ ]`: chưa hoàn thành, không được tick chỉ vì đã viết kế hoạch hoặc code nháp;
- sau khi hoàn thành task, tick ngay tại đây và cập nhật phần giải thích/bằng chứng tương ứng;
- [`GCP_PROJECT_PROGRESS.md`](../GCP_PROJECT_PROGRESS.md) là bản tổng quan ngắn và phải đồng bộ
  với file này;
- kế hoạch dài hạn nằm tại [`GCP_DEPLOYMENT_PLAN.md`](./GCP_DEPLOYMENT_PLAN.md).

Bản giải thích Tuần 3 theo trình tự, dành để đọc lại hoặc trình bày, nằm tại
[`GCP_WEEK3_EXPLAINED.md`](./GCP_WEEK3_EXPLAINED.md).

## 2. Checklist triển khai cloud

### Tuần 3 — Cloud foundation và Infrastructure as Code

#### 3.1. Project, billing và cấu hình

- [x] Tạo GCP project và liên kết billing account.
- [x] Tạo budget alert và chốt region `asia-southeast1`.
- [x] Cấu hình `gcloud` đúng account/project/region.
- [x] Tạo và validate cloud configuration không chứa secret.
- [x] Chuẩn hóa runtime paths và structured JSON logging.

#### 3.2. Container hóa

- [x] Viết multi-stage Dockerfile cho Linux amd64.
- [x] Tách runtime image và test image.
- [x] Chạy container bằng non-root UID/GID `10001:10001`.
- [x] Chạy full tests và Ruff trong Docker.
- [x] Chạy future-event invariance demo trong Docker.

#### 3.3. GCP foundation

- [x] Bật các Google Cloud APIs cần thiết.
- [x] Tạo private GCS data bucket, versioning, soft delete và lifecycle rules.
- [x] Tạo Artifact Registry với immutable tags.
- [x] Tạo runtime service account theo nguyên tắc quyền tối thiểu.
- [x] Tạo builder service account theo nguyên tắc quyền tối thiểu.
- [x] Build và publish image bằng Cloud Build ID.
- [x] Build và publish image bằng Git commit SHA.

#### 3.4. Cloud Run smoke tests

- [x] Tạo và chạy Cloud Run PIT smoke job.
- [x] Xác nhận future-event invariance pass trên Cloud Run.
- [x] Xác nhận Cloud Run ghi/đọc được GCS mount.
- [x] Dọn temporary object và temporary smoke job.
- [x] Deploy image Git SHA mới qua Terraform và xác nhận post-deploy zero drift.

#### 3.5. Terraform

- [x] Khai báo APIs, storage, Artifact Registry, service accounts, IAM và Cloud Run Job.
- [x] Thêm các cơ chế bảo vệ tài nguyên quan trọng khỏi bị xóa ngoài ý muốn.
- [x] Tạo example backend/tfvars và import script.
- [x] Chạy `terraform fmt` thành công.
- [x] Chạy `terraform validate` thành công.
- [x] Tạo private remote-state bucket riêng và bật versioning.
- [x] Thiết lập Application Default Credentials cho Terraform.
- [x] Khởi tạo GCS backend.
- [x] Import tài nguyên GCP hiện có vào Terraform state.
- [x] Chạy `terraform plan` và xác nhận không có destroy/replace ngoài ý muốn.
- [x] Xử lý configuration drift và đạt plan ổn định.

#### 3.6. Full-data cloud feasibility

Runbook thực thi: [`GCP_WEEK3_6_FULL_DATA_RUNBOOK.md`](./GCP_WEEK3_6_FULL_DATA_RUNBOOK.md).

- [x] Chốt cloud source/storage mapping: GCS bucket mount tại `/app/data`.
- [x] Upload raw IEEE-CIS vào private GCS prefix.
- [x] Kiểm tra kích thước và checksum raw inputs trên cloud.
- [x] Chạy Bronze full-data với dữ liệu thật trên Cloud Run.
- [x] Chạy Silver full-data với dữ liệu thật trên Cloud Run.
- [x] Chạy full-data PIT feasibility trên Cloud Run ở `8 vCPU / 32 GiB`; job chạm giới hạn RAM
  trong stage tính feature nên không materialize được output.
- [x] Ghi runtime, memory, bytes read/write và chi phí ước tính.
- [x] Chốt **NO-GO** cho implementation PIT in-memory hiện tại trên Cloud Run Jobs.

Raw upload ngày 2026-11-26:

```text
Prefix     : gs://pit-feature-store-dev-pit-data-dev/raw/
Objects    : 4
Total bytes: 1,348,872,842
Size match : local = GCS
```

SHA-256 chưa được tick ở bước này; cần checksum audit đọc lại nội dung object qua Cloud Run mount.

Checksum audit sau đó hoàn thành:

```text
Execution : pit-raw-audit-b96r2
Start UTC : 2026-11-26T08:33:06Z
End UTC   : 2026-11-26T08:33:32Z
Algorithm : SHA-256
Files     : 4/4 size match, 4/4 SHA match
Result    : PASS
```

Bronze full-data hoàn thành:

```text
Execution    : pit-ingest-cpqkg
Run ID       : bronze_20261126T090325_fe0c8f4a
Duration     : 84.501 seconds
Sources      : 4/4 validated
Rows         : 590,540 + 144,233 + 506,691 + 141,907
Output bytes : 132,936,843
Checksums    : match raw audit
Result       : PASS
```

Silver attempt đầu tiên `pit-silver-full-fnj7b` đã hoàn thành stages 1–4 và quality checks:

```text
Rows/fingerprint: rows=1,097,231; xor64=639833720895389193
Write stage      : 28.4 seconds
Failure stage    : 5/6 publish
Error            : OSError [Errno 24] Too many open files
Operation        : directory os.replace on GCS FUSE
```

Canonical `silver/transactions` không được tạo và TemporaryDirectory đã dọn staged files; prefix
`silver/` còn 0 bytes nên không cần destructive cleanup. Đây không phải lỗi tính toán hay memory mà
là local directory-rename semantics không phù hợp object storage. Silver đã được bổ sung strategy
`copy-validate`: copy từng file, reconcile relative paths/sizes, chỉ sau đó dọn staging; strategy
local `atomic-rename` vẫn là mặc định. Unit tests `5 passed` và Ruff pass. Cần build/deploy image mới
trước khi retry.

Retry đã dùng source commit `a2f3d8768f2a`, image digest
`sha256:7f40092dcce166c5911a85507a093fe3dc35f0b3eba44853a183eaa196834db9`. Trước build,
`.gcloudignore` được bổ sung để loại `.terraform`, local tfvars, backend, plan và review files; build
context giảm từ 137.2 MiB xuống 885.8 KiB và unsafe file count bằng 0.

```text
Cloud Build ID : dacb89a0-fdcf-4e27-bdb0-ef4953a412e1
Execution      : pit-silver-full-g75xw
Run ID         : silver_20261126T094402_c6186c93
Pipeline time  : 91.125 seconds
Execution time : 1m48.01s
Rows           : 1,097,231
Parquet files  : 13
Output bytes   : 109,706,193
Fingerprint    : rows=1097231;xor64=639833720895389193
Publish        : copy-validate
Result         : PASS
```

Trước PIT full-data, offline materializer cũng được audit và phát hiện initial publish còn dùng
directory rename. Code đã bổ sung `--publish-strategy copy-validate` cho initial materialization,
ghi strategy vào manifest và từ chối dùng strategy này cho backfill cho tới khi cloud-safe backfill
contract hoàn thành ở Tuần 4. Full suite `98 passed`, Ruff và diff check pass. Cần commit/build image
mới trước khi tạo PIT full-data job.

PIT full-data feasibility đã chạy bằng image digest
`sha256:d9dac55a5da0033d600ad7bb233b91bc8d428b16879363316e6fce8a55dcb550`:

```text
Execution       : pit-features-full-4x77d
Start UTC       : 2026-11-26T11:26:38.636992Z
Completion UTC  : 2026-11-26T11:35:10.384327Z
Elapsed         : khoảng 511.747 giây (8 phút 31.747 giây)
Resources       : 8 vCPU / 32 GiB (mức tối đa đã chọn cho Cloud Run Job)
Completed stage : validate registry
Failure stage   : computing primary and secondary PIT feature views
Failure         : configured memory limit reached
Silver input    : 109,706,193 bytes; 1,097,231 rows
Offline output  : 0 bytes; không có canonical/staging prefix cần dọn
Result          : NO-GO cho implementation PIT in-memory hiện tại trên Cloud Run
```

Lượng tài nguyên cấp phát trong lần chạy xấp xỉ `4,093.976 vCPU-seconds` và `16,375.904
GiB-seconds`. Theo đơn giá Cloud Run Jobs Tier 2 tại Singapore ở thời điểm kiểm tra
(`$0.000024/vCPU-second`, `$0.0000025/GiB-second`), gross compute estimate trước free tier khoảng
`$0.1392`; số tiền thực tế có thể thấp hơn do free tier/credit và cần đối chiếu Billing Report.
CPU utilization cực đại chưa được trích xuất; memory đạt giới hạn cấu hình nên tín hiệu quyết định
NO-GO là rõ ràng. Không retry cùng thuật toán/cấu hình vì sẽ lặp lại OOM và phát sinh thêm chi phí.

Kết luận này không có nghĩa pipeline thất bại: Bronze và Silver đã chạy full-data thành công, còn
feasibility spike đã chứng minh phần PIT hiện tại không phù hợp với giới hạn bộ nhớ Cloud Run. Bước
tiếp theo là giảm memory footprint bằng tính theo partition/entity/window hoặc chuyển phép tính nặng
sang BigQuery SQL, Dataflow hay Dataproc; Cloud Run vẫn có thể điều phối các job nhẹ.

#### Khắc phục memory pressure sau feasibility spike

Offline materializer đã được refactor để không còn giữ full primary và secondary feature tables
trong RAM cùng lúc:

1. Liệt kê các `observation_date` thuộc phạm vi cần chạy.
2. Mỗi lượt chỉ tạo observations của một ngày.
3. Lọc history xuống các entity xuất hiện trong ngày đó và chỉ lấy tới prediction cutoff.
4. Tính primary view, ghi Parquet tạm rồi giải phóng bảng RAM.
5. Tính secondary view theo cách tương tự.
6. Join hai Parquet tạm theo `TransactionID`, ghi đúng một output partition rồi sang ngày kế tiếp.
7. Cấu hình DuckDB `memory_limit=20GB` để chừa khoảng 12 GiB cho Python, DuckDB metadata, GCS FUSE
   và temporary files.

Manifest mới ghi rõ `partition_strategy`, `entity_view_strategy`, work root và memory limit. Golden
materialization, schema 20 PIT features, cleanup work files và backfill tests đều pass. Full cloud
retry vẫn phải dùng image mới; kết quả NO-GO cũ được giữ làm bằng chứng trước tối ưu.

Lưu ý: writable filesystem và `/tmp` của Cloud Run là **in-memory**, không phải SSD tách biệt. Vì
vậy giải pháp không phụ thuộc vào việc spill một bảng khổng lồ xuống `/tmp`; nó giảm kích thước trước
bằng daily partition, chỉ giữ hai file trung gian nhỏ của một ngày và xóa ngay sau khi join. Nếu
temporary files vẫn lớn đến mức chạm memory thì Cloud Run vẫn không phù hợp và bước PIT phải chuyển
sang compute có disk thật hoặc engine phân tán.

Full-data retry sau tối ưu đã hoàn thành thành công:

```text
Execution       : pit-features-full-v5mzx
Run ID          : offline_20261126T163700_5ddf5437
Start UTC       : 2026-11-26T16:37:00.843189Z
Completed UTC   : 2026-11-26T19:17:16.085163Z
Pipeline time   : 9,615.242 giây (khoảng 2 giờ 40 phút 15 giây)
Resources       : 8 vCPU / 32 GiB; DuckDB limit 20GB
Rows            : 1,097,231
Unique IDs      : 1,097,231
Partitions      : 365 daily observation partitions
Features        : 20 PIT feature columns
Output size     : 52,542,943 bytes
Manifest status : success
Publish         : copy-validate
Result          : PASS, không OOM
```

Kết quả thay đổi quyết định từ NO-GO của implementation in-memory cũ thành **GO có điều kiện** cho
implementation partitioned mới. Cloud Run phù hợp để xử lý một ngày mới và có thể chạy initial
backfill ở quy mô IEEE-CIS. Tuy nhiên full backfill mất khoảng 2 giờ 40 phút, nên vận hành hằng ngày
phải chỉ tính partition mới; không chạy lại toàn bộ 365 ngày nếu không có nhu cầu backfill thực sự.

### Tuần 4 — Daily pipeline và backfill an toàn

- [x] Thiết kế và code run-scoped immutable output prefixes.
- [x] Thêm typed staging/published/failed manifests và optimistic catalog pointer.
- [x] Unit-test failed run không visible, valid publish và stale generation conflict.
- [ ] Chạy GCS publish-contract smoke và tích hợp vào các data jobs.
- [x] Hoàn thiện daily incremental contract theo `processing_date`.
- [x] Hoàn thiện idempotent rerun contract.
- [x] Hoàn thiện backfill, validation, publish và rollback contract ở mức code/unit test.
- [x] Khai báo incremental feature Cloud Run Job bằng Terraform.
- [x] Khai báo Workflows điều phối daily/backfill bằng Terraform.
- [x] Khai báo Cloud Scheduler ở trạng thái paused để acceptance test an toàn.
- [x] Chạy GCS smoke, Workflow daily, backfill, rollback và Scheduler acceptance thật trên GCP.

#### 4.1. Cloud-safe publish contract

Module `src/pit_feature_store/cloud_publish.py` tách trạng thái của một run khỏi catalog mà consumer
đọc. Layout logic:

```text
datasets/<dataset>/v<version>/runs/<run_id>/
  data/...
  manifests/STAGING.json
  manifests/PUBLISHED.json hoặc FAILED.json

catalog/<dataset>/v<version>.json
```

Mỗi state manifest là object immutable, tạo với `if_generation_match=0`. Run đang `STAGING` hoặc đã
`FAILED` không cập nhật catalog nên consumer không thể nhìn thấy partial output. Sau khi schema, row
count, unique grain, file size/SHA-256 và semantic fingerprint hợp lệ, publisher mới tạo
`PUBLISHED.json` và đổi catalog pointer.

Catalog update dùng object generation làm optimistic lock. Publisher phải cung cấp generation mà nó
đã đọc; nếu publisher khác đã cập nhật catalog trước, GCS trả precondition failure và run cũ không thể
ghi đè quyết định mới. Consumer không đoán folder mới nhất mà resolve catalog rồi kiểm tra manifest
thực sự ở trạng thái `PUBLISHED`.

Tests hiện có:

```text
failed/staging run is invisible
validated run resolves through catalog
stale catalog generation cannot overwrite newer publish
state documents are immutable
```

Docker suite sau khi hoàn thiện implementation Tuần 4: `114 passed`; Ruff và diff check pass. CLI
`smoke-cloud-publish` đã được thêm
để kiểm tra generation precondition thật trên một prefix GCS cô lập. Chưa tick tích hợp pipeline cho
tới khi Bronze/Silver/PIT thực sự ghi theo run prefix và consumer đọc qua catalog.

#### 4.2. Daily rolling three-day contract

Project chốt chạy pipeline mỗi ngày nhưng mỗi lần tái tính ba observation dates gần nhất. Workflow
chạy ngày `D` dùng UTC boundaries:

```text
processing_start = D - 3 days
processing_end   = D             # exclusive
```

Ví dụ execution ngày 11/11 xử lý observations từ `08/11 00:00 UTC` tới trước `11/11 00:00 UTC`, tức
các ngày 08, 09 và 10/11. Run ngày hôm sau xử lý 09, 10 và 11/11. Window chồng lặp giúp dữ liệu đến
muộn trong ba ngày gần nhất được đưa vào feature mới.

Ba ngày chỉ giới hạn observations/output. PIT computation vẫn đọc lịch sử cần thiết trước từng
`prediction_time`. Mỗi daily run ghi một immutable run prefix mới. Sau khi toàn bộ partition pass
schema/row/checksum/PIT checks, catalog mới đổi pointer của ba ngày tương ứng. Partition cũ không bị
xóa trước khi chạy; nếu run fail, consumer tiếp tục đọc phiên bản trước.

#### 4.3. Manual backfill replacement contract

Backfill nhận `start_date`, `end_date` exclusive, `reason`, `requested_by`, version và `run_id`. Ví dụ
cần làm lại ngày 10 và 11/11:

```yaml
mode: backfill
start_date: "2026-11-10"
end_date: "2026-11-12"
reason: "missing source delivery"
requested_by: "operator-email"
```

Pipeline tái tính đúng hai observation partitions, validate trong run prefix mới, rồi atomically đổi
partition pointers ngày 10 và 11/11. Đây là "replace" an toàn, không phải xóa vật lý trước. Output cũ
trở thành inactive để rollback; lifecycle policy có thể xóa sau retention period. Cloud Scheduler chỉ
kích hoạt daily workflow; manual backfill nên gọi Workflow execution với parameters, vì Scheduler
không phải form nhập ngày tùy ý.

### Tuần 5 — Serving, monitoring và demo

- [ ] Tạo BigQuery dataset và các bảng phục vụ demo.
- [ ] Tạo dashboard và alert cho pipeline.
- [ ] So sánh checksum, row count và PIT features giữa local/cloud.
- [ ] Demo daily run, future invariance, backfill và failed-run isolation.
- [ ] Hoàn thiện runbook, cost report và tài liệu báo cáo.

## 3. Điểm xuất phát sau Tuần 2

Sau Tuần 2, project đã có pipeline chạy local từ raw data tới Bronze, Silver, PIT features,
offline store, training dataset, CatBoost baseline, hardening tests và tài liệu. Tuy nhiên code
vẫn chủ yếu chạy trên Windows local và outputs nằm trên local filesystem.

Mục tiêu cloud không phải viết lại toàn bộ pipeline. Mục tiêu là:

```text
Giữ logic Python/DuckDB hiện có
→ đóng gói môi trường chạy nhất quán
→ đưa storage và compute lên GCP
→ giữ PIT correctness, reproducibility và safe backfill
```

## 4. Project, billing và region

### 4.1. Việc đã làm

- Tạo project `pit-feature-store-dev` trong organization hiện có.
- Liên kết billing account.
- Tạo monthly budget 200.000 VND và các ngưỡng email cảnh báo.
- Chọn `asia-southeast1` làm region chính.
- Cấu hình `gcloud` dùng đúng account và project.

### 4.2. Tại sao cần làm trước compute?

Budget alert không tự dừng tài nguyên, nhưng giúp phát hiện chi phí tăng bất thường. Region được
chốt sớm để bucket, Artifact Registry, Cloud Run và BigQuery không bị đặt khác vùng, tránh latency
và network transfer không cần thiết.

### 4.3. Kiểm chứng

```text
Project: PIT Feature Store
Project ID: pit-feature-store-dev
Lifecycle: ACTIVE
Billing enabled: true
Cloud Run region: asia-southeast1
```

## 5. Cloud configuration và structured logging

### 5.1. Vấn đề cần giải quyết

Local sử dụng Windows path, trong khi Cloud Run container dùng Linux path:

```text
Local: D:\AITC VinUni\Fintech project\data
Cloud: /mnt/pit-data
```

Ngoài path, project/region/bucket/job names cũng không nên viết cứng trong pipeline code.

### 5.2. Implementation

- `configs/cloud/dev.yaml`: non-secret cloud contract.
- `cloud_configuration.py`: expand environment variables và validate names/paths.
- `structured_logging.py`: one-line JSON logs phù hợp Cloud Logging.
- `validate_cloud_config.py`: CLI kiểm tra effective configuration.

Các runtime paths luôn là `PurePosixPath`. Việc này sửa lỗi Windows từng biến
`/mnt/pit-data` thành `\mnt\pit-data` khi validate trên máy local.

### 5.3. Metrics/log fields đã chuẩn hóa

```text
timestamp_utc
run_id
stage
processing_date
version
row_count
duration_seconds
status
message
extra
```

Những field này giúp lọc log theo một run, một ngày xử lý hoặc một pipeline stage.

### 5.4. Kiểm chứng

- 4 cloud-specific unit tests pass.
- Ruff pass.
- Validator local và trong Linux container đều trả `status=success`.
- Effective paths đều là `/mnt/pit-data/...`.

## 6. Docker containerization

### 6.1. Tại sao cần Docker?

Docker đóng gói Python, DuckDB, PyArrow, CatBoost, system libraries và pipeline code thành cùng
một image. Image được test local chính là image Cloud Build/Cloud Run sử dụng, giảm sai khác môi
trường.

### 6.2. Thiết kế

- `builder` stage tạo Python wheel.
- `runtime` stage chỉ chứa dependency/code/config cần chạy.
- `test` stage bổ sung pytest/Ruff và test sources.
- Runtime chạy bằng UID/GID `10001:10001`.
- `tini` forward termination signals cho batch job.
- Entrypoint dispatch command được truyền từ từng Cloud Run Job.

`.dockerignore` loại raw data, Parquet, artifacts, models, credentials, PDF và virtual environment.

### 6.3. Lỗi test image và bài học

Lệnh `docker run --rm pit-feature-store:test` ban đầu cho kết quả:

```text
93 passed, 3 failed
```

Ba test cần preprocessing artifact và training manifest đã được sinh từ pipeline, nhưng hai thư
mục này cố ý không nằm trong image. Test pass đầy đủ khi mount chúng read-only:

```text
96 passed
```

Điều này khẳng định image không chứa output phụ thuộc một lần chạy cụ thể. Code nằm trong image;
data/artifacts được cung cấp từ storage bên ngoài.

### 6.4. PIT demo

Future-event demo tạo hai events trước observation và thêm một future event sau đó. Cả 10 PIT
features của past observation giữ nguyên. Demo pass cả local container và cloud container.

## 7. APIs và PowerShell argument handling

### 7.1. Lỗi gặp phải

Truyền PowerShell array trực tiếp vào `gcloud services enable` tạo lỗi:

```text
SERVICE_CONFIG_NOT_FOUND_OR_PERMISSION_DENIED
```

IAM thực tế đúng (`roles/owner`), Service Usage API enabled và organization policy `allowAll`.
Một API riêng lẻ bật thành công.

### 7.2. Nguyên nhân và cách xử lý

Native argument handling của PowerShell trên máy đã ghép mảng không như mong đợi. Các API được
bật tuần tự trong vòng lặp; toàn bộ required APIs sau đó có trạng thái `Enabled=True`.

### 7.3. Bài học

Với native CLI nhận nhiều positional values, dùng vòng lặp hoặc truyền literal arguments thay vì
giả định PowerShell array luôn được tách đúng.

## 8. Cloud Storage

### 8.1. Data bucket

```text
pit-feature-store-dev-pit-data-dev
Location: ASIA-SOUTHEAST1
Class: STANDARD
```

Security/durability settings:

- public access prevention `enforced`;
- uniform bucket-level access;
- object versioning;
- soft delete 7 ngày;
- lifecycle xóa noncurrent version sau 7 ngày nếu có version mới hơn;
- lifecycle dọn `staging/`, `tmp/`, `failed/` sau 7 ngày.

### 8.2. Tại sao cần các cài đặt này?

- Private + uniform access giảm nguy cơ ACL/public exposure.
- Versioning và soft delete hỗ trợ phục hồi khi ghi đè/xóa nhầm.
- Lifecycle ngăn staging và version cũ tích lũy chi phí vô hạn.
- Bucket cùng region với compute giảm data transfer và latency.

Raw IEEE-CIS chưa được upload ở giai đoạn này.

## 9. Artifact Registry và image version

Repository:

```text
asia-southeast1-docker.pkg.dev/pit-feature-store-dev/pit-feature-store
```

Đây là private Docker repository với immutable tags. Image đã publish:

```text
pipeline:build-583532b6-d303-403b-ae86-f5018a0bb027
digest: sha256:007eb0a769c083efa48b45a6ffad4e2649c8be1b58959530d65e081895efd00d
```

Digest là content identity. Nếu bất kỳ byte nào trong image thay đổi, digest thay đổi. Cloud Run
job pin bằng digest để không vô tình chạy image khác cùng tag.

Vulnerability scanning chưa bật trong MVP để không tạo chi phí ngoài phạm vi. Security checks
hiện dựa trên multi-stage image, non-root, dependency constraints, tests và isolated IAM.

## 10. Service accounts và IAM

### 10.1. Runtime identity

`pit-runner-dev` chỉ có `roles/storage.objectUser` trên data bucket. Nó có thể đọc/ghi/delete
objects phục vụ backfill nhưng không thể xóa bucket, sửa lifecycle, public bucket hoặc quản trị IAM.

### 10.2. Build identity

`pit-builder-dev` có:

- Artifact Registry writer trên đúng repository;
- Logs Writer;
- Service Usage Consumer;
- object viewer + legacy bucket reader trên Cloud Build source bucket.

Builder không có quyền xử lý data bucket và không phải project Owner/Editor.

### 10.3. Lỗi source archive 403

Cloud Build đầu tiên thất bại trước Docker build vì builder không có `storage.objects.get` trên
bucket `pit-feature-store-dev_cloudbuild`. Tài khoản người dùng upload source tarball, nhưng custom
builder service account phải đọc archive đó. Quyền read-only được cấp đúng bucket rồi build pass.

Không tạo hoặc download service-account JSON key trong toàn bộ quá trình.

## 11. Cloud Build

`cloudbuild.yaml` thực hiện:

```text
Build runtime image
        ↓
Run future-event invariance demo
        ↓
Verify image user = 10001:10001
        ↓
Chỉ khi tất cả pass mới publish image
```

`.gcloudignore` đảm bảo source archive không chứa data, artifact, model, PDF, `.venv` hoặc
credential.

Kết quả xác nhận:

```text
Build ID : 583532b6-d303-403b-ae86-f5018a0bb027
Duration : 2m34s
Status   : SUCCESS
```

Ngày 2026-11-25, image mới được build từ working tree sạch tại Git commit
`19b48614ab431c4144956cc8e867a760aa5f6503` và publish bằng tag rút gọn `19b48614ab43`:

```text
Build ID : 02e3408d-36e4-4d1b-9160-e48fa091b958
Status   : SUCCESS
Image tag: pipeline:19b48614ab43
Digest   : sha256:ae353cc1bf34c82849aac3e2ec0955eceecf6b8e9bd7f35dc070c68cda1592f2
PIT demo : PASS
User     : 10001:10001
```

Tag Git SHA cho biết image được build từ source commit nào; digest xác định bất biến nội dung image.
Cloud Run job sau đó được chuyển sang digest mới bằng Terraform plan/review riêng.

## 12. Cloud Run smoke tests

### 12.1. PIT job

Job `pit-features` dùng:

```text
Image          : pinned sha256 digest
Service account: pit-runner-dev
CPU / memory   : 1 CPU / 1 GiB
Retries        : 0
Timeout        : 600 seconds
```

Execution `pit-features-5c8xt` hoàn thành `1/1`; Cloud Logging ghi nhận 10 features không đổi sau
khi thêm future event.

Ngày 2026-11-25, image từ Git SHA `19b48614ab43` được deploy bằng saved Terraform plan. Plan chỉ
thay `containers.image` và được review trước apply:

```text
Terraform apply : 0 added, 1 changed, 0 destroyed
Image digest    : sha256:ae353cc1bf34c82849aac3e2ec0955eceecf6b8e9bd7f35dc070c68cda1592f2
Execution       : pit-features-rgjq9
Cloud Run       : 1/1 complete
PIT demo        : PASS
Post-deploy plan: No changes
Detailed exit   : 0
```

Như vậy image đã publish không chỉ tồn tại trong Artifact Registry mà đã thực sự được Cloud Run kéo
và chạy thành công. Post-deploy plan xác nhận Terraform code, remote state và resource thật tiếp tục
đồng bộ.

### 12.2. Storage mount job

Temporary job mount data bucket tại `/mnt/pit-data` bằng Cloud Storage FUSE với UID/GID `10001`.
Job đã:

1. tạo object chứa `cloud-run-storage-write-ok`;
2. đọc lại trong container;
3. được kiểm tra bằng `gcloud storage cat` từ bên ngoài;
4. xóa object và temporary job sau kiểm chứng.

Execution ID: `pit-storage-smoke-w2fps`.

### 12.3. Giới hạn của smoke test

Smoke test chứng minh image, IAM, Cloud Run, Logging và basic GCS I/O hoạt động. Nó chưa chứng minh:

- full IEEE-CIS vừa memory;
- DuckDB temp strategy ổn định;
- full PIT runtime chấp nhận được;
- GCS FUSE phù hợp cho publish semantics;
- chi phí production.

Cloud Storage FUSE không hoàn toàn POSIX và không có file locking đáng tin cậy cho concurrent
writes. Vì vậy safe publish vẫn phải dùng run-scoped prefix + validated manifest/catalog pointer.

## 13. Kiến trúc và tài liệu

Đã tạo:

- [`GCP_DEPLOYMENT_PLAN.md`](./GCP_DEPLOYMENT_PLAN.md): roadmap tuần 3–5.
- [`GCP_CLOUD_PIPELINE_ARCHITECTURE.md`](./GCP_CLOUD_PIPELINE_ARCHITECTURE.md): kiến trúc logic.
- [`GCP_CLOUD_PIPELINE_ARCHITECTURE.pdf`](./GCP_CLOUD_PIPELINE_ARCHITECTURE.pdf): sơ đồ A4 ngang.
- [`GCP_WEEK3_1_CLOUD_CONFIGURATION.md`](./GCP_WEEK3_1_CLOUD_CONFIGURATION.md): hướng dẫn setup.

Sơ đồ mục tiêu:

```text
Cloud Scheduler
      ↓
Google Workflows
      ↓
Bronze Job → Silver Job → PIT Job → Scoring Job
      ↓             ↓           ↓          ↓
                 Cloud Storage
      ↓
Cloud Logging / Monitoring / BigQuery
```

## 14. Terraform — trạng thái hiện tại

### 14.1. Code đã tạo

`infra/terraform/` khai báo:

- required APIs;
- data bucket và lifecycle;
- Artifact Registry;
- runner/builder service accounts;
- non-authoritative IAM member grants;
- existing Cloud Run feature job;
- outputs;
- backend/tfvars examples;
- idempotent import script.

Safety controls:

- `force_destroy=false`;
- `prevent_destroy`;
- resource deletion policies;
- APIs không bị disable khi bỏ khỏi state;
- state/tfvars/plan files bị Git ignore.

### 14.2. Validation

```text
Terraform CLI    : 1.16.4
Google provider  : 8.12.0
terraform fmt    : pass
terraform validate: Success
```

Lần import đầu tiên dừng trước khi import resource vì script dùng `terraform state show` để dò
resource chưa có. Đây vốn là kết quả dự kiến, nhưng Windows PowerShell chuyển stderr của lệnh đó
thành `NativeCommandError` do script đặt `$ErrorActionPreference = "Stop"`. Script đã được sửa để:

1. đọc `terraform state list` một lần;
2. bỏ qua address đã có trong state;
3. import address còn thiếu;
4. cập nhật danh sách trong bộ nhớ sau mỗi import.

Sau khi sửa, PowerShell parser, `terraform fmt -check -recursive`, `terraform validate` và
`git diff --check` đều pass. Import vẫn để trạng thái chưa hoàn thành cho tới khi toàn bộ resources
được nhập thành công.

Lần chạy tiếp theo phát hiện thêm một khác biệt khi Windows PowerShell truyền địa chỉ `for_each`
cho native executable. Address đúng trong biến là
`google_project_service.required["artifactregistry.googleapis.com"]`, nhưng `terraform.exe` nhận
thành `google_project_service.required[artifactregistry.googleapis.com]` nên báo `Index value
required`. Trước khi gọi `terraform import`, script hiện escape inner quotes thành `\"`; kiểm tra
read-only bằng `terraform state show` xác nhận Terraform parse đúng address và chỉ báo resource chưa
có trong state. Script syntax, fmt, validate và diff check tiếp tục pass.

### 14.3. Remote state, import và plan review

Đã xác nhận:

```text
Backend type : gcs
State bucket : pit-feature-store-dev-tfstate
State prefix : pit-feature-store/dev
Location     : ASIA-SOUTHEAST1
Versioning   : true
Imported     : 25 resource addresses
```

Plan đầu tiên sau import trả `0 to add, 19 to change, 0 to destroy`. Không có destroy/replace,
nhưng chưa apply vì còn hai drift không cần thiết:

- Cloud Run định bỏ labels khỏi execution template và bỏ metadata `client/client_version`;
- bucket lifecycle chưa khai báo tường minh `with_state = "ANY"`.

Terraform đã được sửa để giữ template labels, bỏ qua client metadata do `gcloud` quản lý và giữ
đúng lifecycle state hiện tại. Cần tạo plan mới và review lại trước khi đánh dấu plan ổn định.

Plan review lần hai sau khi sửa:

```text
Plan: 0 to add, 19 to change, 0 to destroy
Action types: update in-place only
Replace: none
IAM changes: none
```

Các update còn lại đều có chủ đích: thêm deletion protection trong Terraform, giữ APIs không bị
disable khi resource rời state, chuẩn hóa labels và đồng bộ lifecycle rule tương đương hiện có.
Plan này đã được apply sau khi review. Post-apply refresh plan trả:

```text
No changes. Your infrastructure matches the configuration.
terraform -detailed-exitcode: 0
```

Kết quả này chứng minh configuration, remote state và hạ tầng GCP thực tế đang đồng bộ; không còn
configuration drift tại thời điểm kiểm tra.

## 15. Git checkpoint

Cloud foundation trước Terraform đã được commit/push:

```text
Commit : 2af5f12
Branch : main
Message: Add validated GCP container and cloud foundation
```

Raw data, credentials, virtual environments và local paper không nằm trong commit.

## 16. Việc tiếp theo

Thứ tự an toàn:

```text
Tạo private remote-state bucket
        ↓
Bật state versioning
        ↓
Thiết lập ADC
        ↓
terraform init với GCS backend
        ↓
Import existing resources
        ↓
terraform plan
        ↓
Review: không destroy/replace
        ↓
Chỉ apply khi đã xác nhận
```

Sau Terraform mới tiếp tục cloud-safe publish contract và full-data feasibility spike.

## 17. Tuần 4 — Cloud acceptance evidence

### 17.1. Image và hạ tầng

- Git commit nguồn: `b6ef8ae1a035c1a1582886ae935d1d2c7fd8d2f7`.
- Runtime image: `sha256:684a25af46a82e0abff90a5445005406adaacf22a8e9157627de694ff46dc5bf`.
- Local gate trước deploy: `114 passed`, Ruff pass, diff check pass.
- Workflow: `pit-daily-pipeline`, trạng thái `ACTIVE`.
- Scheduler: `pit-daily-trigger`, lịch `00:30 UTC`, trả về `PAUSED` sau acceptance.

Lần tạo Workflow đầu tiên phát hiện project chưa có Workflows service agent. Service identity được
tạo qua Service Usage API và có `roles/workflows.serviceAgent`. YAML parser sau đó phát hiện biểu
thức `raise` chứa dấu hai chấm chưa được quote; template đã được sửa trước khi deploy lại.

Workflow chạy được job nhưng ban đầu thiếu `run.operations.get` để chờ long-running operation. IAM
được harden bằng `roles/run.viewer` ở project level, trong khi quyền chạy với overrides vẫn là
`roles/run.developer` chỉ trên incremental job.

### 17.2. GCS publish-contract smoke

Execution `pit-publish-contract-smoke-hsv7h` trả:

```text
status                = PASS
failed_run_visible    = false
published_run_id      = published-run
catalog_generation    = 1795751174668710
```

Evidence giữ tại prefix cô lập `smoke-tests/cloud-publish/d4935d9d2cd547da832603756dc91bca`.
Run lỗi có `STAGING` và `FAILED` manifests nhưng catalog không trỏ tới nó; run hợp lệ có
`PUBLISHED` manifest và được consumer resolve.

### 17.3. Daily, idempotency và rolling overlap

Daily run đầu tiên:

```text
run_id                     = daily_20170110_v1
observation dates          = 2017-01-07, 08, 09
rows                       = 11,502
catalog generation         = 0 → 1795751517287278
Cloud Run execution        = pit-features-incremental-n5wkt
```

Workflow lần đầu báo lỗi theo dõi operation do IAM, nhưng Cloud Run phía dưới hoàn tất và publish
đúng. Sau IAM fix, rerun cùng `run_id` trả `ALREADY_PUBLISHED` mà không tính lại partition, chứng minh
idempotency.

Run ngày kế tiếp `daily_20170111_v1` tạo ngày 08, 09, 10 với 11,692 rows. Catalog giữ ngày 07 ở run
cũ, chuyển 08–09 sang run mới và thêm ngày 10. Không có delete-first.

### 17.4. Backfill và rollback

Backfill `[2017-01-08, 2017-01-10)`:

```text
run_id                     = backfill_20170108_20170110_v1
rows                       = 7,785
catalog generation         = 1795752808504371 → 1795753057318375
```

Rollback execution `pit-feature-rollback-smoke-4hkns` chuyển pointers ngày 08–09 về
`daily_20170111_v1` bằng expected generation. Generation mới là `1795754391261994`. Output backfill
vẫn còn nguyên trên GCS để audit; rollback chỉ đổi catalog, không xóa dữ liệu.

### 17.5. Scheduler acceptance

Ngày test `2017-01-10` không còn hợp lệ sau rolling overlap vì các pointers 08–09 đã thuộc run mới
hơn; immutable precondition trả 412 và ngăn run cũ chiếm lại catalog. Đây là failure an toàn.

Scheduler acceptance được chuyển sang ngày chưa chạy `2017-01-12`. Execution Workflow
`d0758d74-1262-4778-a4fa-2ba18ce7a96b` kết thúc `SUCCEEDED`, tạo run `daily_20170112_v1`:

```text
observation dates          = 2017-01-09, 10, 11
rows                       = 11,351
catalog generation         = 1795754391261994 → 1795755034269756
Cloud Run duration         = 1m55.79s
```

Chuỗi `Scheduler → Workflow → Cloud Run → GCS publish` đã chạy end-to-end. Scheduler được pause lại
vì dataset IEEE-CIS không có dữ liệu ở ngày hiện tại.

## 18. Tuần 5 — Publish approved model bundle

Model v1 đã được train và đánh giá ở Mốc 7 trên toàn bộ 590.540 transaction có `isFraud`. Phần Kaggle
test trong offline store không có label nên không tham gia train/evaluation. Audit trước publish xác
nhận training dataset có unique grain, không thiếu PIT feature row, không còn null trong 55 model
features và checksum của hai file model khớp model manifest.

Active variant được chọn là `raw_plus_pit_mvp`, gồm 15 raw features, 20 PIT features và 20 missing
indicators. Decision threshold `0.9069188733809237` lấy từ validation operating point có target FPR
1%; internal-test ROC-AUC là `0.8290818684`, PR-AUC là `0.2542767708`.

Command `publish-model-bundle` validate các quan hệ trước khi publish:

- model bytes phải khớp SHA-256 trong model manifest;
- preprocessor phải khớp checksum mà model đã dùng;
- evaluation report phải thuộc đúng training run;
- active variant phải có đúng 55 feature names duy nhất;
- target Recall@FPR phải tồn tại trong validation metrics.

Model được publish theo run bất biến:

```text
published/models/fraud_detection/v1/runs/models_20261112T035049_3b581318/
  artifacts/
    model_bundle/
    preprocessing/
    evaluation/
    lineage/
  manifests/
    STAGING.json
    PUBLISHED.json
```

Sau khi đủ artifact và PUBLISHED manifest, active catalog mới được tạo tại:

```text
published/catalog/models/fraud_detection/active.json
```

Catalog chứa run ID, model object, preprocessing object, feature version, training dataset version,
55 feature names và decision policy. Đối chiếu sau upload cho thấy model object trên GCS và local cùng
`41.149.800` bytes. Scoring job tiếp theo phải resolve model qua catalog này, không hard-code đường
dẫn một file `.cbm` cụ thể.

## 19. Tuần 5 — Resolve active model và feature partitions

Module `serving_resolver.py` được thêm để tạo một scoring resolution plan trước khi đọc Parquet hoặc
chạy CatBoost. Resolver không tìm folder mới nhất và không nhận đường dẫn model tùy ý. Nó chỉ đọc hai
nguồn sự thật:

```text
published/catalog/models/fraud_detection/active.json
published/catalog/transaction_features/v1/partitions.json
```

Model resolver đọc active catalog, sau đó đọc ngược PUBLISHED model manifest. Catalog và manifest
phải khớp run ID, model version, active variant và toàn bộ feature list. Feature list được tách thành
15 raw, 20 PIT và 20 missing indicators; missing indicator phải có quan hệ một-một với PIT feature.

Feature resolver nhận danh sách observation dates, yêu cầu mỗi ngày tồn tại trong partition catalog,
đọc đúng manifest mà reference chỉ tới và kiểm tra:

- manifest có state `PUBLISHED`;
- manifest run ID khớp partition reference;
- feature version khớp version model yêu cầu;
- có validation evidence và row count lớn hơn 0;
- schema chứa đủ 20 PIT columns của active model.

Output là `ScoringResolutionPlan`, chứa model catalog generation, feature catalog generation, ba nhóm
feature names và danh sách data prefix/run ID/fingerprint của từng partition. Hai generation được
đóng băng vào plan để scoring/publish phía sau có thể phát hiện catalog thay đổi trong lúc execution.

Tám test của model registry và serving resolver đều pass; Ruff và diff check pass. Đối chiếu thật trên
GCS cho các ngày 11, 12 và 13/01/2017 cho thấy cả ba trỏ tới `daily_20170114_v1`, state PUBLISHED,
feature version 1, đủ 20 PIT columns và không có cột bắt buộc bị thiếu.

## 20. Tuần 5 — Xây scoring dataset và chạy CatBoost inference

Module `scoring.py` và entry point `score-fraud` đã được thêm để biến các input mà resolver đã khóa
thành prediction. Luồng xử lý gồm:

```text
Silver (15 raw columns)
        + active PIT partition (20 historical columns)
        → join một-một theo TransactionID
        → dùng preprocessor đã fit trên train
        → tạo 20 PIT missing indicators trước khi điền thiếu
        → sắp đúng 55 cột theo active model catalog
        → CatBoost predict_proba
        → threshold → predicted_label
        → predictions.parquet + scoring_manifest.json
```

Silver được dùng vì đây là bảng transaction chuẩn hóa còn giữ các thuộc tính hiện tại của giao dịch
như số tiền, product, card, address, email và device. PIT feature table chỉ chứa lịch sử trước thời
điểm giao dịch; nó không thay thế Silver và không lặp lại 15 raw features.

Preprocessing không được fit lại khi score. `TransactionAmt` dùng median đã học từ train; category
null được đổi thành `__MISSING__`, category chưa gặp đủ trong train đổi thành `__UNKNOWN__`. Với PIT,
20 cờ `__missing` được tạo từ trạng thái null ban đầu, sau đó count/sum được điền 0 và các feature
nullable khác dùng median lưu trong training dataset manifest. Nhờ vậy cùng model và cùng input luôn
cho cùng ma trận 55 cột.

Các quality checks đã triển khai:

- feature partition không được trùng `TransactionID`;
- số row sau join phải bằng số row PIT được yêu cầu;
- `prediction_time` của Silver phải bằng event time của PIT row;
- toàn bộ 55 model inputs không còn null;
- model phải trả đúng một score cho mỗi transaction;
- score phải hữu hạn và nằm trong `[0, 1]`;
- output không chứa `isFraud`, vì scoring thật không biết label tại thời điểm dự báo.

Prediction output gồm transaction/time, `fraud_score`, `predicted_label`, threshold, model version/run,
feature version/run, scoring run ID và thời điểm score. Manifest lưu catalog generations và SHA-256
của model, preprocessing, training manifest và prediction Parquet để có thể audit/tái lập.

Bốn test chính kiểm tra happy path 55 cột, time mismatch, sai PIT fill contract và probability ngoài
miền hợp lệ. Resolver còn có test tương thích UTF-8 BOM vì active catalog từng được PowerShell ghi có
BOM. Tổng nhóm model registry + resolver + scoring hiện có 14 test pass; Ruff pass.

Acceptance bằng CatBoost thật đã chạy thành công cho active partition `2017-01-13`:

```text
feature run          daily_20170114_v1
input/output rows    4,164 / 4,164
unique IDs           4,164
positive predictions 77
threshold            0.9069188733809237
model SHA-256        a2b4a2f34a2606abce53e961396e66f7cf30058f0206eb838c5e5ecc829cb1d5
```

Kết quả nằm trong `reports/generated/scoring_acceptance/score_20170113_acceptance/`. Bước kế tiếp là
đưa training preprocessing manifest vào immutable model release, tạo Cloud Run scoring job và chạy
acceptance cloud.

## 21. Tuần 5 — Serving release v2 và Cloud Run scoring foundation

Serving release mới `models_20261112T035049_3b581318_serving_v2` đã được publish lên GCS mà không
ghi đè training/model release cũ. Release mới giữ riêng hai danh tính:

- `run_id`: serving release bất biến đang được dùng;
- `training_run_id`: training run gốc đã tạo CatBoost model.

Artifact inventory được bổ sung `training/training_dataset_manifest.json`. Đây là nơi lưu 20 PIT fill
values đã fit trên training period. Active model catalog hiện có đủ ba đường dẫn cần cho inference:
model `.cbm`, `preprocessor.json` và training dataset manifest. Resolver kiểm tra cả ba object nằm
trong cùng PUBLISHED release và xuất đường dẫn tương đối cho GCS volume mount.

Quá trình publish thật phát hiện và sửa hai vấn đề tương thích: catalog cũ có UTF-8 BOM do PowerShell
tạo; thư viện GCS đang dùng không hỗ trợ `checksum="auto"`. Code hiện đọc JSON bằng cách bỏ BOM đầu
file và dùng MD5 cho transport integrity, trong khi SHA-256 riêng trong manifest vẫn là checksum audit.

Terraform đã khai báo job `pit-fraud-scoring` với 4 CPU, 16 GiB RAM, timeout 1 giờ, không retry và
runtime service account hiện có. Bucket được mount tại `/app/data`; command mặc định là
`score-fraud --help` để job không vô tình score sai ngày nếu được bấm chạy mà chưa override arguments.
Terraform validate pass và plan chỉ có:

```text
Plan: 1 to add, 0 to change, 0 to destroy
```

Job chưa apply vì image digest hiện tại chưa chứa code `score-fraud`. Theo quy tắc reproducibility,
phải commit code để có Git SHA mới, build image bằng đúng SHA đó, cập nhật `features_image`, review
plan lần cuối rồi mới apply và chạy cloud acceptance.

### 21.1. Cloud deployment và acceptance đã hoàn thành

Scoring code được commit tại `b28ff989e04b21c84433e57176858cb950a46e9a`. Cloud Build
`05c734d8-94bd-41cb-b4d4-7a27cdde50f0` build thành công image cùng tag và tạo immutable digest:

```text
sha256:628cf0d3e4285dba07873439fae00a0714d7642b51eeb967991c4b5bdef8d73c
```

Cloud Build đã chạy future-event invariance smoke và kiểm tra container chạy bằng non-root UID/GID.
Terraform plan sau khi pin digest có `1 add, 2 update in-place, 0 destroy`: tạo job scoring và cập nhật
hai feature jobs hiện có sang cùng backward-compatible image. Apply thành công, không thay/xóa dữ liệu.

Execution `pit-fraud-scoring-f5rq4` score active partition ngày 13/01/2017 trong 24,47 giây. Model
inference thực tế bên trong container mất khoảng 9,66 giây. Kết quả:

```text
input/output rows       4.164 / 4.164
unique TransactionID    4.164
predicted fraud         77
model serving release   models_20261112T035049_3b581318_serving_v2
feature run             daily_20170114_v1
prediction SHA-256      12b9f5e9af1fc03ace9d9976bcc82e1c5b3647a6fbc43e959e83d42245fd3497
```

Output cloud nằm tại:

```text
published/predictions/fraud_detection/v1/runs/score_20170113_cloud_b28ff98/
  predictions.parquet
  scoring_manifest.json
```

Đối chiếu prediction cloud với acceptance local theo `TransactionID` cho 4.164 rows cho kết quả
`0` label mismatch; score delta lớn nhất chỉ `5,551115123125783e-17`, là sai số floating-point không
có ý nghĩa nghiệp vụ. Điều này chứng minh local/cloud dùng cùng model, feature order và preprocessing.

## 22. Tuần 5 — BigQuery serving và operational evidence

Terraform đã tạo dataset `pit_feature_store_ops` tại `asia-southeast1`, cùng region với GCS bucket.
Thiết kế cùng location cho phép load Parquet từ GCS trực tiếp, tránh lỗi location mismatch và không
phải sao chép dữ liệu qua region khác.

Ba bảng native được tạo:

- `daily_scores`: một score cho mỗi transaction/scoring run, partition theo `observation_date`, cluster
  theo label, model version và scoring run;
- `scoring_runs`: một audit record cho mỗi execution, partition theo thời gian bắt đầu;
- `quality_summary`: reconciliation/score range theo observation date và run.

Schema `daily_scores` dùng nullable mode để tương thích metadata của Parquet, nhưng null/uniqueness
được kiểm soát trước khi publish bằng scoring quality checks và kiểm tra lại trong BigQuery. Cách này
tránh lỗi load do Parquet luôn khai báo field nullable trong khi vẫn giữ chất lượng logic.

Acceptance Parquet trên GCS được load vào native table. `scoring_runs` và `quality_summary` dùng
`MERGE`, vì vậy chạy lại cùng `scoring_run_id` không tạo bản ghi trùng. Kết quả query thật:

```text
observation_date        2017-01-13
daily_scores rows       4.164
unique TransactionID    4.164
predicted fraud         77
minimum score           0.0059711065
maximum score           0.9996833997
null score count        0
quality status          PASS
```

Dataset chỉ cấp `roles/bigquery.dataEditor` ở cấp dataset và `roles/bigquery.jobUser` ở project cho
runtime service account. Serving tables không chứa card, email, device hoặc address; chỉ có transaction
ID, thời gian, score, decision, model/feature/scoring lineage. Query demo nằm trong
`docs/sql/demo_daily_scores.sql`. Terraform plan cuối không còn thay đổi.

## 23. Tuần 5 — Cloud Monitoring và alerting

Dashboard `PIT Feature Store — Cloud Run Operations` đã được tạo với các biểu đồ: execution hoàn tất
theo success/failure, execution đang chạy, P99 memory utilization, billable container time, task
attempt/retry và missing active partition. Rows/freshness được lưu trong BigQuery `quality_summary`;
dashboard có chỉ dẫn tới query demo thay vì sao chép cùng metric sang hai hệ thống.

Ba log-based counter metrics được tạo từ Cloud Run Job logs:

- `pit_pipeline_failures`: mọi ERROR của các job tên `pit-*`;
- `pit_missing_partitions`: resolver báo thiếu partition cần score;
- `pit_oom_failures`: platform hoặc application báo memory exhaustion.

Bốn alert policies đang enabled: pipeline error, missing partition, OOM và P99 memory trên 90% liên
tục năm phút. Tất cả gửi tới email notification channel của project owner. Read-back từ GCP xác nhận
ba metric, bốn policy và dashboard đều tồn tại/enabled. Alert delivery không được thử bằng cách cố ý
làm hỏng job; acceptance ở đây là Terraform/API contract và resource read-back.

Cloud Logging `_Default` bucket đang giữ log 30 ngày. Chưa tạo exclusion vì project dev có số job và
log volume nhỏ; exclusion lúc này có thể làm mất bằng chứng acceptance nhiều hơn số tiền tiết kiệm.
Khi volume tăng, sẽ loại debug logs nhưng vẫn giữ ERROR, run summary và audit evidence.

Monitoring API tự bổ sung `name`, `etag` và `targetAxis` vào dashboard JSON. Terraform lifecycle bỏ qua
canonical fields này sau khi dashboard đã được review/apply để tránh perpetual diff không có thay đổi
nghiệp vụ.
## 5.4. End-to-end scoring workflow và final evidence — 02/12/2026

Daily/backfill Workflow được mở rộng từ feature-only thành chuỗi tuần tự: incremental PIT features →
CatBoost scoring → immutable prediction trên GCS → BigQuery serving/quality summary. Workflow chỉ gọi
scoring sau khi feature job hoàn tất thành công. Workflow service account được cấp `run.developer` đúng
trên scoring job; runtime service account đã có BigQuery Job User và dataset Data Editor.

Scoring CLI nhận cùng time contract với feature pipeline: daily dùng `processing_date` và ba ngày
`[D-3,D)`; backfill dùng `[start_date,end_date)`. Run ID cố định theo processing date giúp retry nhận ra
output đã publish. BigQuery publisher kiểm tra `scoring_run_id`, chỉ load Parquet khi chưa tồn tại và dùng
`MERGE` cho run/quality metadata, nên retry không nhân bản dữ liệu.

Bằng chứng correctness được tổng hợp tại `CLOUD_CORRECTNESS_REPORT.md`: raw SHA-256 khớp, Silver
row/grain khớp, PIT feature ngày 13/01/2017 khớp ở tolerance `1e-9`, model SHA/metrics giữ nguyên và
local-cloud prediction có 0 label mismatch. Edge-case evidence gồm future invariance, late-event
backfill và failed-run invisibility.

Chi phí được chốt trong `CLOUD_COST_REPORT.md`. Với một daily feature job và một scoring job, upper
bound trước free tier xấp xỉ 1 USD/tháng ở quy mô hiện tại; phần lớn compute/orchestration nằm trong
free allowances. GCS versioning và backfill dài là hai rủi ro tăng chi phí chính.

Cloud Build `d9342223-cdc2-4af9-88e4-7437c223f80d` PASS và publish image Git SHA `c3c227e` tại digest
`sha256:e9b9049d...abd75894`. Terraform apply chỉ thêm một IAM binding và update in-place ba jobs cùng
Workflow; không destroy resource. Daily acceptance workflow `70d1eeba-...` SUCCEEDED, tạo 12.666
scores/253 positive predictions cho 12–14/01/2017 và ba BigQuery quality rows `PASS`. Retry workflow
`1e6e330e-...` cũng SUCCEEDED; row count BigQuery không tăng, chứng minh end-to-end idempotence.

## 5.5. Active scoring partitions

Immutable `daily_scores` cố ý giữ cả daily và backfill history. Để consumer không phải tự chọn
`scoring_run_id`, serving layer bổ sung `active_score_partitions`, một pointer duy nhất cho mỗi
`observation_date`, và view `active_daily_scores` chỉ join các rows thuộc pointer đang active.

Pointer chỉ được cập nhật sau khi scoring output đã được load, run metadata đã được ghi, và số quality
rows `PASS` bằng đúng số observation dates trong manifest. Nếu thiếu một ngày hoặc có quality `FAIL`,
publisher dừng trước activation; lịch sử cũ vẫn còn và consumer tiếp tục nhìn active run trước đó.

Tính năng được triển khai bằng image theo Git commit `05501b6d6d6ced009be201f7a33305f1064be85d`,
Cloud Build `5680bf69-1691-4253-a76c-ab40859f4691`, digest
`sha256:a67fb4e2508a688b1082f55651dfb0bb8e4179921454313bddbac7a133650164`.
Terraform tạo bảng pointer và view, cập nhật ba Cloud Run Jobs tại chỗ, không destroy tài nguyên; Scheduler
được chuẩn hóa về múi giờ UTC. Plan kiểm tra sau acceptance trả về `No changes`.

Backfill acceptance workflow `fe682f12-6656-4bcf-aa40-5328f42ca39f` chạy thành công. Bốn ngày đang
được phục vụ có mapping như sau:

| Observation date | Active scoring run |
|---|---|
| 2017-01-12 | `score_daily_20170115_v1` |
| 2017-01-13 | `score_backfill_20170113_20170115_demo_v2` |
| 2017-01-14 | `score_backfill_20170113_20170115_demo_v2` |
| 2017-01-15 | `score_daily_20170116_v1` |

View `active_daily_scores` có 17.112 rows, 17.112 `TransactionID` duy nhất và không có duplicate.
`daily_scores` vẫn giữ toàn bộ daily/backfill history để audit; consumer bình thường chỉ đọc view active.
