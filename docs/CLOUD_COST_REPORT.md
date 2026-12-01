# Báo cáo ước tính chi phí Google Cloud

Ngày ước tính: 02/12/2026. Đây là dự toán kỹ thuật, không thay thế hóa đơn Billing. Giá thực tế còn phụ
thuộc tỷ giá, billing account dùng chung free tier và lượng dữ liệu tăng theo thời gian.

## 1. Phạm vi hiện tại

- Region `asia-southeast1`; một daily workflow mỗi ngày.
- Feature job: 8 vCPU, 32 GiB, khoảng 2 phút cho 3 partition.
- Scoring job: 4 vCPU, 16 GiB; Cloud Run Jobs tính tối thiểu 1 phút.
- GCS hiện dùng 1.729.798.155 bytes, xấp xỉ 1,61 GiB.
- BigQuery có 4.166 rows ở ba bảng, tổng logical bytes dưới 1 MiB.

## 2. Cloud Run Jobs

Giá Jobs mặc định 0,000018 USD/vCPU-second và 0,000002 USD/GiB-second. Upper-bound trước free tier:

```text
Feature/ngày = 8 × 120 × 0,000018 + 32 × 120 × 0,000002 = 0,02496 USD
Scoring/ngày = 4 × 60 × 0,000018 + 16 × 60 × 0,000002 = 0,00624 USD
30 ngày ≈ 0,936 USD/tháng
```

Khối lượng tháng khoảng 36.000 vCPU-seconds và 144.000 GiB-seconds, thấp hơn free tier công bố
240.000 vCPU-seconds và 450.000 GiB-seconds. Nếu billing account chưa dùng allowance ở project khác,
compute có thể bằng 0 USD. Nguồn: [Cloud Run pricing](https://cloud.google.com/run/pricing).

## 3. Storage và BigQuery

GCS 1,61 GiB là phần có khả năng phát sinh đều. Giả định 0,03 USD/GiB-month thì khoảng 0,05 USD/tháng;
versioning có thể làm tăng số này. Lifecycle 7 ngày cho staging/tmp/failed và noncurrent versions giúp
khống chế tăng trưởng. Nguồn: [Cloud Storage pricing](https://cloud.google.com/storage/pricing).

BigQuery thấp hơn free tier 10 GiB storage và 1 TiB query processing/tháng. Batch load từ GCS không
tính phí compute; dự kiến hiện tại 0 USD. Nguồn: [BigQuery pricing](https://cloud.google.com/bigquery/pricing).

## 4. Orchestration và build

- Một Scheduler job nằm trong ba job miễn phí: 0 USD.
  [Cloud Scheduler pricing](https://cloud.google.com/scheduler/pricing).
- Workflow dưới 600 internal steps/tháng, trong free allowance: 0 USD.
  [Workflows pricing](https://cloud.google.com/workflows/pricing).
- Cloud Build chỉ chạy khi release code; allowance 2.500 build-minutes/tháng.
  [Cloud Build pricing](https://cloud.google.com/build/pricing).
- Artifact Registry miễn phí 0,5 GiB đầu; cần dọn image cũ khi vượt mức.
  [Artifact Registry pricing](https://cloud.google.com/artifact-registry/pricing).

## 5. Tổng dự kiến và rủi ro

| Nhóm | Trước free tier | Dự kiến hiện tại |
|---|---:|---:|
| Cloud Run daily feature + scoring | ~0,94 USD/tháng | 0–0,94 USD |
| GCS 1,61 GiB | ~0,05 USD/tháng | ~0,05 USD |
| BigQuery, Scheduler, Workflows | rất nhỏ | ~0 USD |
| Build + registry | phụ thuộc số release | ~0 USD |
| **Tổng** | **xấp xỉ 1 USD/tháng** | **thường dưới 1 USD/tháng** |

Chi phí tăng khi backfill dài, giữ nhiều immutable runs, build liên tục hoặc query BigQuery không filter
partition. Budget alert chỉ cảnh báo, không tự ngắt dịch vụ; cần xem Billing Report hàng tuần.

