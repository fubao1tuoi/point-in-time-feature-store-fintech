# Point-in-Time Correct Feature Store

Nền tảng dữ liệu batch tạo historical features đúng theo thời điểm dự đoán, huấn luyện mô hình phát hiện
gian lận và vận hành daily/backfill trên Google Cloud.

IEEE-CIS Fraud Detection được dùng để kiểm chứng. Trọng tâm của project là tính đúng theo thời gian,
versioning, khả năng tái tạo, chạy lại an toàn và quản lý dữ liệu từ đầu đến cuối; đây không phải hệ thống
chống gian lận thời gian thực ở quy mô production.

## 1. Kết quả đã hoàn thành

- Kiểm kê và mô tả bốn file IEEE-CIS; kiểm soát raw inputs bằng SHA-256.
- Xây Bronze và Silver data foundation có metadata, data contract và quality checks.
- Chọn hai surrogate entity views: `card1 + addr1` và `card1`.
- Tạo 20 Point-in-Time features: 10 loại feature cho mỗi entity view.
- Materialize full offline feature store gồm 1.097.231 giao dịch và 365 daily partitions.
- Xây training dataset 590.540 dòng theo temporal split 70%–15%–15%.
- So sánh CatBoost raw baseline với raw + PIT bằng cùng cấu hình.
- Đóng gói model, preprocessing và feature contract thành immutable model release.
- Chạy daily rolling three-day window, retry và backfill bằng Google Workflows + Cloud Run Jobs.
- Lưu immutable feature/prediction runs trên Cloud Storage.
- Lưu score history, quality results và active result view trên BigQuery.
- Tạo dashboard và alerts cho failure, missing partition, OOM và high memory.
- Quản lý hạ tầng bằng Terraform; post-acceptance plan trả về `No changes`.
- Bộ kiểm thử hiện tại: **139 tests passed**; Ruff: **All checks passed**.

## 2. Kết quả mô hình

Model-ready dataset có 55 đầu vào:

```text
15 raw features
+ 20 PIT features (10 cho card1 + addr1, 10 cho card1)
+ 20 cờ cho biết PIT feature ban đầu có bị thiếu
= 55 model features
```

| Split | Model | ROC-AUC | PR-AUC |
|---|---|---:|---:|
| Validation | Raw baseline | 0,849364 | 0,304732 |
| Validation | Raw + PIT | **0,860614** | **0,329254** |
| Internal test | Raw baseline | 0,815880 | 0,236695 |
| Internal test | Raw + PIT | **0,829082** | **0,254277** |

Trên internal test, trong 100 giao dịch có score cao nhất, raw + PIT tìm đúng 83 giao dịch gian lận;
baseline tìm đúng 74. Ngưỡng cảnh báo đang dùng là `0.9069188733809237`, được chọn trên validation với
mục tiêu giữ tỷ lệ giao dịch bình thường bị cảnh báo nhầm không vượt 1%.

Xem giải thích đầy đủ tại [model_evaluation.md](docs/model_evaluation.md) và
[báo cáo tổng kết 5 tuần](docs/BAO_CAO_TONG_KET_5_TUAN_POINT_IN_TIME_FEATURE_STORE.md).

## 3. Kiến trúc

```text
IEEE-CIS raw CSV
        |
        v
Bronze: dữ liệu nguồn + ingest metadata
        |
        v
Silver: cast + deduplicate + event_time + identity join + entity IDs
        |
        +-----------------------------------+
        |                                   |
        v                                   v
Full offline PIT store              Daily / backfill PIT runs
20 historical features             immutable run + manifest + catalog
        |                                   |
        v                                   v
Training dataset                    Scoring dataset theo ngày
55 model inputs                     Silver raw + PIT features
        |                                   |
        v                                   v
CatBoost training                   CatBoost fraud scoring
        |                                   |
        v                                   v
Model bundle + active catalog       Prediction Parquet trên GCS
                                            |
                                            v
                                     BigQuery history tables
                                            |
                                     quality gate + active pointer
                                            |
                                            v
                                      active_daily_scores
```

Điều phối trên Google Cloud:

```text
Cloud Scheduler hoặc người vận hành
                 |
                 v
          Google Workflows
          - validate mode/date
          - chạy feature job và chờ
          - chạy scoring job và chờ
          - trả success hoặc failure
                 |
          +------+------+
          |             |
          v             v
Cloud Run feature job  Cloud Run scoring job
          |             |
          +------ GCS --+
                 |
                 v
             BigQuery

Terraform quản lý hạ tầng; Cloud Logging và Monitoring theo dõi execution.
```

Đây là batch architecture: CPU/RAM chỉ được cấp khi job chạy và tự dừng sau khi hoàn thành. Scheduler đã
được kiểm thử thành công nhưng chưa active tự động vì dataset Kaggle không phải daily production source.

## 4. Vai trò của các công cụ chính

| Công cụ | Vai trò |
|---|---|
| Python | Logic pipeline, validation, model training và scoring |
| DuckDB | Đọc CSV/Parquet, chạy SQL, join, tính PIT features và kiểm tra dữ liệu |
| Parquet | Định dạng lưu dữ liệu theo cột cho Bronze, Silver, features và predictions |
| CatBoost | Huấn luyện và tính xác suất gian lận |
| Docker | Đóng gói code, dependency và system libraries thành cùng một runtime |
| Cloud Storage | Lưu raw, Bronze, Silver, offline store, immutable runs, model và predictions |
| Cloud Run Jobs | Chạy batch feature/scoring compute và tự dừng |
| Workflows | Điều phối thứ tự feature → scoring và truyền failure |
| BigQuery | Lưu score history, run metadata, quality results và active serving view |
| Terraform | Quản lý resource, IAM và cấu hình cloud bằng code |
| Logging/Monitoring | Log, dashboard và cảnh báo vận hành |

DuckDB không phải database server chạy liên tục. Nó là engine SQL chạy bên trong local process hoặc Cloud
Run container. Cloud Storage giữ file lâu dài; BigQuery phục vụ truy vấn kết quả cuối.

## 5. Quy tắc PIT correctness

- Mỗi giao dịch là một observation tại `prediction_time = event_time`.
- Một history row chỉ hợp lệ khi `(event_time, TransactionID)` nhỏ hơn observation tuple.
- Current event và future events không được đi vào historical features.
- Window start là inclusive; cutoff phía observation là strict.
- Dữ liệu tương lai được thêm vào không được làm thay đổi feature đã tạo cho quá khứ.
- Preprocessing chỉ fit trên training period.
- Train/validation/internal test được chia theo thời gian, không shuffle ngẫu nhiên.
- Internal test không tham gia train, chọn iteration hoặc chọn threshold.

Chạy demo độc lập:

```powershell
python pipelines/demo_future_event_invariance.py
```

## 6. Daily, retry và backfill

### Daily

Với processing date `D`, pipeline xử lý `[D-3, D)`. Ví dụ ngày 16/01 xử lý ngày 13, 14 và 15/01.
Các ngày chồng lặp chỉ chuyển sang run mới sau khi feature validation, scoring validation và BigQuery
quality gate đều PASS.

### Retry

Cùng yêu cầu tạo cùng deterministic run IDs. Nếu run đã publish thành công, pipeline trả
`ALREADY_PUBLISHED`; không tính lại, không load lại và không làm BigQuery tăng gấp đôi số dòng.

### Backfill

Backfill nhận `[start_date, end_date)` và chỉ thay các ngày trong phạm vi đó. Pipeline không xóa dữ liệu
active trước. Nó tạo replacement run riêng, validate, score lại, chạy quality gate rồi mới chuyển pointers.

## 7. Các lớp validation

Pipeline kiểm tra tại nhiều điểm:

1. Mode và ngày chạy hợp lệ.
2. Feature YAML, version và Silver source hợp lệ.
3. PIT output đúng partition, schema, row count và unique `TransactionID`.
4. Chỉ run có validation evidence mới được PUBLISHED và cập nhật feature catalog.
5. Active model, preprocessing và PIT feature version phải tương thích.
6. Silver–PIT join phải one-to-one và đủ 55 model inputs, không còn null.
7. CatBoost phải trả đủ score, hữu hạn và trong khoảng `[0,1]`.
8. BigQuery quality phải PASS cho mọi observation date.
9. Chỉ sau đó active score pointers mới được chuyển.

Run fail không thay đổi catalog/pointer; consumer tiếp tục dùng phiên bản hợp lệ trước đó.

## 8. Yêu cầu local

- Windows PowerShell.
- Python 3.11.
- Khuyến nghị tối thiểu 8 GB RAM cho pipeline local; full cloud feature build đã dùng cấu hình lớn hơn.
- Khoảng trống đĩa đủ cho 1,26 GiB raw CSV và các output Parquet.
- Bốn file IEEE-CIS tải từ [Kaggle](https://www.kaggle.com/competitions/ieee-fraud-detection/data).

Raw data, credential, local environment, trained binaries và phần lớn generated artifacts được Git ignore.

## 9. Clone và cài đặt local

```powershell
git clone https://github.com/fubao1tuoi/point-in-time-feature-store-fintech.git
cd "point-in-time-feature-store-fintech"

python -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
& ".\.venv\Scripts\Activate.ps1"

python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
python -c "import sys; print(sys.executable)"
```

Python executable phải nằm trong `<repository>\.venv\Scripts\python.exe`.

## 10. Chuẩn bị dữ liệu

Đặt bốn file vào đúng vị trí:

```text
data/raw/train_transaction.csv
data/raw/train_identity.csv
data/raw/test_transaction.csv
data/raw/test_identity.csv
```

Kiểm tra:

```powershell
Get-ChildItem data/raw/*.csv | Select-Object Name,Length
```

Không đặt `kaggle.json` trong repository và không commit raw data.

## 11. Chạy toàn bộ pipeline local

Runner chỉ dùng cho workspace sạch, chưa có các immutable output version `v1`:

```powershell
cd "<duong-dan-repository>"
& ".\.venv\Scripts\Activate.ps1"
& ".\scripts\run_end_to_end.ps1" -MemoryLimit 4GB -Threads 4
```

Bỏ profiling nếu raw profile đã có:

```powershell
& ".\scripts\run_end_to_end.ps1" -MemoryLimit 4GB -Threads 4 -SkipProfiling
```

Runner thực hiện 16 stage từ profiling đến tests và Ruff. Chỉ coi thành công khi có:

```text
[end-to-end] success
```

Runner không xóa hoặc ghi đè artifact cũ. Nếu output `v1` đã tồn tại, script chủ động dừng.

## 12. Chạy từng bước local

Chạy trong project root sau khi kích hoạt `.venv`:

```powershell
# 1. Profiling và raw checksum
python pipelines/profile_dataset.py

# 2. Phân tích entity keys
python pipelines/analyze_entity_keys.py

# 3. Raw CSV -> Bronze
python pipelines/ingest_bronze.py --progress-every-rows 100000

# 4. Bronze -> Silver
python pipelines/build_silver.py --memory-limit 4GB --threads 4

# 5. Validate feature registry
python pipelines/validate_feature_registry.py

# 6. Full offline feature table
python pipelines/materialize_offline_features.py --feature-table-version 1

# 7. Temporal split và train-only preprocessing
python pipelines/analyze_temporal_split.py
python pipelines/fit_preprocessor.py

# 8. Model-ready dataset
python pipelines/build_training_dataset.py

# 9. Train và evaluate baseline/PIT models
python pipelines/train_baseline_models.py
python pipelines/evaluate_baseline_models.py

# 10. Reproducibility và hardening
python pipelines/complete_milestone_seven.py
python pipelines/run_hardening_audit.py

# 11. Tests và lint
python -m pytest
python -m ruff check .
```

Không bỏ qua thứ tự vì mỗi bước sử dụng artifact/version của bước trước.

## 13. Docker

Build runtime image:

```powershell
docker build --target runtime -t pit-feature-store:dev .
```

Chạy future-event invariance demo mặc định:

```powershell
docker run --rm pit-feature-store:dev
```

Validate cloud configuration trong Linux container:

```powershell
docker run --rm `
  -e GCP_PROJECT_ID="pit-feature-store-dev" `
  -e GCP_REGION="asia-southeast1" `
  -e GCP_DATA_BUCKET="pit-feature-store-dev-pit-data-dev" `
  -e PIT_DATA_ROOT="/mnt/pit-data" `
  pit-feature-store:dev `
  validate-cloud-config --show-effective
```

## 14. Google Cloud deployment

Môi trường dev hiện dùng:

```text
Project       pit-feature-store-dev
Region        asia-southeast1
Data bucket   gs://pit-feature-store-dev-pit-data-dev
BigQuery      pit_feature_store_ops
Workflow      pit-daily-pipeline
Feature job   pit-features-incremental
Scoring job   pit-fraud-scoring
Scheduler     pit-daily-trigger (đã kiểm thử, hiện chưa active tự động)
```

Các resource chính được quản lý trong `infra/terraform/`. Không chạy `terraform apply` trước khi review
plan và xác nhận không có destroy/replace ngoài ý muốn.

```powershell
cd infra/terraform
terraform fmt -check -recursive
terraform validate
terraform plan -var-file="dev.auto.tfvars"
```

Hướng dẫn triển khai và vận hành:

- [GCP deployment plan](docs/GCP_DEPLOYMENT_PLAN.md)
- [Cloud implementation log](docs/GCP_IMPLEMENTATION_LOG.md)
- [Final cloud runbook](docs/FINAL_CLOUD_RUNBOOK.md)
- [Demo trên Terminal và GCP Console](docs/HUONG_DAN_DEMO_GCP_PIT_FEATURE_STORE.md)

## 15. BigQuery serving

Dataset `pit_feature_store_ops` có các lớp chính:

| Object | Mục đích |
|---|---|
| `daily_scores` | Giữ toàn bộ score history của daily và backfill runs |
| `scoring_runs` | Metadata và lineage của mỗi scoring run |
| `quality_summary` | Quality result theo observation date/run |
| `active_score_partitions` | Mỗi ngày trỏ tới đúng một scoring run hiện hành |
| `active_daily_scores` | View dành cho consumer, không trả daily/backfill duplicates |

Query demo:

```powershell
bq --project_id=pit-feature-store-dev query `
  --use_legacy_sql=false `
  "$(Get-Content -Raw docs/sql/demo_daily_scores.sql)"
```

## 16. Output local chính

| Output | Vị trí |
|---|---|
| Bronze snapshots | `data/bronze/<source>/data.parquet` |
| Silver transactions | `data/silver/transactions/` |
| Offline PIT table | `data/offline_store/transaction_features/v1/` |
| Preprocessing artifact | `artifacts/preprocessing/v1/preprocessor.json` |
| Model-ready dataset | `data/training/model_dataset/v1/` |
| CatBoost models | `models/fraud_detection/v1/` |
| Evaluation | `reports/generated/model_evaluation/v1/` |
| Reproducibility evidence | `reports/generated/milestone_seven/v1/` |
| Hardening evidence | `reports/generated/hardening/v1/` |

Versioned outputs là immutable. Muốn tạo experiment mới phải tăng version; không ghi đè `v1` đã dùng
trong báo cáo.

## 17. Cấu trúc repository

```text
configs/          Data, entity, feature, model và cloud contracts
data/             Raw/processed local data; phần lớn bị Git ignore
docker/           Container entrypoint
docs/             Thiết kế, policy, logs, runbooks và báo cáo
infra/terraform/  Google Cloud infrastructure as code
pipelines/        Python CLI entry points
reports/          Generated reports và audit evidence
scripts/          PowerShell runners và PDF helpers
src/              Package implementation
tests/            Unit, integration, PIT, cloud-contract và hardening tests
```

## 18. Tài liệu nên đọc

| Tài liệu | Nội dung |
|---|---|
| [Báo cáo tổng kết 5 tuần](docs/BAO_CAO_TONG_KET_5_TUAN_POINT_IN_TIME_FEATURE_STORE.md) | Giải thích toàn bộ đề tài, kiến trúc, model, validation và kết quả |
| [Project progress](PROJECT_PROGRESS.md) | Chín mốc local |
| [GCP project progress](GCP_PROJECT_PROGRESS.md) | Tuần 3–5 trên Google Cloud |
| [Local implementation log](docs/IMPLEMENTATION_LOG.md) | Chi tiết các bước local |
| [Cloud implementation log](docs/GCP_IMPLEMENTATION_LOG.md) | Triển khai và acceptance trên GCP |
| [Data dictionary](docs/data_dictionary.md) | Ý nghĩa dữ liệu IEEE-CIS |
| [Feature catalog](docs/feature_catalog.md) | Danh sách và ý nghĩa PIT features |
| [PIT time policy](docs/pit_time_policy.md) | Cutoff và same-timestamp semantics |
| [Training dataset](docs/training_dataset.md) | 55 model inputs và preprocessing |
| [Cloud correctness report](docs/CLOUD_CORRECTNESS_REPORT.md) | Đối chiếu local/cloud |
| [Cloud cost report](docs/CLOUD_COST_REPORT.md) | Ước tính chi phí |

PDF báo cáo mới nhất: [BAO_CAO_TONG_KET_5_TUAN_POINT_IN_TIME_FEATURE_STORE.pdf](docs/BAO_CAO_TONG_KET_5_TUAN_POINT_IN_TIME_FEATURE_STORE.pdf).

## 19. Dữ liệu nhạy cảm và Git

Không commit:

- IEEE-CIS CSV/Parquet hoặc generated datasets;
- `kaggle.json`, `.env`, service-account keys hoặc credential;
- `.venv`, Terraform local state/tfvars và runtime volumes;
- trained model binaries nếu không có release policy phù hợp.

Chỉ commit code, config không chứa secret, tests và tài liệu cần thiết để tái tạo kết quả.
