# Project documentation

Thư mục này sẽ chứa tài liệu vận hành và thiết kế được cập nhật trong quá trình triển khai:

- `architecture.md`: kiến trúc và luồng dữ liệu.
- `data_contract.md`: schema, constraints và data-quality rules.
- `data_dictionary.md`: ý nghĩa được công bố của các file, cột và nhóm feature IEEE-CIS.
- `entity_key_decision.md`: phân tích và quyết định surrogate entity key.
- `pit_time_policy.md`: cutoff, current-event và same-timestamp semantics.
- `DE_CUONG_DE_TAI_PIT_FEATURE_STORE.md`: bản nguồn đề cương chi tiết, dễ chỉnh sửa.
- `POINT_IN_TIME_CORRECT_FEATURE_STORE.pdf`: bản PDF đề cương để gửi hoặc nộp.
- `feature_catalog.md`: danh mục và semantics của feature.
- `BAO_CAO_TONG_QUAN_POINT_IN_TIME_FEATURE_STORE.md`: báo cáo tổng quan tiếng Việt về đề tài,
  kiến trúc, công việc đã hoàn thành, kết quả và hạn chế.
- `BAO_CAO_POINT_IN_TIME_FEATURE_STORE_UPDATED.pdf`: bản PDF A4 mới nhất, gồm 9 mục tiêu, kế hoạch
  Google Cloud và phần giải thích lựa chọn/cấu hình CatBoost;
  dùng ngôn ngữ dễ hiểu để đọc, chia sẻ hoặc trình bày.
- `runbook.md`: cách chạy pipeline và xử lý lỗi.
- `SLIDES_POINT_IN_TIME_FEATURE_STORE.md`: nội dung slide trình bày, có thể chỉnh sửa.
- `SLIDES_POINT_IN_TIME_FEATURE_STORE.pdf`: slide PDF 16:9 để báo cáo và demo.
- `GCP_DEPLOYMENT_PLAN.md`: kế hoạch triển khai batch pipeline lên Google Cloud.
- `GCP_WEEK3_1_CLOUD_CONFIGURATION.md`: hướng dẫn thủ công chọn project/region và validate
  cloud config trước khi tạo tài nguyên.
- `GCP_IMPLEMENTATION_LOG.md`: implementation log riêng cho giai đoạn Google Cloud từ Tuần 3.
- `GCP_WEEK3_EXPLAINED.md`: giải thích Tuần 3 theo từng bước, gồm mục đích, lý do, cách kiểm chứng,
  lỗi đã gặp, kết quả và giới hạn; dùng để đọc lại hoặc chuẩn bị trình bày.
- `GCP_WEEK3_6_FULL_DATA_RUNBOOK.md`: hướng dẫn thủ công upload/verify raw IEEE-CIS, chạy
  Bronze–Silver–PIT trên Cloud Run và thu metrics để chốt go/no-go.
- `GCP_CLOUD_PIPELINE_ARCHITECTURE.md` và `.pdf`: sơ đồ kiến trúc cloud có thể theo dõi và trình bày.

Checklist tiến độ cloud nằm tại `../GCP_PROJECT_PROGRESS.md`.

