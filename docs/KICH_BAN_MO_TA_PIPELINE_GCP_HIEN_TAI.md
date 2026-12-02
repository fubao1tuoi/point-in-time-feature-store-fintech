# KỊCH BẢN MÔ TẢ PIPELINE GCP HIỆN TẠI

Tài liệu này được mở riêng khi trình bày sơ đồ kiến trúc. Nội dung đi theo thứ tự từ trái sang phải
trên file `SO_DO_PIPELINE_GCP_HIEN_TAI_KIEN_TRUC.pdf`.

## Phạm vi pipeline hiện tại

Pipeline hiện tại bắt đầu từ Silver data đã có trên Cloud Storage và kết thúc khi PIT feature
partitions được validate, publish và ghi nhận trong catalog.

```text
Silver transactions
→ Incremental PIT feature job
→ Validation
→ Immutable run + manifest
→ Partition catalog
```

BigQuery và model scoring là giai đoạn tiếp theo, chưa nằm trong pipeline đang chạy.

## 1. Code được đóng gói thành image

Source code được lưu trên GitHub và gắn với Git commit SHA. Cloud Build đóng gói source code, Python,
DuckDB, dependencies và các command thành Docker image.

Image được lưu trong Artifact Registry theo digest SHA-256. Cloud Run sử dụng digest thay vì chỉ dựa
vào tag, nhờ vậy có thể xác định chính xác phiên bản code và thư viện đã tạo ra dữ liệu.

```text
GitHub
→ Cloud Build
→ Artifact Registry
→ Cloud Run
```

## 2. Terraform quản lý hạ tầng

Terraform mô tả các tài nguyên gồm Cloud Run Job, Workflow, Scheduler, service accounts và IAM.

Terraform state ánh xạ code với tài nguyên thật trên GCP. `terraform plan` hiện trả `No changes`, cho
thấy hạ tầng thật đang khớp configuration và không có configuration drift ngoài ý muốn.

## 3. Pipeline nhận yêu cầu chạy

Pipeline có ba hình thức vận hành:

- **Daily:** nhận processing date `D` và tạo lại observations trong `[D-3, D)`.
- **Backfill:** nhận start date, end date exclusive, reason và requested_by.
- **Rollback:** nhận partition dates và target published run cần quay về.

Ví dụ daily với processing date 14/01:

```text
Observation dates = 11, 12, 13/01
Run ID            = daily_20170114_v1
```

## 4. Workflow điều phối

Google Workflows đọc mode và parameters, tạo danh sách arguments rồi gọi Cloud Run Job. Workflow chờ
long-running operation hoàn thành.

Nếu Cloud Run Job thành công, Workflow trả `SUCCEEDED`. Nếu container hoặc validation fail, Workflow
cũng fail và không báo thành công giả.

Cloud Scheduler chỉ là bộ hẹn giờ gọi Workflow. Scheduler hiện `PAUSED` vì IEEE-CIS là dữ liệu lịch
sử, chưa có daily source ở ngày hiện tại.

## 5. Cloud Run đọc Silver và history

Cloud Run Job `pit-features-incremental` đọc Silver transactions trên GCS.

Observation output chỉ thuộc khoảng ngày được yêu cầu. Tuy nhiên các feature windows vẫn đọc đầy đủ
history xảy ra trước prediction time. Do đó “daily xử lý ba ngày” không có nghĩa feature chỉ nhìn lại
ba ngày.

Ví dụ feature count 7 ngày của observation 13/01 vẫn đọc giao dịch trước 13/01 trong window 7 ngày.

## 6. Tính primary và secondary PIT features

Mỗi observation được tính 20 historical features theo hai entity views:

- primary: card-address entity;
- secondary: card entity.

Strict PIT cutoff bảo đảm feature tại một observation chỉ dùng event xảy ra trước observation đó.
Event tương lai không được đi ngược vào feature quá khứ.

## 7. Ghi vào immutable run mới

Kết quả không ghi đè trực tiếp dữ liệu active. Mỗi execution tạo một run ID và prefix riêng:

```text
runs/<run_id>/
  data/v1/observation_date=.../
  manifests/STAGING.json
```

Run cũ vẫn nguyên vẹn trong lúc run mới đang được tính. Đây là điều kiện cần để failed run không làm
hỏng feature table đang được consumer sử dụng.

## 8. Validation trước publish

Pipeline kiểm tra:

- schema và kiểu dữ liệu;
- row count;
- `TransactionID` uniqueness;
- đúng observation dates;
- checksum và semantic fingerprint;
- Parquet files có thể đọc được.

Nếu một kiểm tra fail, run được đánh dấu `FAILED` và catalog không thay đổi. Consumer tiếp tục đọc
published run cũ.

## 9. Publish manifest và catalog

Khi validation pass, pipeline tạo `PUBLISHED.json`, sau đó cập nhật partition catalog:

```text
observation_date → active run_id
```

Consumer luôn đọc catalog và kiểm tra `PUBLISHED` manifest; không tự chọn folder mới nhất.

Generation precondition ngăn hai process ghi đè catalog đồng thời. Nếu catalog đã được process khác
cập nhật, request dùng generation cũ sẽ bị từ chối.

## 10. Logging và bằng chứng vận hành

Cloud Logging giữ log của Workflow và Cloud Run executions. GCS giữ immutable runs, manifests và
catalog.

Kết quả có thể truy ngược bằng:

```text
Git commit SHA
→ image digest
→ Workflow execution ID
→ Cloud Run execution ID
→ run ID
→ manifest và catalog generation
```

## 11. Cách mô tả ba luồng vận hành

### Daily

Daily run tạo lại ba observation dates gần nhất. Các ngày chồng lặp chỉ chuyển sang run mới sau khi
validation pass. Rerun cùng một run ID trả `ALREADY_PUBLISHED` và không tạo duplicate.

### Backfill

Backfill tính lại đúng khoảng ngày trong quá khứ, ghi vào backfill run riêng rồi thay catalog pointers.
Pipeline không xóa active partitions trước compute. Nếu backfill fail, catalog vẫn trỏ về bản cũ.

### Rollback

Rollback không tính feature lại. Catalog pointers được chuyển về một published run cũ. Backfill
output vẫn còn trên GCS để audit hoặc điều tra.

## 12. Kết luận ngắn

Pipeline hiện tại bảo đảm bốn yêu cầu chính:

1. feature được tính đúng theo thời gian;
2. dữ liệu chỉ active sau validation;
3. daily rerun và backfill không làm mất version cũ;
4. rollback thực hiện bằng catalog pointer thay vì tính lại toàn bộ dữ liệu.
