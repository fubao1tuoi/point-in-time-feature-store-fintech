# KIẾN TRÚC VÀ CÁC LUỒNG XỬ LÝ

## Point-in-Time Correct Feature Store và pipeline phát hiện gian lận

**Phạm vi:** Trích riêng từ phần 5 của báo cáo tổng kết 5 tuần<br>
**Môi trường:** Local và Google Cloud<br>
**Ngày cập nhật:** 02/12/2026

Tài liệu này trình bày cách các lớp dữ liệu, feature store, mô hình và dịch vụ Google Cloud kết nối với
nhau. Khái niệm về từng đầu vào đã được giải thích trong báo cáo tổng; phần này tập trung vào kiến trúc
và trình tự xử lý.

**Bản sơ đồ trực quan:** [`KIEN_TRUC_TONG_THE_POINT_IN_TIME_FEATURE_STORE.pdf`](./KIEN_TRUC_TONG_THE_POINT_IN_TIME_FEATURE_STORE.pdf)

## 1. Kiến trúc tổng thể

```text
IEEE-CIS Raw CSV
        |
        v
      Bronze
        |
        v
      Silver
      /  |  \
     /   |   \
    v    |    v
Full Offline  |   Daily/Backfill Published PIT Runs
PIT Store     |   + Feature Catalog
    |         |            |
    +----+----+            |
         |                 |
         v                 |
 Training Dataset          |
 15 raw + 20 PIT           |
 + 20 missing flags        |
         |                 |
         v                 |
 CatBoost Training         |
         |                 |
         v                 |
 Model Bundle              |
 + Active Model Catalog    |
         |                 |
         +--------+--------+
                  |
                  v
             Scoring Job
       +----------+----------+
       |          |          |
       v          v          v
    Silver    Published   Active Model
   giao dịch  PIT features   Bundle
   cần score  theo catalog  + Catalog
       |          |          |
       +----------+----------+
                  |
                  v
       Join Silver + PIT theo TransactionID
       + preprocessing + missing indicators
                  |
                  v
          Scoring Dataset 55 cột
                  |
                  v
       CatBoost tính fraud score
       + áp dụng decision threshold
                  |
                  v
       Prediction Parquet trên GCS
                  |
                  v
        BigQuery Score History
                  |
                  v
         Quality Checks theo ngày
                  |
             Tất cả PASS?
              /         \
           Không         Có
             |            |
             v            v
      Giữ pointer cũ   Active Score Pointer
                              |
                              v
                     active_daily_scores
```

## 2. Luồng huấn luyện

Luồng này chạy khi khởi tạo model hoặc tạo model version mới:

1. Đọc labeled Silver train rows.
2. Join với Full Offline PIT Store theo `TransactionID`.
3. Chia train/validation/internal test theo thời gian.
4. Fit preprocessing chỉ trên train.
5. Tạo 55 model inputs.
6. Train raw baseline và raw + PIT bằng cùng cấu hình CatBoost.
7. Chọn iteration, đánh giá metrics và threshold theo policy.
8. Đóng gói model, preprocessing, feature contract và lineage thành Model Bundle.
9. Publish immutable model run và chuyển Active Model Catalog sau validation.

Luồng training không chạy mỗi ngày. Daily pipeline dùng lại model version đã được duyệt.

## 3. Luồng daily/backfill feature

1. Workflow nhận daily hoặc backfill arguments.
2. Feature Job đọc Silver và xác định observation dates.
3. PIT engine đọc lịch sử trước từng observation cho hai entity views.
4. Engine tạo 20 PIT features.
5. Output được ghi vào immutable STAGING run.
6. Pipeline kiểm tra dates, schema, rows, unique IDs, checksum và fingerprint.
7. Run được chuyển sang PUBLISHED nếu toàn bộ validation pass.
8. Feature Catalog chuyển các ngày liên quan sang run mới bằng generation precondition.

Nếu Feature Job fail, Workflow dừng và Scoring Job không được gọi.

## 4. Luồng tạo Scoring Dataset và dự đoán

Scoring Job sử dụng ba nguồn với ba vai trò khác nhau:

| Đầu vào | Vai trò |
|---|---|
| Silver | Cung cấp observation, thời gian và 15 raw features |
| Published PIT run | Cung cấp 20 PIT features; được chọn qua Feature Catalog |
| Model Bundle | Cung cấp preprocessing, fill values, thứ tự 55 cột, CatBoost model và threshold |

Các bước xử lý:

1. Resolve Active Model Catalog và kiểm tra Model Bundle PUBLISHED.
2. Resolve Feature Catalog cho từng observation date và kiểm tra PIT run PUBLISHED.
3. Đọc Silver rows thuộc phạm vi cần score.
4. Join Silver và PIT features theo `TransactionID`.
5. Áp dụng preprocessing đã fit trên train.
6. Tạo 20 missing indicators và kiểm tra đủ đúng 55 cột.
7. CatBoost tính fraud score cho từng observation.
8. Áp dụng threshold để tạo predicted label.
9. Kiểm tra prediction rồi ghi immutable Parquet và scoring manifest lên GCS.
10. Ghi score history, scoring run metadata và quality summary vào BigQuery.
11. Chuyển Active Score Pointer nếu mọi ngày đều PASS.

Cách nói ngắn gọn:

> Silver và PIT features tạo ra Scoring Dataset. Model Bundle quy định cách chuẩn hóa và dự đoán trên
> Scoring Dataset đó.

## 5. Luồng điều phối Google Cloud

```text
Cloud Scheduler hoặc người vận hành
        |
        v
Google Workflows: kiểm tra mode/date
        |
        v
Cloud Run Feature Job
        |
        v
Validate + publish PIT run trên GCS
        |
        | chỉ đi tiếp nếu thành công
        v
Cloud Run Scoring Job
        |
        v
Prediction Parquet trên GCS
        |
        v
BigQuery history + quality gate
        |
        v
Active daily score view
        |
        v
Workflow trả SUCCEEDED hoặc FAILED
```

Workflow chờ từng Cloud Run Job hoàn thành; Feature Job và Scoring Job không chạy song song. Terraform
quản lý resource/IAM; Cloud Logging và Monitoring theo dõi execution.

## 6. Daily, retry và backfill

### 6.1. Daily

Với processing date `D`, pipeline xử lý `[D-3, D)`. Ví dụ ngày 16/01 xử lý 13, 14 và 15/01. Run mới
không mặc định active chỉ vì chạy sau; nó chỉ thay active pointers sau khi validation và quality gate pass.

### 6.2. Retry

Cùng yêu cầu tạo cùng deterministic run IDs. Nếu run đã publish thành công, pipeline trả
`ALREADY_PUBLISHED`; BigQuery không tăng số dòng. Nếu cùng run ID nhưng phạm vi hoặc manifest khác,
pipeline báo conflict.

### 6.3. Backfill

Backfill nhận `[start_date, end_date)` và chỉ thay các ngày trong phạm vi. Pipeline không delete-first.
Nó tạo replacement run, validate, score lại, chạy quality gate rồi mới chuyển pointers. Run cũ vẫn được
giữ để audit.

## 7. Lưu trữ và phục vụ kết quả

Cloud Storage giữ immutable files và lineage:

```text
datasets/<dataset>/v<version>/runs/<run_id>/data/
datasets/<dataset>/v<version>/runs/<run_id>/manifests/
catalog/<dataset>/v<version>/...
```

BigQuery dataset `pit_feature_store_ops` gồm:

| Object | Vai trò |
|---|---|
| `daily_scores` | Giữ toàn bộ daily/backfill score history |
| `scoring_runs` | Metadata của mỗi scoring run |
| `quality_summary` | Quality result theo date/run |
| `active_score_partitions` | Mỗi ngày trỏ tới một scoring run hiện hành |
| `active_daily_scores` | View consumer sử dụng, không trả duplicate versions |

## 8. Vai trò của DuckDB

DuckDB là engine SQL chạy bên trong local process hoặc Cloud Run container, không phải database server
chạy liên tục. DuckDB được dùng để đọc CSV/Parquet, join, cast, deduplicate, tính PIT features, tạo scoring
dataset, kiểm tra dữ liệu và ghi Parquet.

| Thành phần | Vai trò |
|---|---|
| DuckDB | Xử lý và tính toán dữ liệu trong mỗi job |
| Cloud Storage | Lưu file dữ liệu, model, manifests và catalogs |
| BigQuery | Truy vấn score, quality và active results |
