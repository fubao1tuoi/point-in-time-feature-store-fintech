# Runbook 3.6 — Full-data Cloud Run feasibility

## 1. Mục tiêu

Chạy bốn file IEEE-CIS thật qua chuỗi:

```text
Local raw CSV
  → private GCS raw/
  → checksum audit
  → Bronze Parquet
  → Silver Parquet
  → PIT offline features
  → runtime/resource/cost review
```

Đây là feasibility spike, chưa phải daily production pipeline. Mỗi stage chạy một task, không retry
tự động, và chỉ sang stage sau khi stage trước pass.

## 2. Quyết định mount path

Runtime image có:

```text
/app/configs  : versioned pipeline configuration trong image
/app/data     : raw và generated data
```

Vì pipeline local đã dùng `data/...` tương đối từ `/app`, các full-data jobs mount private GCS
bucket tại `/app/data`. Nhờ vậy code/config đã kiểm chứng không cần viết lại:

```text
/app/data/raw          → gs://.../raw
/app/data/bronze       → gs://.../bronze
/app/data/silver       → gs://.../silver
/app/data/offline_store→ gs://.../offline_store
/app/data/reports      → gs://.../reports
```

Smoke job cũ mount `/mnt/pit-data`; đó chỉ là I/O test. Full-data jobs dùng `/app/data` có chủ đích.

## 3. Giá trị cố định

Chạy từ project root:

```powershell
Set-Location "D:\AITC VinUni\Fintech project"
& "D:\AITC VinUni\.venv\Scripts\Activate.ps1"

$projectId = "pit-feature-store-dev"
$region = "asia-southeast1"
$bucketName = "pit-feature-store-dev-pit-data-dev"
$bucketUri = "gs://$bucketName"
$runnerSa = "pit-runner-dev@$projectId.iam.gserviceaccount.com"
$imageDigest = "sha256:ae353cc1bf34c82849aac3e2ec0955eceecf6b8e9bd7f35dc070c68cda1592f2"
$imageByDigest = "${region}-docker.pkg.dev/${projectId}/pit-feature-store/pipeline@${imageDigest}"
```

Xác nhận:

```powershell
gcloud auth list --filter=status:ACTIVE
gcloud config set project $projectId
gcloud storage buckets describe $bucketUri --format="value(name)"
gcloud artifacts docker images describe $imageByDigest --project=$projectId
```

## 4. Checkpoint A — local raw và upload GCS

Chỉ upload bốn source files, không upload `sample_submission.csv`:

```powershell
$rawFiles = @(
  "data/raw/train_transaction.csv",
  "data/raw/train_identity.csv",
  "data/raw/test_transaction.csv",
  "data/raw/test_identity.csv"
)

$rawFiles | ForEach-Object {
  Get-Item $_ | Select-Object Name, Length
  Get-FileHash -Algorithm SHA256 $_ | Select-Object Path, Hash
}
```

Expected local total size:

```text
1,348,872,842 bytes
```

Expected SHA-256:

| File | SHA-256 |
|---|---|
| `train_transaction.csv` | `3a5c83ab6b3cc13dcabe5ffa9f522307fd5f7f7b6e6f6a60c32284ca6283d642` |
| `train_identity.csv` | `b63c725d8377be90a995268d97f347c17d456b95db45807adcf9f59cd603c37c` |
| `test_transaction.csv` | `2a8e51f1d335a86025d2b7f45beb9b78d0ab1edd726ef531d8b71a8a0065c011` |
| `test_identity.csv` | `3e5978cb13ca5e72f52babc4349ae0125e14b87ca8bfabe952ab67bb4ff1e10b` |

Upload từng file để PowerShell không truyền cả array thành một native-command argument. Lệnh có thể
chạy lại; GCS ghi object version mới vì bucket bật versioning:

```powershell
$rawFiles | ForEach-Object {
  Write-Host "[upload] $_" -ForegroundColor Cyan
  gcloud storage cp $_ "$bucketUri/raw/"
  if ($LASTEXITCODE -ne 0) {
    throw "Upload failed: $_"
  }
}
```

Kiểm tra object names/sizes:

```powershell
gcloud storage ls -l "$bucketUri/raw/*.csv"
```

Không sang checkpoint B nếu thiếu file hoặc size khác local.

## 5. Checkpoint B — tính SHA-256 trực tiếp trên cloud mount

Tạo checksum job một lần:

```powershell
$job = "pit-raw-audit"

gcloud run jobs create $job `
  --project=$projectId `
  --region=$region `
  --image=$imageByDigest `
  --service-account=$runnerSa `
  --tasks=1 `
  --max-retries=0 `
  --task-timeout=45m `
  --cpu=2 `
  --memory=4Gi `
  --set-env-vars="GCP_PROJECT_ID=$projectId,GCP_REGION=$region,GCP_DATA_BUCKET=$bucketName,PIT_DATA_ROOT=/app/data" `
  --command="profile-ieee-cis" `
  --args="--project-root,/app,--checksum-only,--checksum-output,/app/data/reports/generated/raw_checksums_cloud.json" `
  --add-volume="mount-path=/app/data,type=cloud-storage,bucket=$bucketName,readonly=false,mount-options=uid=10001;gid=10001" `
  --labels="application=pit-feature-store,environment=dev,purpose=full-data-audit"
```

Nếu job đã tồn tại, dùng `gcloud run jobs update` với cùng flags thay cho `create`.

Chạy và đọc log:

```powershell
gcloud run jobs execute $job --project=$projectId --region=$region --wait
gcloud run jobs logs read $job --project=$projectId --region=$region --limit=100
gcloud storage cat "$bucketUri/reports/generated/raw_checksums_cloud.json"
```

Chỉ pass khi bốn SHA-256 cloud bằng bảng ở checkpoint A.

## 6. Checkpoint C — Bronze full-data

```powershell
$job = "pit-ingest"

gcloud run jobs create $job `
  --project=$projectId `
  --region=$region `
  --image=$imageByDigest `
  --service-account=$runnerSa `
  --tasks=1 `
  --max-retries=0 `
  --task-timeout=2h `
  --cpu=4 `
  --memory=8Gi `
  --set-env-vars="GCP_PROJECT_ID=$projectId,GCP_REGION=$region,GCP_DATA_BUCKET=$bucketName,PIT_DATA_ROOT=/app/data" `
  --command="ingest-bronze" `
  --args="--project-root,/app,--manifest,/app/data/reports/generated/bronze_ingestion_manifest.json,--progress-every-rows,100000" `
  --add-volume="mount-path=/app/data,type=cloud-storage,bucket=$bucketName,readonly=false,mount-options=uid=10001;gid=10001" `
  --labels="application=pit-feature-store,environment=dev,stage=bronze"
```

Chạy:

```powershell
gcloud run jobs execute $job --project=$projectId --region=$region --wait
gcloud run jobs logs read $job --project=$projectId --region=$region --limit=200
gcloud storage cat "$bucketUri/reports/generated/bronze_ingestion_manifest.json"
gcloud storage ls -l "$bucketUri/bronze/**"
```

Acceptance criteria:

- execution `1/1 complete`;
- log có `[bronze] success`;
- manifest có `status=success` và đủ bốn sources;
- source SHA-256 trong manifest bằng checkpoint B.

## 7. Checkpoint D — Silver full-data

```powershell
$job = "pit-silver-full"

gcloud run jobs create $job `
  --project=$projectId `
  --region=$region `
  --image=$imageByDigest `
  --service-account=$runnerSa `
  --tasks=1 `
  --max-retries=0 `
  --task-timeout=3h `
  --cpu=4 `
  --memory=16Gi `
  --set-env-vars="GCP_PROJECT_ID=$projectId,GCP_REGION=$region,GCP_DATA_BUCKET=$bucketName,PIT_DATA_ROOT=/app/data" `
  --command="build-silver" `
  --args="--project-root,/app,--manifest,/app/data/reports/generated/silver_build_manifest.json,--bronze-manifest,/app/data/reports/generated/bronze_ingestion_manifest.json,--memory-limit,12GB,--threads,4,--publish-strategy,copy-validate" `
  --add-volume="mount-path=/app/data,type=cloud-storage,bucket=$bucketName,readonly=false,mount-options=uid=10001;gid=10001" `
  --labels="application=pit-feature-store,environment=dev,stage=silver"
```

Chạy:

```powershell
gcloud run jobs execute $job --project=$projectId --region=$region --wait
gcloud run jobs logs read $job --project=$projectId --region=$region --limit=200
gcloud storage cat "$bucketUri/reports/generated/silver_build_manifest.json"
gcloud storage ls -l "$bucketUri/silver/transactions/**"
```

Acceptance criteria:

- execution `1/1 complete`;
- log có `[6/6] success`;
- row count, unique IDs, join checks và event-time checks pass;
- manifest có semantic fingerprint và output partitions.

`copy-validate` là strategy riêng cho object-storage mount: copy từng file, đối chiếu relative path
và size, rồi mới dọn staging. Nó từ chối ghi đè canonical directory đã tồn tại. Local pipeline vẫn
dùng `atomic-rename` mặc định.

Kết quả thực tế ngày 2026-11-26: attempt đầu fail ở directory rename sau khi quality checks pass;
retry `pit-silver-full-g75xw` với `copy-validate` hoàn thành 1,097,231 rows, 13 Parquet files và
109,706,193 output bytes trong 91.125 giây pipeline time.

## 8. Checkpoint E — PIT full-data

Cloud Run Jobs hiện hỗ trợ tối đa 8 vCPU và 32 GiB; spike bắt đầu ở mức cao nhất để đánh giá khả
năng chạy, sau đó mới right-size. Feature version 1 là immutable: chỉ chạy khi cloud prefix `v1`
chưa có. Nếu đã có output dở từ một run thất bại, dừng để kiểm tra trước khi xóa hoặc đổi version.

```powershell
gcloud storage ls "$bucketUri/offline_store/transaction_features/v1/**"
```

Tạo job:

```powershell
$job = "pit-features-full"

gcloud run jobs create $job `
  --project=$projectId `
  --region=$region `
  --image=$imageByDigest `
  --service-account=$runnerSa `
  --tasks=1 `
  --max-retries=0 `
  --task-timeout=6h `
  --cpu=8 `
  --memory=32Gi `
  --set-env-vars="GCP_PROJECT_ID=$projectId,GCP_REGION=$region,GCP_DATA_BUCKET=$bucketName,PIT_DATA_ROOT=/app/data" `
  --command="materialize-offline-features" `
  --args="--source-glob,/app/data/silver/transactions/**/*.parquet,--output-root,/app/data/offline_store/transaction_features,--primary,/app/configs/features/transaction_velocity_v1.yaml,--secondary,/app/configs/features/transaction_velocity_card_v1.yaml,--feature-table-version,1,--publish-strategy,copy-validate" `
  --add-volume="mount-path=/app/data,type=cloud-storage,bucket=$bucketName,readonly=false,mount-options=uid=10001;gid=10001" `
  --labels="application=pit-feature-store,environment=dev,stage=pit-features"
```

Chạy:

```powershell
gcloud run jobs execute $job --project=$projectId --region=$region --wait
gcloud run jobs logs read $job --project=$projectId --region=$region --limit=200
gcloud storage ls -l "$bucketUri/offline_store/transaction_features/v1/**"
```

Acceptance criteria:

- execution `1/1 complete`;
- log có `[offline-store] success`;
- row count bằng Silver observations;
- `TransactionID` unique;
- 20 PIT output columns;
- partition/date range và semantic fingerprint có trong manifest.

Initial cloud materialization dùng `copy-validate` để tránh directory rename trên GCS FUSE. Cloud
backfill publish chưa dùng strategy này; nó thuộc cloud-safe backfill contract của Tuần 4.

## 9. Checkpoint F — metrics và go/no-go

Với mỗi job, ghi lại execution ID và xem metadata:

```powershell
gcloud run jobs executions list `
  --project=$projectId `
  --region=$region `
  --format="table(job,execution,completionStatus,creationTime,completionTime)"

gcloud run jobs executions describe EXECUTION_ID `
  --project=$projectId `
  --region=$region `
  --format="yaml(metadata.name,status.startTime,status.completionTime,status.conditions)"
```

Trong Google Cloud Console:

1. Cloud Run → Jobs → chọn job → Metrics.
2. Ghi peak container memory utilization và CPU utilization.
3. Ghi billable container instance time, received bytes và sent bytes.
4. Billing → Reports, filter project `pit-feature-store-dev` và service Cloud Run/Cloud Storage.
5. Chờ billing data cập nhật rồi ghi chi phí ước tính của ngày chạy.

Ghi output sizes:

```powershell
gcloud storage du --summarize "$bucketUri/raw"
gcloud storage du --summarize "$bucketUri/bronze"
gcloud storage du --summarize "$bucketUri/silver"
gcloud storage du --summarize "$bucketUri/offline_store"
```

Go nếu:

- cả ba stages hoàn thành không OOM/timeout;
- output reconciliation và PIT checks pass;
- peak memory có headroom hợp lý;
- runtime/chi phí phù hợp demo năm tuần;
- rerun/cleanup có thể kiểm soát.

No-go hoặc cần đổi compute nếu:

- 8 vCPU/32 GiB vẫn OOM;
- GCS FUSE rename/write semantics làm publish lỗi;
- runtime hoặc chi phí không phù hợp;
- output không deterministic hoặc không reconcile được.

No-go không có nghĩa project thất bại; đó là kết quả feasibility để chuyển compute sang BigQuery
SQL, Dataflow/Dataproc hoặc thay storage adapter.

## 9.1. Kết quả thực tế ngày 2026-11-26

Full-data PIT job `pit-features-full-4x77d` được cấp `8 vCPU / 32 GiB`. Registry validation hoàn
thành, nhưng container chạm giới hạn RAM khi tính đồng thời primary và secondary PIT feature views.
Execution chạy khoảng `511.747` giây rồi dừng; input Silver là `109,706,193` bytes với `1,097,231`
rows và không tạo offline output.

Vì đây đã là cấu hình Cloud Run được chọn ở mức tối đa cho spike, kết luận là **NO-GO cho
implementation PIT in-memory hiện tại trên Cloud Run Jobs**. Không retry nguyên trạng. Bronze và
Silver vẫn là GO trên Cloud Run; chỉ phần PIT compute nặng cần tối ưu theo partition/entity/window
hoặc chuyển sang BigQuery SQL, Dataflow hay Dataproc.

Gross compute estimate cho lần thử là khoảng `$0.1392` trước free tier/credit, dựa trên khoảng
`4,093.976 vCPU-seconds` và `16,375.904 GiB-seconds` tại đơn giá Tier 2 Singapore được kiểm tra ngày
2026-11-26. Chi phí cuối cùng phải đối chiếu Billing Report vì free tier và credit có thể làm số tiền
thực trả thấp hơn.

## 9.2. Retry sau tối ưu memory

Code mới xử lý từng ngày và chạy hai entity views tuần tự. Temporary Parquet chỉ chứa một ngày, được
xóa ngay sau khi join; output partition cuối đi qua GCS mount. Khi tạo/update job, thêm:

```text
--memory-limit 20GB
```

Cloud Run dùng writable filesystem trong RAM, nên `/tmp` vẫn tiêu thụ giới hạn memory của container.
Mức DuckDB `20GB` chừa headroom cho temporary files và các process khác; partition theo ngày mới là
cơ chế giảm memory chính. Không đặt work root dưới `/app/data` trừ khi chủ động chấp nhận I/O qua GCS
FUSE. Retry chỉ được tính là PASS khi job tạo đủ partition, row count/fingerprint reconcile và không
còn staging/intermediate files.

Kết quả retry ngày 2026-11-27 (giờ địa phương Asia/Bangkok):

```text
Execution     : pit-features-full-v5mzx
Status        : 1/1 complete
Duration      : 9,615.242 giây
Rows/unique   : 1,097,231 / 1,097,231
Partitions    : 365
PIT features  : 20
Output bytes  : 52,542,943
Manifest      : status=success
Result        : PASS
```

Cloud Run được chốt GO có điều kiện cho daily materialization và backfill quy mô hiện tại. Full
backfill chỉ nên chạy khi cần vì mất khoảng 2 giờ 40 phút; daily pipeline phải giới hạn observation
range về đúng ngày xử lý.

## 10. Quy tắc an toàn

- Không xóa prefix cloud nếu chưa xác nhận đường dẫn tuyệt đối.
- Không chạy stage sau khi stage trước fail.
- Không dùng `latest`; luôn pin image digest.
- Không tăng retry khi chưa biết job có idempotent hay không.
- Không tick checklist chỉ vì job đã start; phải có manifest và quality checks pass.
- Không commit raw data, credentials, Terraform state hoặc generated cloud outputs.
