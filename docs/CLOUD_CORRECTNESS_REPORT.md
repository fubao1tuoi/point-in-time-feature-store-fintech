# Báo cáo đối chiếu tính đúng giữa local và Google Cloud

Ngày chốt bằng chứng: 02/12/2026.

## 1. Mục tiêu

Báo cáo trả lời câu hỏi: khi cùng dữ liệu, cùng feature definition và cùng model được chạy ở local và
trên Google Cloud, kết quả có giữ nguyên về mặt nghiệp vụ hay không. Việc đối chiếu không chỉ nhìn job
`SUCCESS`, mà kiểm tra lần lượt raw input, Silver, PIT features, temporal split, model và prediction.

## 2. Raw input

Bốn file IEEE-CIS trên local và GCS có cùng kích thước và SHA-256:

| File | Bytes | SHA-256 |
|---|---:|---|
| `train_transaction.csv` | 683.351.067 | `3a5c83ab...6283d642` |
| `train_identity.csv` | 26.529.680 | `b63c725d...603c37c` |
| `test_transaction.csv` | 613.194.934 | `2a8e51f1...0065c011` |
| `test_identity.csv` | 25.797.161 | `3e5978cb...ff1e10b` |

Kết luận: cloud không nhận nhầm file, thiếu file hoặc file bị đổi byte trong quá trình upload.

## 3. Silver dataset

Manifest local và cloud đều ghi 590.540 train rows, 506.691 test rows, tổng 1.097.231 rows;
`TransactionID` null bằng 0, event time null bằng 0; identity match lần lượt là 144.233 và 141.907.

Hai fingerprint XOR thô khác nhau dù dữ liệu nghiệp vụ khớp. Fingerprint hiện dùng
`DuckDB hash(to_json(...))`; hash nhị phân và thứ tự cộng số thực không phải giao kèo portable giữa
các phiên bản/runtime DuckDB. Vì vậy nó phù hợp để phát hiện thay đổi giữa các lần chạy trong cùng
runtime, nhưng không được dùng một mình để kết luận local khác cloud.

## 4. PIT feature values

Đối chiếu partition ngày 13/01/2017 giữa full offline store local và cloud run
`daily_20170114_v1`:

- 4.164 rows và 4.164 `TransactionID` duy nhất ở mỗi bên;
- 12 feature count/recency/max/distinct khớp tuyệt đối;
- 8 feature sum/average chỉ khác vài bit cuối do thứ tự cộng song song;
- sai số lớn nhất là `1,1641532182693481e-10`, nhỏ hơn tolerance `1e-9`;
- mismatch sau khi áp dụng tolerance `1e-9`: 0.

## 5. Training split, model và prediction

| Split | Rows | Fraud rate |
|---|---:|---:|
| Train | 414.542 | 3,52196% |
| Validation | 86.672 | 3,40248% |
| Internal test | 89.326 | 3,48611% |

Model serving là immutable run `models_20261112T035049_3b581318`, SHA-256 model
`a2b4a2f3...829cb1d5`. Metrics được khóa trong published manifest:

- validation ROC-AUC: 0,860614; validation PR-AUC: 0,329254;
- internal-test ROC-AUC: 0,829082; internal-test PR-AUC: 0,254277;
- threshold: 0,9069188734 tại target FPR 1%.

Cloud scoring acceptance `pit-fraud-scoring-f5rq4` so với local trên 4.164 transaction có 0 label
mismatch, score delta lớn nhất khoảng `5,55e-17`, và cùng 77 predicted fraud.

## 6. Edge cases đã chứng minh

- **Future-event invariance:** thêm giao dịch 11:00 không thay đổi 10 PIT features của observation 10:00.
- **Late-event backfill:** `backfill_20170108_20170110_v1` chỉ thay catalog pointer cho 08–09/01;
  partition ngoài khoảng giữ nguyên và run cũ vẫn tồn tại để rollback.
- **Không publish partial:** `pit-publish-contract-smoke-hsv7h` cho kết quả
  `failed_run_visible=false`; consumer chỉ resolve successful run.

## 7. Kết luận

Các contract nghiệp vụ PASS. XOR fingerprint thô khác runtime được ghi nhận là giới hạn kỹ thuật,
không phải data mismatch; quyết định dựa trên row/grain, feature comparison có tolerance, model SHA và
prediction comparison.

## 8. End-to-end acceptance cuối

Workflow execution `70d1eeba-3ef0-4026-b96e-842c9b154a75` chạy thành công cho processing date
15/01/2017. Feature job publish ba ngày 12–14/01; scoring execution `pit-fraud-scoring-gm7vp` tạo
12.666 scores và 253 positive decisions. BigQuery ghi ba quality rows, cả ba đều `PASS` và có
`output_rows = unique_transaction_ids`.

Workflow được chạy lại bằng execution `1e6e330e-7a15-4eb9-b761-4001a064ee02`. Cả feature và scoring
nhận ra immutable run cũ; BigQuery vẫn đúng 12.666 rows thay vì tăng gấp đôi. Đây là bằng chứng
idempotence của toàn chuỗi, không chỉ của từng script riêng lẻ.

## 9. Một kết quả scoring active cho mỗi ngày

Bảng `daily_scores` là bảng lịch sử bất biến nên có thể chứa cả kết quả daily và backfill cho cùng một
ngày. Đây là chủ ý để audit và so sánh các lần chạy, nhưng không phù hợp để ứng dụng đọc trực tiếp vì có
thể trả về nhiều score cho cùng một `TransactionID`.

Serving layer vì vậy có bảng `active_score_partitions`: mỗi `observation_date` chỉ trỏ tới một
`scoring_run_id` đang được sử dụng. View `active_daily_scores` join bảng lịch sử với pointer này, nên
consumer luôn nhận đúng một phiên bản hiện hành trong khi các phiên bản cũ vẫn được giữ lại.

Pointer chỉ được chuyển sau khi đủ quality row cho toàn bộ ngày của run và tất cả đều `PASS`. Acceptance
backfill `fe682f12-6656-4bcf-aa40-5328f42ca39f` đã chuyển ngày 13–14/01/2017 sang
`score_backfill_20170113_20170115_demo_v2`. Hai ngày 12 và 15 vẫn trỏ tới daily runs tương ứng. Kết quả
cuối: 4 active dates, 17.112 rows, 17.112 unique `TransactionID`, duplicate count bằng 0.

