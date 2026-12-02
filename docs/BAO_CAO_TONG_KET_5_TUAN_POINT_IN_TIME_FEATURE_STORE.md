# BÁO CÁO TỔNG KẾT ĐỀ TÀI

## XÂY DỰNG POINT-IN-TIME CORRECT FEATURE STORE VÀ PIPELINE PHÁT HIỆN GIAN LẬN TRÊN GOOGLE CLOUD

**Thời gian thực hiện:** 5 tuần<br>
**Dữ liệu kiểm chứng:** IEEE-CIS Fraud Detection<br>
**Lĩnh vực:** Data Engineering, Feature Platform, Machine Learning<br>
**Môi trường:** Local và Google Cloud, region `asia-southeast1`<br>
**GitHub repository:** [point-in-time-feature-store-fintech](https://github.com/fubao1tuoi/point-in-time-feature-store-fintech)<br>
**Ngày tổng kết:** 02/12/2026

---

## 1. Tóm tắt đề tài

Đề tài xây dựng một hệ thống tạo và quản lý đặc trưng lịch sử đúng theo thời gian, gọi là
**Point-in-Time Correct Feature Store**. Hệ thống được kiểm chứng bằng bài toán phát hiện gian lận giao
dịch, nhưng cách thiết kế có thể áp dụng cho các bài toán khác như chấm điểm tín dụng, dự đoán khách hàng
rời bỏ hoặc dự báo rủi ro.

Khi dự đoán một giao dịch tại thời điểm `T`, hệ thống chỉ được sử dụng thông tin đã tồn tại trước `T`.
Nếu dữ liệu phát sinh sau `T` đi ngược vào feature của quá khứ, kết quả huấn luyện sẽ bị rò rỉ tương lai
và không phản ánh khả năng hoạt động thật.

Sau 5 tuần, project đã hoàn thành một batch data platform từ raw data đến kết quả dự đoán trên Google
Cloud. Sản phẩm gồm Bronze/Silver, PIT feature engine, offline feature store, training dataset, CatBoost
model, daily/backfill pipeline, immutable publishing, BigQuery serving, quality gate, monitoring và
Terraform.

Các kết quả nổi bật:

- Full Silver và Offline Feature Store có 1.097.231 giao dịch.
- Feature Store có 20 PIT features trên hai entity views.
- Training dataset có 590.540 giao dịch và 55 model inputs.
- Model raw + PIT tốt hơn raw baseline trên ROC-AUC, PR-AUC và Precision@100.
- Daily, retry và backfill đã chạy end-to-end trên Google Cloud.
- Active serving có 17.112 rows, 17.112 unique `TransactionID` và không duplicate.
- Bộ kiểm thử hiện tại có 139 tests pass; Ruff pass.

## 2. Bài toán, mục tiêu và phạm vi

### 2.1. Bài toán cần giải quyết

Một feature như “số giao dịch của thẻ trong 24 giờ gần nhất” phải được tính khác nhau tại từng thời điểm.
Giao dịch lúc 10:00 chỉ được nhìn các giao dịch trước 10:00; giao dịch lúc 12:00 có thể nhìn thêm lịch sử
từ 10:00 đến trước 12:00.

Project cần bảo đảm:

1. Dữ liệu tương lai không đi vào feature của quá khứ.
2. Cùng một định nghĩa feature được dùng khi train và khi dự đoán.
3. Training dataset và model có thể được tái tạo từ version, manifest và checksum.
4. Daily, retry và backfill không làm hỏng dữ liệu đang phục vụ.
5. Chỉ kết quả đã qua kiểm tra chất lượng mới được active.

### 2.2. Phạm vi đã hoàn thành

- Dữ liệu có cấu trúc IEEE-CIS Fraud Detection.
- Batch pipeline theo ngày, không phải hệ thống real-time.
- Hai surrogate entity views vì dataset không có customer/account ID thật.
- 20 PIT features và model CatBoost có 55 đầu vào.
- Full historical materialization, daily rolling window và manual backfill.
- Model training, evaluation, release, daily scoring và BigQuery serving.
- Triển khai Google Cloud bằng Docker, Cloud Run Jobs, Workflows, GCS, BigQuery và Terraform.

Dataset Kaggle là dữ liệu lịch sử tĩnh. Scheduler đã được kiểm thử thành công nhưng hiện chưa active tự
động vì chưa có nguồn dữ liệu production phát sinh hàng ngày. Hệ thống đã được kiểm chứng về luồng batch,
nhưng không được xem là hệ thống chống gian lận thời gian thực ở quy mô ngân hàng.

## 3. Dữ liệu và các quyết định nền tảng

Phần này giải thích dữ liệu và các khóa sử dụng trước khi trình bày feature, model và pipeline.

### 3.1. Nguồn dữ liệu

| File | Vai trò | Kích thước |
|---|---|---:|
| `train_transaction.csv` | Giao dịch có nhãn `isFraud` | 683.351.067 bytes |
| `train_identity.csv` | Identity của một phần train | 26.529.680 bytes |
| `test_transaction.csv` | Giao dịch không công bố nhãn | 613.194.934 bytes |
| `test_identity.csv` | Identity của một phần test | 25.797.161 bytes |

Full Silver có 590.540 train rows và 506.691 test rows, tổng cộng 1.097.231 giao dịch.

Các nhóm cột chính:

- `TransactionAmt`: số tiền giao dịch.
- `ProductCD`: nhóm sản phẩm hoặc dịch vụ.
- `card1`–`card6`: thuộc tính thẻ đã được ẩn nghĩa chi tiết.
- `addr1`, `addr2`: thông tin vùng/quốc gia địa chỉ thanh toán.
- `P_emaildomain`, `R_emaildomain`: email domain của bên mua và bên nhận.
- `C1`–`C14`, `D1`–`D15`, `M1`–`M9`, `Vxxx`: các nhóm feature được ẩn một phần ý nghĩa.
- Identity: thông tin mạng, trình duyệt, thiết bị và dấu vết số; chỉ có cho một phần giao dịch.
- `isFraud`: nhãn gian lận của tập train.

### 3.2. Thời gian sự kiện

`TransactionDT` là số giây từ một mốc tham chiếu, không phải timestamp thực. Pipeline tạo:

```text
event_time = synthetic_epoch_UTC + TransactionDT seconds
```

Mỗi giao dịch trở thành một observation tại `prediction_time = event_time`. Với hai giao dịch cùng thời
điểm, `TransactionID` được dùng làm thứ tự phụ. Một history row chỉ hợp lệ khi:

```text
(history.event_time, history.TransactionID)
<
(observation.event_time, observation.TransactionID)
```

### 3.3. Surrogate entity keys

Historical features cần nhóm các giao dịch thuộc cùng một đối tượng. Vì IEEE-CIS không cung cấp customer
ID thật, project chọn:

- **Primary entity:** `card1 + addr1`, cụ thể hơn nhưng thiếu khi `addr1` null.
- **Secondary entity:** `card1`, coverage cao hơn nhưng nhóm rộng hơn.

Model nhận cả hai feature sets. Khi `addr1` tồn tại, model có lịch sử chi tiết theo thẻ–địa chỉ; khi
`addr1` thiếu, lịch sử theo `card1` vẫn có thể sử dụng.

Các metric dùng để lựa chọn entity gồm coverage, số entity, transactions/entity, singleton rate, repeat
coverage, entity skew và temporal span. Nhãn `isFraud` chỉ được dùng để chẩn đoán sau khi tạo key, không
được dùng trong công thức key.

### 3.4. Kiểm soát raw input

Mỗi raw file có size và SHA-256 trong manifest. Bốn file trên local và GCS đã được đối chiếu và có cùng
byte size, cùng SHA-256. Nhờ đó có thể xác nhận cloud pipeline đọc đúng bản dữ liệu đã kiểm tra ở local.

## 4. Các lớp dữ liệu và đầu vào của mô hình

Phần này định nghĩa các thành phần trước khi mô tả cách chúng được nối thành pipeline.

### 4.1. Bronze

Bronze giữ nguyên giá trị nguồn và thêm metadata:

- ingestion run ID;
- source name và source filename;
- source checksum SHA-256;
- thời điểm ingest UTC;
- source row number.

Metadata giúp truy ngược một row đến đúng file và lần ingest đã tạo ra nó.

### 4.2. Silver

Silver là bảng giao dịch chuẩn dùng chung cho feature, training và scoring. Pipeline thực hiện:

- cast type theo data contract;
- loại exact duplicate có kiểm soát;
- fail nếu cùng `TransactionID` nhưng nội dung xung đột;
- tạo `event_time`, `event_date`, `event_month`;
- left join transaction với identity để không làm mất giao dịch;
- tạo `has_identity`, primary/secondary entity IDs và routing metadata;
- ghi Parquet partition theo thời gian.

Silver cung cấp observation, time, raw model features và nhãn train. Silver chưa chứa 20 historical
features do project tự tính.

### 4.3. Full Offline PIT Feature Store

Offline Feature Store chứa 20 historical features cho toàn bộ lịch sử. Nó được dùng để xây training
dataset và kiểm thử full-data. Dữ liệu được partition theo `observation_date` và có version.

Mười loại feature được tính cho hai entity views:

| Loại feature | Primary prefix `card_addr_` | Secondary prefix `card_` |
|---|---|---|
| Số giao dịch 1 giờ | `txn_count_1h` | `txn_count_1h` |
| Số giao dịch 24 giờ | `txn_count_24h` | `txn_count_24h` |
| Số giao dịch 7 ngày | `txn_count_7d` | `txn_count_7d` |
| Tổng tiền 1 giờ | `amount_sum_1h` | `amount_sum_1h` |
| Tổng tiền 24 giờ | `amount_sum_24h` | `amount_sum_24h` |
| Tổng tiền 7 ngày | `amount_sum_7d` | `amount_sum_7d` |
| Tiền trung bình 24 giờ | `amount_avg_24h` | `amount_avg_24h` |
| Giao dịch lớn nhất 7 ngày | `amount_max_7d` | `amount_max_7d` |
| Số giây từ giao dịch trước | `seconds_since_previous_txn` | `seconds_since_previous_txn` |
| Số ProductCD khác nhau 7 ngày | `distinct_product_count_7d` | `distinct_product_count_7d` |

### 4.4. Daily/Backfill Published PIT Runs

Daily và backfill sử dụng cùng feature definitions với Offline Store, nhưng chỉ tạo output cho phạm vi
ngày cần xử lý. Mỗi lần chạy tạo immutable run riêng gồm Parquet, manifest và lineage.

Feature Catalog trả lời câu hỏi:

> Với observation date này, scoring phải đọc PIT features từ run nào?

Catalog chỉ trỏ đến run có manifest PUBLISHED. Run STAGING hoặc FAILED không được consumer sử dụng.

### 4.5. 55 đầu vào của mô hình

#### Nhóm 1 — 15 raw features từ Silver

| Loại | Cột |
|---|---|
| Số tiền | `TransactionAmt` |
| Sản phẩm | `ProductCD` |
| Thẻ | `card1`, `card2`, `card3`, `card4`, `card5`, `card6` |
| Địa chỉ | `addr1`, `addr2` |
| Email | `P_emaildomain`, `R_emaildomain` |
| Thiết bị | `DeviceType`, `DeviceInfo` |
| Mức xác định entity | `entity_resolution_level` |

`TransactionAmt` là cột số. Mười bốn cột còn lại được xử lý như dữ liệu phân loại.

#### Nhóm 2 — 20 PIT features

Mười loại feature trong mục 4.3 được tính cho primary entity và secondary entity, tạo thành 20 cột.

#### Nhóm 3 — 20 missing indicators

Mỗi PIT feature có một cột `feature_name__missing`:

- `1`: PIT value ban đầu thiếu và pipeline phải điền giá trị thay thế.
- `0`: PIT value ban đầu tồn tại bình thường.

Ví dụ, thẻ chưa từng xuất hiện sẽ không có `card_seconds_since_previous_txn`. Pipeline điền median đã
tính trên tập train và đặt `card_seconds_since_previous_txn__missing = 1`. Model nhờ đó biết đây là giá
trị được điền, không phải khoảng thời gian thật.

```text
15 raw features
+ 20 PIT features
+ 20 missing indicators
= 55 model inputs
```

### 4.6. Training Dataset

Training Dataset được tạo bằng cách:

```text
Silver train rows: 15 raw features + isFraud
        JOIN TransactionID
Full Offline PIT Store: 20 PIT features
        + tạo 20 missing indicators
        = 55 model inputs + label
```

Train/validation/internal test được chia theo thời gian 70%–15%–15%. Preprocessing chỉ fit trên training
period; validation và internal test không đóng góp median hoặc vocabulary.

### 4.7. Model Bundle và Active Model Catalog

Model Bundle là gói đầy đủ để dùng lại model đã huấn luyện. Nó chứa:

- CatBoost model đã học từ Training Dataset 55 đầu vào và nhãn `isFraud`;
- danh sách và thứ tự 55 cột;
- preprocessing đã fit trên train;
- category vocabulary, missing/unknown tokens;
- fill values cho PIT features bị thiếu;
- model version và feature version;
- decision threshold;
- SHA-256, metrics và lineage.

Active Model Catalog trả lời câu hỏi:

> Scoring Job hiện phải dùng Model Bundle nào?

Model Bundle không được join vào từng giao dịch như một bảng. Nó cung cấp quy tắc chuẩn hóa và model để
tính điểm trên Scoring Dataset.

### 4.8. Fraud score, predicted label và fraud rate

- **Fraud score:** điểm từ 0 đến 1 cho một observation cụ thể do CatBoost tạo ra.
- **Predicted label:** nhãn cảnh báo được tạo bằng cách so fraud score với decision threshold.
- **Fraud rate:** tỷ lệ giao dịch gian lận trong cả một nhóm dữ liệu, không phải đầu ra riêng của một observation.

Ví dụ:

```text
fraud_score = 0,94
threshold   = 0,9069188734

0,94 >= threshold
-> predicted_label = 1
-> cảnh báo có khả năng gian lận
```

## 5. Kiến trúc và các luồng xử lý

Các thành phần đã được định nghĩa ở mục 4. Phần này mới trình bày cách chúng kết nối với nhau.

### 5.1. Kiến trúc tổng thể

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

### 5.2. Luồng huấn luyện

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

### 5.3. Luồng daily/backfill feature

1. Workflow nhận daily hoặc backfill arguments.
2. Feature Job đọc Silver và xác định observation dates.
3. PIT engine đọc lịch sử trước từng observation cho hai entity views.
4. Engine tạo 20 PIT features.
5. Output được ghi vào immutable STAGING run.
6. Pipeline kiểm tra dates, schema, rows, unique IDs, checksum và fingerprint.
7. Run được chuyển sang PUBLISHED nếu toàn bộ validation pass.
8. Feature Catalog chuyển các ngày liên quan sang run mới bằng generation precondition.

Nếu Feature Job fail, Workflow dừng và Scoring Job không được gọi.

### 5.4. Luồng tạo Scoring Dataset và dự đoán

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

### 5.5. Luồng điều phối Google Cloud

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

### 5.6. Daily, retry và backfill

#### Daily

Với processing date `D`, pipeline xử lý `[D-3, D)`. Ví dụ ngày 16/01 xử lý 13, 14 và 15/01. Run mới
không mặc định active chỉ vì chạy sau; nó chỉ thay active pointers sau khi validation và quality gate pass.

#### Retry

Cùng yêu cầu tạo cùng deterministic run IDs. Nếu run đã publish thành công, pipeline trả
`ALREADY_PUBLISHED`; BigQuery không tăng số dòng. Nếu cùng run ID nhưng phạm vi hoặc manifest khác,
pipeline báo conflict.

#### Backfill

Backfill nhận `[start_date, end_date)` và chỉ thay các ngày trong phạm vi. Pipeline không delete-first.
Nó tạo replacement run, validate, score lại, chạy quality gate rồi mới chuyển pointers. Run cũ vẫn được
giữ để audit.

### 5.7. Lưu trữ và phục vụ kết quả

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

### 5.8. Vai trò của DuckDB

DuckDB là engine SQL chạy bên trong local process hoặc Cloud Run container, không phải database server
chạy liên tục. DuckDB được dùng để đọc CSV/Parquet, join, cast, deduplicate, tính PIT features, tạo scoring
dataset, kiểm tra dữ liệu và ghi Parquet.

| Thành phần | Vai trò |
|---|---|
| DuckDB | Xử lý và tính toán dữ liệu trong mỗi job |
| Cloud Storage | Lưu file dữ liệu, model, manifests và catalogs |
| BigQuery | Truy vấn score, quality và active results |

## 6. Validation và điều kiện publish

Validation được trình bày sau kiến trúc để người đọc biết mỗi check bảo vệ bước nào.

### 6.1. Kiểm tra tham số

- Daily bắt buộc có `processing_date`; không nhận `start_date/end_date`.
- Backfill bắt buộc có đủ `start_date/end_date`; `start_date < end_date`.
- Ngày phải đúng `YYYY-MM-DD`; danh sách ngày không rỗng và không trùng.

### 6.2. Kiểm tra Feature Registry và Silver

- YAML đúng schema và tên output không trùng.
- Hai entity views dùng cùng event time, ordering và cutoff policy.
- Feature/source version đúng yêu cầu.
- Source Parquet tồn tại và đọc được.

### 6.3. Kiểm tra PIT output

- Actual partitions đúng bằng requested dates.
- Output không rỗng.
- `row_count = unique TransactionID`.
- Đủ schema và 20 PIT columns.
- Output file paths không trùng.
- File checksum và semantic fingerprint được ghi vào validation evidence.

### 6.4. Kiểm tra trước publish

- Run bắt đầu ở trạng thái STAGING.
- PUBLISHED manifest bắt buộc có validation evidence.
- Run ID và state files là immutable.
- Catalog chỉ cập nhật khi GCS generation vẫn đúng.
- Run FAILED không thay catalog.

### 6.5. Kiểm tra trước scoring

- Active model catalog và model manifest phải thống nhất run/version/feature list.
- Model, preprocessing và training manifest thuộc cùng published model run.
- Feature Catalog version phù hợp model requirement.
- Mỗi ngày có PUBLISHED PIT partition và đủ 20 PIT columns.

### 6.6. Kiểm tra Scoring Dataset và model output

- Silver–PIT join là one-to-one.
- `prediction_time` khớp feature event time.
- Preprocessing raw feature order và PIT fill values khớp model contract.
- 55 model inputs không còn null.
- Số score bằng số input rows.
- Score hữu hạn và nằm trong `[0,1]`.

### 6.7. BigQuery quality gate

Mỗi observation date chỉ PASS khi:

- có output row;
- rows bằng unique `TransactionID`;
- không có fraud score null;
- mọi score nằm trong `[0,1]`.

Số quality rows và số ngày PASS phải bằng đúng số ngày mong đợi. Chỉ sau đó active pointers mới được
chuyển. Nếu thiếu một ngày, consumer tiếp tục dùng run cũ.

### 6.8. Idempotency

Feature/scoring dùng deterministic run IDs. PUBLISHED run trả `ALREADY_PUBLISHED`. BigQuery dùng `MERGE`
và chỉ load prediction khi scoring run chưa tồn tại. Acceptance retry xác nhận row count không tăng và
duplicate bằng 0.

## 7. Công việc đã thực hiện theo kế hoạch 5 tuần

Phần này trình bày theo thời gian thực hiện. Các khái niệm kỹ thuật đã được giải thích ở mục 3–6.

## 7.1. Tuần 1 — Chốt bài toán, hiểu dữ liệu và chọn entity

### Tóm tắt tuần 1

| Nội dung | Tóm tắt |
|---|---|
| Mục tiêu | Hiểu dữ liệu, chốt phạm vi và xác định cách nhóm lịch sử |
| Công việc chính | Profiling, data dictionary, checksum và entity-key analysis |
| Kết quả | Chốt primary `card1 + addr1`, secondary `card1`; raw inputs có thể kiểm tra và truy vết |

Chi tiết đã hoàn thành:

- Chốt đề tài, dataset và output mong đợi.
- Tạo repository structure, Python environment và dependency configuration.
- Viết inventory/profiling tự động.
- Kiểm tra rows, columns, schema, null, cardinality, `TransactionID`, `isFraud`, identity coverage và time range.
- Viết data dictionary dựa trên mô tả chính thức.
- Tạo SHA-256 raw manifest.
- Phân tích coverage, singleton, repeat coverage, skew và temporal span của entity candidates.

## 7.2. Tuần 2 — Pipeline local, PIT correctness và model

### Tóm tắt tuần 2

| Nội dung | Tóm tắt |
|---|---|
| Mục tiêu | Xây pipeline local từ raw đến model và kiểm tra PIT correctness |
| Công việc chính | Bronze/Silver, Feature Registry, golden data, PIT engine, offline store, training và hardening |
| Kết quả | Offline store 1.097.231 rows; 20 PIT features; model PIT tốt hơn baseline |

Các mốc thực hiện:

1. Bronze/Silver data foundation.
2. Surrogate entity implementation và deterministic IDs.
3. Feature Registry và feature catalog.
4. Golden dataset cho no-history, boundary, same-time, null entity và future event.
5. Primary/secondary PIT feature computation.
6. Versioned Offline Feature Store và local backfill.
7. Temporal training dataset và train-only preprocessing.
8. Raw baseline và raw + PIT CatBoost.
9. Leakage audit, benchmark, hardening, documentation và demo.

### Vì sao chọn CatBoost

CatBoost phù hợp vì dataset có 14 categorical features, có thể xử lý category trực tiếp và hỗ trợ cân
bằng class. Cùng một cấu hình được dùng cho baseline/PIT để chênh lệch kết quả chủ yếu phản ánh giá trị
của feature mới. Random Forest có thể làm tham chiếu nhưng cần thêm bước category encoding và có thể tạo
ma trận rất rộng.

Cấu hình MVP:

| Tham số | Giá trị |
|---|---:|
| Iterations tối đa | 300 |
| Learning rate | 0,08 |
| Depth | 7 |
| L2 regularization | 5,0 |
| Early stopping | 40 vòng |
| Class weights | Balanced |
| Random seed | 42 |

### Các metric đánh giá

Không dùng Accuracy làm metric chính vì fraud chỉ chiếm khoảng 3,5%. Mô hình luôn dự đoán “bình thường”
vẫn có thể đạt Accuracy 96,5% nhưng không tìm được fraud nào.

| Metric | Cách hiểu |
|---|---|
| ROC-AUC | Khả năng xếp fraud cao hơn giao dịch bình thường; 0,5 gần ngẫu nhiên, gần 1 càng tốt |
| PR-AUC | Mối quan hệ giữa độ chính xác của cảnh báo và tỷ lệ fraud tìm được; phù hợp khi fraud hiếm |
| Recall@FPR | Tìm được bao nhiêu fraud khi giới hạn tỷ lệ giao dịch bình thường bị cảnh báo nhầm |
| Precision@K | Trong K giao dịch ưu tiên cao nhất, có bao nhiêu fraud thật |

Precision là tỷ lệ fraud thật trong các cảnh báo. Recall là tỷ lệ fraud được tìm thấy trong tổng số fraud
có thật. FPR là tỷ lệ giao dịch bình thường bị cảnh báo nhầm.

### Kết quả model

| Split | Model | ROC-AUC | PR-AUC |
|---|---|---:|---:|
| Validation | Raw | 0,849364 | 0,304732 |
| Validation | Raw + PIT | **0,860614** | **0,329254** |
| Internal test | Raw | 0,815880 | 0,236695 |
| Internal test | Raw + PIT | **0,829082** | **0,254277** |

Tại FPR 1% trên internal test, model PIT tìm được khoảng 18,11% fraud; baseline tìm được 17,12%. Trong
top 100 giao dịch, model PIT tìm đúng 83 fraud; baseline tìm đúng 74.

Decision threshold `0,9069188734` được chọn trên validation với target FPR 1%. Internal test không tham
gia chọn threshold.

## 7.3. Tuần 3 — Container hóa và cloud foundation

### Tóm tắt tuần 3

| Nội dung | Tóm tắt |
|---|---|
| Mục tiêu | Đưa pipeline local lên cloud theo cách có thể tái lập và quản lý được |
| Công việc chính | Cloud config, Docker, GCS, Cloud Build, Artifact Registry, IAM, Cloud Run và Terraform |
| Kết quả | Raw/Bronze/Silver/full PIT chạy trên GCP; OOM được tối ưu; Terraform không drift |

Chi tiết đã hoàn thành:

- Tạo project, billing budget/alerts và region policy.
- Chuẩn hóa cloud configuration và structured logs.
- Build Linux amd64 container chạy non-root.
- Tạo private/versioned GCS bucket và Artifact Registry.
- Tạo builder/runner service accounts theo least privilege.
- Build/publish image theo Git SHA và pin bằng digest.
- Chạy GCS read/write và future-event smoke trên Cloud Run.
- Import hạ tầng vào Terraform remote state.
- Upload/verify raw files và chạy Bronze/Silver/full PIT trên cloud.
- Refactor full PIT theo từng ngày sau khi lần đầu OOM ở 32 GiB.

Full PIT run hoàn thành 1.097.231 rows, 365 partitions và 20 features. Full rebuild mất khoảng 2 giờ 40
phút nên dành cho khởi tạo/major rebuild, không chạy hàng ngày.

## 7.4. Tuần 4 — Daily, immutable publish và backfill

### Tóm tắt tuần 4

| Nội dung | Tóm tắt |
|---|---|
| Mục tiêu | Vận hành theo ngày và sửa dữ liệu quá khứ mà không làm hỏng active data |
| Công việc chính | Immutable runs, manifests, catalog, daily, retry, backfill, Workflows và Scheduler |
| Kết quả | Daily, retry, overlap, backfill và Scheduler acceptance đều pass |

Chi tiết đã hoàn thành:

- Thiết kế STAGING/PUBLISHED/FAILED manifests.
- Mỗi run ghi vào immutable prefix riêng.
- Catalog update dùng GCS generation precondition.
- Daily xử lý rolling window `[D-3,D)`.
- Retry cùng run ID trả `ALREADY_PUBLISHED`.
- Backfill xử lý đúng `[start_date,end_date)` và không delete-first.
- Workflow chờ Feature Job hoàn thành và propagate failure.
- Scheduler kích hoạt Workflow thành công trong acceptance.
- Failed run không visible với consumer.

## 7.5. Tuần 5 — Model serving, BigQuery và monitoring

### Tóm tắt tuần 5

| Nội dung | Tóm tắt |
|---|---|
| Mục tiêu | Nối feature pipeline với model và tạo lớp kết quả có thể truy vấn/theo dõi |
| Công việc chính | Model registry, scoring job, BigQuery, quality gate, active pointers, dashboard và alerts |
| Kết quả | End-to-end feature → score chạy được; active view 17.112 rows không duplicate |

Chi tiết đã hoàn thành:

- Publish model bundle và active model catalog.
- Resolve đúng model, preprocessing và PIT partitions.
- Build Scoring Dataset và chạy CatBoost inference trên cloud.
- Publish prediction Parquet và scoring manifest.
- Tạo BigQuery history/run/quality/active tables và view.
- Chỉ chuyển active score sau quality PASS.
- Tạo dashboard và email alerts cho failure, missing partition, OOM và high memory.
- Đối chiếu local/cloud từ raw checksum đến PIT features và prediction.
- Hoàn thiện correctness report, cost report, runbook và demo.

## 8. Kết quả kiểm thử và bằng chứng

### 8.1. PIT correctness

- Thêm event 11:00 không thay đổi feature của observation 10:00.
- Same timestamp được sắp theo `TransactionID`.
- No-history, window boundary và null entity khớp golden expected results.
- Late event chỉ ảnh hưởng quá khứ khi chủ động backfill phạm vi liên quan.

### 8.2. Local/cloud reconciliation

- Bốn raw files khớp size và SHA-256.
- Silver local/cloud đều có 1.097.231 rows.
- PIT ngày 13/01 có 4.164 rows/unique IDs ở cả hai môi trường.
- 12 count/recency/max/distinct features khớp tuyệt đối.
- 8 sum/average features có sai số tối đa `1,1641532182693481e-10`, nhỏ hơn tolerance `1e-9`.
- Cloud/local prediction có 0 label mismatch và score delta tối đa khoảng `5,55e-17`.

### 8.3. End-to-end acceptance

- Daily workflow tạo 12.666 scores, 253 positive predictions và 3/3 quality rows PASS.
- Retry không tăng BigQuery row count.
- Backfill chỉ chuyển dates yêu cầu.
- Active serving có 4 ngày, 17.112 rows, 17.112 unique IDs và 0 duplicate.
- Terraform plan cuối trả `No changes`.

### 8.4. Automated checks

- 139 tests pass.
- Ruff pass.
- Terraform fmt/validate pass.
- Docker runtime và Cloud Build smoke pass.

## 9. Chi phí dự kiến

Ở quy mô hiện tại, feature job và scoring job có upper bound trước free tier khoảng 0,94 USD/tháng. GCS
khoảng 1,61 GiB, ước tính khoảng 0,05 USD/tháng theo giả định trong cost report. BigQuery, Scheduler và
Workflows đang ở quy mô nhỏ. Tổng dự kiến thường dưới 1 USD/tháng nếu free allowances còn khả dụng.

Rủi ro tăng chi phí chính là backfill dài, giữ nhiều immutable versions, build image thường xuyên và query
BigQuery không filter partition. Budget alert chỉ cảnh báo, không tự ngắt dịch vụ.

## 10. Sản phẩm đầu ra

### 10.1. Mã nguồn và hạ tầng

- Python package, pipeline CLIs và automated tests.
- Feature/entity/model/cloud configurations.
- Dockerfile, Cloud Build configuration và Artifact Registry image.
- Terraform cho GCS, IAM, Cloud Run, Workflow, Scheduler, BigQuery và Monitoring.

### 10.2. Dữ liệu và artifacts

- Raw checksum manifests.
- Bronze/Silver Parquet và build manifests.
- Full Offline PIT Store và daily/backfill runs.
- Training dataset, preprocessing, CatBoost models và evaluations.
- Immutable model/feature/prediction runs trên GCS.
- BigQuery history, quality và active serving objects.

### 10.3. Tài liệu

- Data dictionary, data contract và entity decision.
- PIT time policy và feature catalog.
- Local/cloud implementation logs.
- Deployment plan, runbooks, correctness report, cost report và demo guide.

## 11. Khó khăn và cách xử lý

| Khó khăn | Cách xử lý |
|---|---|
| Không có customer ID | Dùng hai surrogate entity views và đo coverage/repeat/skew |
| TransactionDT không phải timestamp | Tạo synthetic UTC epoch và time contract |
| Same timestamp | Dùng `TransactionID` làm secondary order |
| GCS không có atomic directory rename | Immutable runs + manifests + catalog pointer |
| Full PIT OOM | Xử lý từng ngày, tuần tự entity views và xóa intermediate files |
| Retry có nguy cơ duplicate | Deterministic run IDs + PUBLISHED check + BigQuery MERGE |
| Daily/backfill cùng tồn tại | History tables + active pointer/view |
| Floating point khác nhẹ local/cloud | So theo tolerance cho aggregations |
| Hạ tầng thủ công dễ drift | Terraform remote state và post-apply plan |

## 12. Hạn chế và hướng phát triển

- IEEE-CIS là dữ liệu lịch sử; production cần daily ingestion và delayed labels thật.
- Surrogate entity không phải customer identity thật.
- Full rebuild còn lâu; khi dữ liệu tăng cần đánh giá BigQuery SQL, Dataflow hoặc Dataproc.
- Chưa có lịch retraining, model drift monitoring và champion/challenger workflow tự động.
- Cần retention policy dài hạn khi số immutable runs và model versions tăng.
- Nếu cần real-time scoring, phải bổ sung streaming pipeline và online feature store.

## 13. Kết luận

Sau 5 tuần, project đã hoàn thành từ khảo sát dữ liệu đến một pipeline batch chạy thật trên Google Cloud.
Hệ thống bảo đảm mỗi observation chỉ sử dụng lịch sử hợp lệ, quản lý được feature/model versions, hỗ trợ
daily/retry/backfill an toàn và chỉ phục vụ score đã qua quality gate.

Model raw + PIT cải thiện kết quả so với raw baseline. Local/cloud outputs đã được đối chiếu từ raw
checksum đến feature và prediction. Sản phẩm cuối có thể vận hành, kiểm thử, theo dõi, tái lập và giải
thích được từ đầu đến cuối.

## Phụ lục — Tài liệu bằng chứng

- `PROJECT_PROGRESS.md`: chín mốc local.
- `GCP_PROJECT_PROGRESS.md`: tiến độ cloud Tuần 3–5.
- `docs/IMPLEMENTATION_LOG.md`: chi tiết local implementation.
- `docs/GCP_IMPLEMENTATION_LOG.md`: chi tiết cloud deployment/acceptance.
- `docs/CLOUD_CORRECTNESS_REPORT.md`: đối chiếu local/cloud.
- `docs/CLOUD_COST_REPORT.md`: dự toán chi phí.
- `docs/FINAL_CLOUD_RUNBOOK.md`: hướng dẫn vận hành.
- `docs/sql/demo_daily_scores.sql`: query demo serving.
