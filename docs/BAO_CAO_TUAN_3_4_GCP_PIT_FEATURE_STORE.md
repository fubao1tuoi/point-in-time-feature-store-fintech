# BÁO CÁO TIẾN ĐỘ TUẦN 3 VÀ TUẦN 4

## POINT-IN-TIME CORRECT FEATURE STORE TRÊN GOOGLE CLOUD

**Đề tài:** Point-in-Time Correct Feature Store  
**Use case kiểm chứng:** Tạo historical features cho phát hiện gian lận giao dịch  
**Dữ liệu:** IEEE-CIS Fraud Detection  
**Nền tảng triển khai:** Google Cloud Platform  
**Thời điểm báo cáo:** 27/11/2026

---

## 1. Mục tiêu của giai đoạn Tuần 3–4

Sau hai tuần đầu xây dựng và kiểm thử pipeline trên máy local, mục tiêu của Tuần 3 và Tuần 4 là đưa
phần xử lý PIT feature lên môi trường cloud theo cách có thể vận hành, kiểm chứng và chạy lại an toàn.

Hai câu hỏi chính cần trả lời là:

1. Pipeline hiện có có thể đóng gói và chạy ổn định trên Google Cloud hay không?
2. Khi chạy daily hoặc backfill, dữ liệu mới có thể được công bố an toàn mà không làm hỏng phiên bản
   đang được sử dụng hay không?

Kết quả cuối giai đoạn là một pipeline batch trên GCP có thể:

- chạy theo một ngày xử lý cụ thể;
- mỗi daily run tính lại ba ngày gần nhất để hấp thụ dữ liệu đến muộn;
- chỉ dùng lịch sử trước thời điểm observation khi tạo feature;
- không tạo dữ liệu trùng khi cùng một run được gọi lại;
- backfill một khoảng ngày cụ thể;
- rollback về phiên bản trước mà không phải tính lại dữ liệu;
- được điều phối bởi Cloud Scheduler, Google Workflows và Cloud Run Jobs.

## 2. Kiến trúc triển khai

```text
GitHub
  ↓
Cloud Build ──→ Artifact Registry
                    ↓
Cloud Scheduler ──→ Google Workflows ──→ Cloud Run Job
                                               ↓
                                      Cloud Storage bucket
                                               ↓
                                 immutable runs + manifests + catalog
```

Vai trò của từng thành phần:

| Thành phần | Vai trò trong project |
| --- | --- |
| GitHub | Lưu source code và gắn code với Git commit SHA |
| Cloud Build | Đóng gói code, Python và thư viện thành Docker image |
| Artifact Registry | Lưu image bất biến theo digest SHA-256 |
| Cloud Run Jobs | Chạy batch PIT features; chỉ dùng tài nguyên trong thời gian job chạy |
| Google Workflows | Nhận tham số daily/backfill, gọi job, chờ kết quả và truyền lỗi |
| Cloud Scheduler | Kích hoạt Workflow theo lịch |
| Cloud Storage | Lưu raw, Bronze, Silver, feature runs, manifests và catalog |
| Terraform | Khai báo và đồng bộ hạ tầng cloud bằng code |
| Cloud Logging | Lưu log build, workflow và job để kiểm tra hoặc xử lý lỗi |

Project sử dụng batch architecture. Không có server chạy liên tục. Cloud Run chỉ cấp CPU/RAM khi có
execution và tự dừng sau khi hoàn thành.

**Batch architecture** nghĩa là dữ liệu được gom thành từng đợt rồi xử lý theo lịch, thay vì xử lý
từng giao dịch ngay khi nó vừa phát sinh. Trong project này, một batch có thể là ba ngày observation
gần nhất. Khi tới lịch, Cloud Run Job được khởi động, đọc batch, tính feature, kiểm tra và ghi kết quả;
sau đó job kết thúc và CPU/RAM được giải phóng. Cách này phù hợp với dữ liệu IEEE-CIS tĩnh và mục tiêu
xây historical feature pipeline. Nếu hệ thống cần chặn fraud trong vài giây sau giao dịch, khi đó cần
thêm streaming hoặc online serving, không còn là batch-only architecture.

### 2.1. Cách đọc kiến trúc

Kiến trúc được chia thành bốn lớp dễ hiểu:

1. **Lớp code:** GitHub lưu source code; Git commit SHA xác định chính xác phiên bản code.
2. **Lớp đóng gói:** Cloud Build tạo Docker image; Artifact Registry lưu image theo digest.
3. **Lớp điều phối và tính toán:** Scheduler tạo trigger, Workflow quyết định cách chạy, Cloud Run
   thực hiện phép tính.
4. **Lớp dữ liệu:** Cloud Storage lưu dữ liệu nguồn, kết quả từng run và metadata chọn version active.

Việc tách lớp giúp xác định lỗi rõ hơn. Build lỗi được tìm trong Cloud Build; điều phối lỗi được tìm
trong Workflow; tính toán lỗi được tìm trong Cloud Run logs; dữ liệu publish sai được kiểm tra ở GCS
manifest và catalog.

### 2.2. Luồng pipeline end-to-end hiện tại

Pipeline hiện tại có hai loại luồng cần phân biệt:

1. **Luồng khởi tạo toàn bộ dữ liệu:** dùng khi tạo môi trường lần đầu hoặc cần xây lại toàn bộ dữ
   liệu từ bốn file IEEE-CIS. Luồng này đi từ Raw đến Bronze, Silver và full PIT feature table.
2. **Luồng vận hành hằng ngày:** dùng sau khi Silver đã tồn tại. Mỗi lần chạy chỉ tính lại các ngày
   cần thiết, kiểm tra kết quả và cập nhật catalog. Đây là luồng được Scheduler và Workflow điều phối.

Việc tách hai luồng tránh phải đọc và xử lý lại hơn một triệu giao dịch từ đầu mỗi ngày. Full pipeline
được dùng để tạo nền hoặc phục hồi hệ thống; daily pipeline chỉ cập nhật phần dữ liệu mới hoặc có khả
năng đến muộn.

#### 2.2.1. Luồng khởi tạo full-data

Luồng khởi tạo được thực hiện theo thứ tự sau:

```text
Raw CSV
  → Bronze ingestion
  → Silver transformation
  → Full PIT feature computation
  → Offline feature table
```

**Bước 1 — Raw inputs:** bốn file `train_transaction.csv`, `train_identity.csv`,
`test_transaction.csv` và `test_identity.csv` được upload lên Cloud Storage. Kích thước và SHA-256
của từng object trên cloud được so với checksum manifest ở local. Việc này xác nhận dữ liệu đầu vào
không bị thiếu hoặc thay đổi trong quá trình upload.

**Bước 2 — Bronze ingestion:** pipeline đọc nguyên dữ liệu nguồn và bổ sung metadata như ingestion
run ID, source file, source checksum, thời điểm ingest và số thứ tự dòng nguồn. Bronze không cố gắng
thay đổi ý nghĩa dữ liệu. Mục tiêu của lớp này là giữ một bản có thể truy ngược: nếu một dòng Silver
có vấn đề, có thể xác định nó đến từ file nào và lần ingest nào.

**Bước 3 — Silver transformation:** transaction và identity được chuẩn hóa kiểu dữ liệu, kiểm tra
duplicate `TransactionID`, left join để không làm mất transaction thiếu identity, tạo `event_time` từ
synthetic epoch cộng `TransactionDT`, sau đó tạo primary entity `card1 + addr1` và secondary entity
`card1`. Kết quả được ghi thành Parquet partition theo tháng. Silver là nguồn chuẩn dùng chung cho
mọi lần tính feature phía sau.

**Bước 4 — Full PIT feature computation:** mỗi transaction trở thành một observation tại
`prediction_time = event_time`. Pipeline tính 10 feature cho primary entity và 10 feature cho
secondary entity. Mỗi feature chỉ được phép đọc transaction có tuple `(event_time, TransactionID)`
nhỏ hơn tuple của observation hiện tại. Vì vậy transaction tương lai không thể đi vào lịch sử của
observation đang xét.

**Bước 5 — Materialization:** kết quả được ghi thành Parquet partition theo `observation_date`.
Pipeline xử lý lần lượt từng ngày để giới hạn RAM, nhưng khi tính một ngày vẫn đọc đủ lịch sử trước
ngày đó theo cửa sổ feature. Full run tạo nền 365 partition và 1.097.231 dòng để daily pipeline sử
dụng và kiểm chứng.

#### 2.2.2. Cách daily execution được kích hoạt

Trong vận hành, Scheduler không trực tiếp tính feature. Chuỗi gọi dịch vụ là:

```text
Cloud Scheduler
  → Google Workflows
  → Cloud Run Job pit-features-incremental
  → Cloud Storage
```

Cloud Scheduler chỉ gửi yêu cầu theo lịch. Google Workflows nhận JSON runtime arguments, xác định
chế độ `daily` hoặc `backfill`, xây dựng danh sách command arguments và gọi Cloud Run Job. Workflow
chờ Cloud Run execution hoàn thành rồi mới trả trạng thái thành công hoặc thất bại. Nhờ vậy người vận
hành có thể nhìn Workflow để biết trạng thái toàn luồng và nhìn Cloud Run logs để xem chi tiết bước
tính toán.

##### Cách đọc sơ đồ Workflow trên Google Cloud Console

Sơ đồ Workflow trên Console biểu diễn các node điều phối, không phải các bước tính feature bên trong
DuckDB. Một node màu xanh nghĩa là bước đó đã chạy thành công; node đang chạy hoặc thất bại sẽ có
trạng thái tương ứng trong execution detail. Luồng được đọc từ `START` xuống `FINISH` như sau:

```text
START
  → init
  → choose_mode
      ├── daily      → daily_setup ───────────────┐
      ├── backfill   → backfill_setup             │
      │                 → validate_backfill       │
      │                    ├── hợp lệ → build_backfill_args
      │                    └── thiếu ngày → invalid_backfill
      └── mode khác → unsupported_mode
                                                   ↓
                                                run_job
                                                   ↓
                                                 finish
                                                   ↓
                                                 FINISH
```

**Node `init`: chuẩn hóa input của execution.** Workflow nhận một JSON object tên `args`, sau đó tạo
các biến dùng chung:

- `mode`: mặc định là `daily` nếu người gọi không truyền;
- `processing_date`: ngày xử lý; nếu không truyền thì lấy ngày UTC hiện tại;
- `requested_by`: người hoặc dịch vụ yêu cầu chạy;
- `reason`: lý do chạy để ghi vào catalog;
- `feature_version`: hiện tại cố định là version 1.

Ví dụ input thủ công:

```json
{
  "mode": "daily",
  "processing_date": "2017-01-14",
  "requested_by": "baophung0401@gmail.com",
  "reason": "manual daily demo"
}
```

Scheduler thường chỉ truyền `mode = daily`; khi đó Workflow dùng ngày UTC tại thời điểm chạy. Việc
đặt default giúp cùng một workflow phục vụ cả lịch tự động và thao tác demo có chỉ định ngày.

**Node `choose_mode`: chọn nhánh xử lý.** Đây là switch kiểm tra giá trị `mode`:

- `daily` chuyển đến `daily_setup`;
- `backfill` chuyển đến `backfill_setup`;
- giá trị khác chuyển đến `unsupported_mode` và execution thất bại với message rõ ràng.

Nhờ node này, cùng một Workflow điều phối được hai nhu cầu mà không cần tạo hai Cloud Run Job khác
nhau. Phần compute vẫn dùng cùng image và cùng code feature, chỉ khác phạm vi ngày.

##### Nhánh daily

**Node `daily_setup`** tạo run ID và danh sách arguments cho Cloud Run Job. Với
`processing_date = 2017-01-14`, Workflow tạo:

```text
run_id       = daily_20170114_v1
mode         = daily
rolling_days = 3
```

Sau đó nó truyền cho container các thông tin cần thiết:

- ngày xử lý và số ngày rolling;
- run ID, reason và requested_by;
- feature version;
- đường dẫn Silver source;
- bucket, publish prefix và mount root;
- hai feature registry primary/secondary;
- DuckDB memory limit 20 GB.

Việc xây arguments ở Workflow giúp Cloud Run Job giữ một cấu hình triển khai ổn định. Mỗi execution
chỉ override arguments, không cần sửa hoặc deploy lại Job để thay ngày xử lý.

Sau `daily_setup`, luồng đi thẳng tới `run_job`.

##### Nhánh backfill

**Node `backfill_setup`** lấy `start_date` và `end_date` từ input. Không có default cho hai giá trị
này vì backfill phải được người vận hành chỉ định rõ khoảng cần sửa.

**Node `validate_backfill`** kiểm tra cả hai mốc có tồn tại hay không:

- nếu có đủ, chuyển đến `build_backfill_args`;
- nếu thiếu một trong hai, chuyển đến `invalid_backfill` và raise lỗi
  `backfill requires start_date and end_date`.

Ví dụ input hợp lệ:

```json
{
  "mode": "backfill",
  "start_date": "2017-01-10",
  "end_date": "2017-01-12",
  "requested_by": "baophung0401@gmail.com",
  "reason": "late source correction"
}
```

Khoảng này có dạng `[start_date, end_date)`, vì vậy xử lý ngày 10 và 11/01 nhưng không xử lý ngày
12/01.

**Node `build_backfill_args`** tạo run ID mặc định:

```text
backfill_20170110_20170112_v1
```

Nếu input có `run_id` riêng thì Workflow dùng giá trị đó. Sau đó node tạo arguments tương tự daily
nhưng thay `processing_date/rolling_days` bằng `start_date/end_date`, rồi chuyển đến `run_job`.

Workflow chỉ kiểm tra hai mốc được cung cấp. Kiểm tra sâu hơn như định dạng ISO date, `start_date <
end_date`, dữ liệu có tồn tại và partition output có đúng phạm vi hay không được thực hiện trong code
Cloud Run. Việc validation ở hai lớp giúp Workflow từ chối input thiếu rất sớm, còn Job vẫn tự bảo vệ
khi được gọi từ một nguồn khác.

##### Các nhánh lỗi trước khi gọi compute

**Node `unsupported_mode`** dừng execution nếu nhận một mode ngoài `daily` và `backfill`. Ví dụ
`mode = full` không được workflow daily này hỗ trợ; full-data bootstrap sử dụng job/runbook riêng.

**Node `invalid_backfill`** dừng execution khi thiếu `start_date` hoặc `end_date`. Hai nhánh này không
gọi Cloud Run, vì vậy không tốn CPU/RAM để chạy một yêu cầu chắc chắn sai.

##### Node `run_job`: gọi và chờ Cloud Run Job

`run_job` gọi Google Cloud Run Jobs API với resource:

```text
pit-features-incremental
```

Workflow override arguments của container `pipeline`, giữ `taskCount = 1` và timeout tối đa 6 giờ.
Lời gọi là một long-running operation: Workflow không coi việc gửi request thành công là pipeline đã
xong, mà tiếp tục chờ Cloud Run task kết thúc.

Trong sơ đồ Console, `run_job` có thể hiển thị cấu trúc `try/retry`. Retry chỉ áp dụng cho lỗi tạm thời
của lời gọi API theo `http.default_retry_predicate`, ví dụ lỗi dịch vụ 5xx hoặc gián đoạn ngắn. Chính
sách hiện tại:

```text
max retries   : 2
initial delay : 10 giây
max delay     : 60 giây
multiplier    : 2
```

Retry API khác với chạy lại một feature run đã thất bại do dữ liệu. Các lỗi logic như invalid date,
duplicate TransactionID hoặc validation Parquet không được che giấu bằng retry vô hạn; Cloud Run trả
lỗi và Workflow chuyển sang Failed. Nếu request được gửi trùng sau khi run đã publish, idempotency ở
publish layer trả `ALREADY_PUBLISHED`.

##### Node `finish`: trả kết quả điều phối

Khi Cloud Run hoàn thành thành công, `finish` trả về:

- `mode` đã chạy;
- `run_id` được tạo;
- metadata của Cloud Run execution.

Do đó một Workflow execution chỉ được xem là `SUCCEEDED` khi Cloud Run Job mà nó gọi cũng đã kết
thúc thành công. Tuy nhiên để xác nhận dữ liệu thực sự usable, người vận hành vẫn kiểm tra thêm
`PUBLISHED.json` và catalog; đây là bằng chứng publish ở lớp dữ liệu, không chỉ là trạng thái điều
phối.

##### Ba luồng vận hành nhìn từ Workflow

| Luồng | Cách kích hoạt | Nhánh Workflow | Kết quả mong đợi |
| --- | --- | --- | --- |
| Daily tự động | Scheduler gọi theo lịch UTC | `init → choose_mode → daily_setup → run_job → finish` | Ba ngày gần nhất được validate và cập nhật catalog |
| Daily thủ công | Người dùng bấm Execute và nhập `processing_date` | Giống daily tự động | Dùng để demo hoặc chạy một ngày lịch sử xác định |
| Backfill | Người dùng nhập `start_date/end_date` | `init → choose_mode → backfill_setup → validate_backfill → build_backfill_args → run_job → finish` | Chỉ các ngày yêu cầu được chuyển sang run backfill mới |

Rollback hiện không nằm trong `pit-daily-pipeline`. Rollback là thao tác vận hành có chủ đích, cần
chỉ rõ target run, partition dates và expected catalog generation. Tách rollback khỏi daily Workflow
giảm nguy cơ một trigger lịch hoặc input nhầm tự động chuyển dữ liệu active về phiên bản cũ.

Ví dụ khi `processing_date = 2017-01-14`, chế độ daily tự tạo khoảng:

```text
[2017-01-11 00:00 UTC, 2017-01-14 00:00 UTC)
```

Ba partition output là ngày 11, 12 và 13/01. Ngày 14 là cận trên không bao gồm. Cửa sổ ba ngày chồng
lấn với lần chạy trước nhằm hấp thụ dữ liệu đến muộn: nếu file của ngày 12 được bổ sung sau lần chạy
trước, lần chạy ngày 14 vẫn tính lại ngày 12 thay vì bỏ sót dữ liệu.

#### 2.2.3. Tiếp nhận tham số và tạo run bất biến

Mỗi execution có `run_id` xác định từ chế độ, ngày xử lý và feature version. Ví dụ:

```text
daily_20170114_v1
backfill_20170110_20170112_v1
```

Trước khi tính toán, pipeline tạo `STAGING.json` trong thư mục riêng của run. Trạng thái STAGING cho
biết run đã bắt đầu nhưng chưa được người dùng downstream nhìn thấy. Thư mục run là immutable: nếu
run ID đã tồn tại thì pipeline không xóa hoặc ghi đè dữ liệu cũ.

Khi cùng một daily request được gửi lại, pipeline kiểm tra catalog. Nếu toàn bộ partition đã trỏ tới
đúng run ID, nó trả `ALREADY_PUBLISHED` thay vì tính lại. Đây là tính idempotent: retry cùng một yêu
cầu không tạo thêm bản dữ liệu hoặc làm thay đổi kết quả đã công bố.

#### 2.2.4. Đọc Silver và tính hai entity views

Cloud Run mount bucket vào `/app/data` và đọc Silver Parquet bằng DuckDB. Pipeline validate hai file
feature registry trước khi chạy, bao gồm cấu trúc YAML, feature version, entity key, cửa sổ thời gian,
tên output và sự tương thích giữa primary/secondary registry.

Sau đó pipeline tính tuần tự:

- `card_addr_*` theo primary entity `card1 + addr1`;
- `card_*` theo secondary entity `card1`.

Tính tuần tự giúp giảm peak memory so với giữ hai kết quả lớn đồng thời. Intermediate data được ghi
ra Parquet tạm, sau đó ghép lại theo `TransactionID`. Với entity bị thiếu, feature tương ứng được để
null hoặc giá trị mặc định theo hợp đồng feature; cờ missing phía training dataset giúp model phân
biệt “giá trị thật bằng 0” với “không đủ thông tin để tính”.

PIT cutoff dùng thứ tự `(event_time, TransactionID)`. Nếu hai giao dịch có cùng `event_time`, giao
dịch có `TransactionID` nhỏ hơn được xem là đứng trước. Quy tắc này tạo thứ tự xác định, giúp cùng một
input luôn sinh cùng một output và tránh việc các row cùng timestamp nhìn thấy nhau một cách không
ổn định.

#### 2.2.5. Ghi staging và validation trước publish

Feature không được ghi trực tiếp vào vị trí đang active. Pipeline ghi vào vùng staging rồi thực hiện
các kiểm tra sau:

1. **Dữ liệu không rỗng:** khoảng xử lý phải sinh ít nhất một observation.
2. **Đúng grain:** `COUNT(*)` phải bằng `COUNT(DISTINCT TransactionID)`. Mỗi giao dịch chỉ có đúng
   một dòng feature; nếu một ID xuất hiện hai lần, pipeline dừng.
3. **Đúng partition:** danh sách `observation_date` thực tế phải giống hoàn toàn danh sách ngày yêu
   cầu. Thiếu hoặc thừa một ngày đều làm run thất bại.
4. **Đối chiếu trước và sau khi ghi Parquet:** row count, số partition, ngày nhỏ nhất, ngày lớn nhất
   phải giữ nguyên sau khi đọc lại file vừa ghi.
5. **Đúng feature version:** không được có row mang version khác version đang publish.
6. **Đủ schema:** toàn bộ cột feature khai báo trong primary và secondary registry phải xuất hiện
   trong output.
7. **File inventory:** mỗi file được ghi lại đường dẫn, kích thước và SHA-256 để phát hiện file thiếu
   hoặc bị thay đổi.
8. **Semantic fingerprint:** tạo dấu vân tay cho nội dung logic của dataset, bổ sung cho checksum ở
   mức file vật lý.

Kết quả validation được đóng thành `RunValidation`, gồm row count, unique key count, schema, file
inventory và semantic fingerprint. `PUBLISHED.json` bắt buộc phải chứa validation evidence; một run
không có bằng chứng này không hợp lệ để publish.

Future-event invariance không được chạy lại trên toàn bộ dataset trong mỗi daily job vì chi phí lớn.
Nó được kiểm tra bằng unit/integration tests trước khi image được build. Runtime validation tập trung
vào input range, schema, uniqueness, partition, file output và publish contract; tất cả execution dùng
đúng image digest đã vượt qua test PIT correctness.

#### 2.2.6. Publish run và cập nhật catalog

Sau khi validation pass, pipeline tạo `PUBLISHED.json`. Tuy nhiên downstream không tự quét mọi thư
mục có PUBLISHED manifest. Nó chỉ đọc partition được catalog trỏ tới. Catalog có dạng logic:

```text
2017-01-11 → daily_20170114_v1
2017-01-12 → daily_20170114_v1
2017-01-13 → daily_20170114_v1
```

Trước khi cập nhật, pipeline đọc `generation` hiện tại của catalog. Khi ghi, GCS chỉ chấp nhận nếu
generation vẫn bằng giá trị đã đọc. Nếu hai job cùng chạy, job ghi sau với generation cũ sẽ bị từ
chối thay vì ghi đè catalog mới. Đây là optimistic concurrency control.

Chỉ sau khi catalog cập nhật thành công, run mới trở thành active. Các run trước vẫn được giữ nguyên,
nhờ đó có thể truy vết dữ liệu đã dùng hoặc rollback mà không phải tính lại feature.

#### 2.2.7. Xử lý khi execution thất bại

Nếu lỗi xảy ra ở bước tính feature, validation hoặc catalog update, pipeline cố gắng tạo
`FAILED.json` chứa loại lỗi và message. Catalog không chuyển sang run lỗi nên downstream tiếp tục
dùng partition active trước đó.

Luồng thất bại được cô lập như sau:

```text
STAGING run
  → compute/validation lỗi
  → FAILED manifest
  → catalog giữ nguyên
  → dữ liệu active cũ tiếp tục được sử dụng
```

Cloud Run execution chuyển sang Failed; Workflow nhận lỗi từ Job và cũng chuyển sang Failed. Người
vận hành xem Workflow để biết bước điều phối thất bại, Cloud Run logs để tìm stack trace và GCS
manifest để biết run nào đã dừng ở STAGING hoặc FAILED.

#### 2.2.8. Backfill và rollback trong cùng publish contract

Backfill dùng cùng pipeline tính toán và validation nhưng nhận khoảng `[start_date, end_date)`. Nó tạo
run mới và chỉ thay catalog pointer của các ngày nằm trong khoảng yêu cầu. Không cần xóa partition cũ
trước khi chạy; xóa trước sẽ tạo khoảng trống nếu backfill thất bại.

Rollback không tính feature. Nó kiểm tra target run đã có PUBLISHED manifest hợp lệ, sau đó chuyển
pointer của các ngày được chọn về data prefix của target run. Rollback cũng dùng expected catalog
generation để không ghi đè thay đổi đồng thời. Vì dữ liệu cũ immutable và vẫn còn trong bucket,
rollback chỉ là một thay đổi metadata nhỏ, nhanh hơn và an toàn hơn chạy lại toàn bộ feature.

#### 2.2.9. Output và bằng chứng vận hành

Sau một execution thành công, hệ thống có bốn nhóm output:

| Output | Nội dung và mục đích |
| --- | --- |
| Parquet partitions | 20 PIT features cho từng transaction và observation date |
| Run manifests | Trạng thái STAGING, PUBLISHED hoặc FAILED cùng validation evidence |
| Partition catalog | Xác định version active của từng ngày để downstream đọc đúng dữ liệu |
| Cloud logs/executions | Thời gian chạy, step, row count, lỗi và service account thực thi |

Do đó, “pipeline chạy thành công” không chỉ có nghĩa Cloud Run trả exit code 0. Một run hoàn chỉnh phải
có output Parquet hợp lệ, PUBLISHED manifest có bằng chứng validation, catalog đã trỏ đúng partition
và Workflow/Cloud Run execution đều ở trạng thái thành công.

## 3. Công việc Tuần 3 — Xây cloud foundation

### 3.1. Chuẩn hóa cloud configuration

Project GCP được tạo với thông tin chính:

```text
Project ID : pit-feature-store-dev
Region     : asia-southeast1
Timezone   : UTC
```

**Configuration** là tập hợp thông số cho biết pipeline chạy ở đâu và dùng tài nguyên nào. Ngoài ba
giá trị trên, configuration còn gồm tên bucket, Artifact Registry repository, service account, feature
version và các đường dẫn dữ liệu trong container như `/app/data/raw`, `/app/data/silver` và
`/app/data/published`. Code xử lý có thể giống nhau giữa local và cloud, nhưng configuration phải phù
hợp với từng môi trường.

Configuration được validate trước khi tạo tài nguyên hoặc chạy pipeline để tránh ba nhóm lỗi:

1. **Dùng nhầm project:** một tài khoản có thể truy cập nhiều GCP project. Nếu project ID sai, bucket,
   image hoặc Cloud Run Job có thể được tạo ở project khác và gây khó tìm dữ liệu hoặc phát sinh phí.
2. **Khác region:** nếu bucket ở Singapore nhưng compute ở Mỹ, dữ liệu phải đi xa hơn, tăng độ trễ,
   khó quản lý và có thể phát sinh phí truyền dữ liệu. Project thống nhất `asia-southeast1`.
3. **Sai đường dẫn:** máy local dùng Windows path như `D:\...`, còn Cloud Run chạy Linux và dùng
   `/app/data`. Validate sớm giúp pipeline dừng với lỗi rõ ràng thay vì chạy đến giữa mới báo thiếu file.

**Compute** là tài nguyên thực hiện tính toán, ví dụ Cloud Build khi xây image và Cloud Run khi chạy
pipeline. Compute thường là phần phát sinh chi phí chính. Vì vậy budget alert được tạo trước compute,
với các ngưỡng cảnh báo chi phí qua email. Budget alert không tự động dừng mọi dịch vụ nhưng giúp phát
hiện sớm mức sử dụng bất thường.

Bucket và Scheduler cũng được thiết kế thận trọng. Bucket bị chặn public access, bật versioning và
soft delete để giảm nguy cơ lộ hoặc mất dữ liệu. Scheduler mặc định `PAUSED` trong giai đoạn kiểm thử,
tránh tự động tạo Cloud Run executions khi chưa có daily source thật.

### 3.2. Đóng gói pipeline bằng Docker

Pipeline Python/DuckDB được đóng gói thành Linux Docker image. **Docker image** là một gói cố định
gồm source code, Python runtime, DuckDB và các thư viện cần thiết. Cloud Run không đọc từng file code
trực tiếp từ GitHub; nó tải image từ Artifact Registry rồi chạy command nằm trong image.

Cách này giải quyết vấn đề “chạy được trên máy local nhưng lỗi trên cloud” do khác phiên bản Python
hoặc thư viện. Cùng một image có thể chạy local bằng Docker, được kiểm tra trong Cloud Build và được
Cloud Run sử dụng trên GCP.

Image chạy bằng non-root user `10001:10001`. Non-root nghĩa là process trong container không có quyền
quản trị cao nhất, giúp giảm tác động nếu code hoặc dependency gặp lỗ hổng. Image còn được gắn với Git
commit SHA và immutable digest để truy ngược chính xác code đã tạo ra dữ liệu.

Container được kiểm tra bằng future-event invariance demo:

```text
Observation lúc 10:00
Thêm event tương lai lúc 11:00
So sánh 10 PIT features
Kết quả: PASS — features của observation 10:00 không thay đổi
```

### 3.3. Cloud Storage và Artifact Registry

Bucket dữ liệu:

```text
gs://pit-feature-store-dev-pit-data-dev
```

Các chính sách chính:

- location `ASIA-SOUTHEAST1`;
- Uniform Bucket-Level Access;
- Public Access Prevention;
- object versioning;
- soft delete 7 ngày;
- lifecycle xóa noncurrent version và dữ liệu tạm sau thời gian quy định.

Giải thích các chính sách:

- **Uniform Bucket-Level Access:** quyền được quản lý nhất quán ở bucket/IAM, không phân tán bằng ACL
  riêng trên từng object.
- **Public Access Prevention:** ngăn bucket hoặc object vô tình được public ra Internet.
- **Object versioning:** khi object bị ghi lại, phiên bản cũ vẫn được giữ để có khả năng khôi phục.
- **Soft delete 7 ngày:** object bị xóa vẫn còn thời gian phục hồi trước khi bị xóa vĩnh viễn.
- **Lifecycle:** tự dọn staging, temporary và old versions sau thời gian quy định để kiểm soát chi phí.

Artifact Registry repository lưu Docker image theo immutable digest. Image dùng cho Tuần 4:

```text
sha256:684a25af46a82e0abff90a5445005406adaacf22a8e9157627de694ff46dc5bf
```

Artifact Registry có thể hiểu như kho lưu “gói chương trình đã build”. Tag có thể được đặt lại, nhưng
digest SHA-256 đại diện cho đúng nội dung image. Cloud Run được pin theo digest để lần chạy sau không
vô tình sử dụng code khác.

### 3.4. Service accounts và least privilege

Các identity được tách theo nhiệm vụ:

| Service account | Nhiệm vụ |
| --- | --- |
| `pit-builder-dev` | Build và push image |
| `pit-runner-dev` | Chạy Cloud Run Job, đọc/ghi bucket |
| `pit-workflow-dev` | Gọi incremental job và theo dõi operation |
| `pit-scheduler-dev` | Gọi Workflow theo lịch |

**Service account** là danh tính dành cho chương trình, tương tự một tài khoản kỹ thuật nhưng không
phải tài khoản cá nhân. Cloud Run dùng `pit-runner-dev` để đọc/ghi dữ liệu thay vì dùng credential của
người phát triển.

Việc tách identity giúp giới hạn quyền theo đúng nhiệm vụ. Builder có thể push image nhưng không cần
quyền sửa dữ liệu; Scheduler chỉ cần quyền gọi Workflow; Workflow chỉ cần quyền execute và theo dõi
incremental job. Nguyên tắc này gọi là **least privilege**: chỉ cấp quyền tối thiểu cần thiết. Nếu một
thành phần gặp sự cố, phạm vi ảnh hưởng sẽ nhỏ hơn so với việc mọi thành phần cùng dùng quyền Owner.

### 3.5. Infrastructure as Code bằng Terraform

**Infrastructure as Code** nghĩa là hạ tầng được mô tả bằng file code thay vì chỉ bấm tạo thủ công
trên Console. Terraform quản lý APIs, bucket, Artifact Registry, service accounts, IAM, Cloud Run
Jobs, Workflow và Scheduler.

Terraform có một **state** để ghi nhận tài nguyên nào trong code tương ứng với tài nguyên nào trên
GCP. Các tài nguyên tạo thủ công trước đó được import vào state thay vì tạo lại. Remote state được lưu
trong bucket riêng có versioning để nhiều lần chạy Terraform cùng dùng một nguồn trạng thái.

`terraform validate` kiểm tra cú pháp và quan hệ cấu hình. `terraform plan` so sánh trạng thái mong
muốn với hạ tầng thật và cho biết tài nguyên nào sẽ tạo, sửa hoặc xóa trước khi apply. Đây là hàng rào
an toàn quan trọng vì có thể phát hiện thao tác destroy ngoài ý muốn trước khi nó xảy ra.

Kết quả kiểm tra sau cùng:

```text
terraform validate : PASS
terraform plan     : No changes
exit code          : 0
```

Điều này cho thấy Terraform configuration, remote state và hạ tầng thật đang đồng bộ, hay nói cách
khác là không có **configuration drift** tại thời điểm kiểm tra.

### 3.6. Chạy full-data trên Cloud Run

Bốn raw files IEEE-CIS được upload lên bucket và đối chiếu size/SHA-256 với local manifest. Bronze,
Silver và PIT full-data được chạy trên Cloud Run.

Việc đối chiếu **SHA-256** nhằm chắc chắn file trên cloud có đúng nội dung với file local. Chỉ so tên
hoặc dung lượng là chưa đủ vì file có thể bị thay đổi nhưng vẫn có cùng tên. Nếu một byte thay đổi,
checksum SHA-256 gần như chắc chắn thay đổi theo.

Các lớp dữ liệu có vai trò khác nhau:

- **Raw:** bốn file CSV gốc được giữ nguyên làm nguồn đối chiếu.
- **Bronze:** dữ liệu nguồn kèm metadata ingest như run ID, source file, checksum và thời gian ingest.
- **Silver:** dữ liệu đã chuẩn hóa kiểu, xử lý duplicate có kiểm soát, join transaction/identity, tạo
  `event_time` và entity IDs.
- **PIT feature table:** các historical features tại từng `prediction_time`, bảo đảm không dùng event
  xảy ra sau observation.

Full PIT run ban đầu gặp giới hạn RAM. Pipeline được sửa để tính và ghi theo từng observation date
thay vì giữ toàn bộ feature table trong bộ nhớ. Kết quả sau tối ưu:

Partition theo ngày nghĩa là pipeline xử lý một ngày observation, ghi Parquet, giải phóng
intermediate state rồi mới sang ngày tiếp theo. Nó vẫn có thể đọc history trước ngày đó để tính PIT
feature; partition chỉ giới hạn output và lượng dữ liệu phải giữ trong RAM cùng lúc.

| Chỉ số | Kết quả |
| --- | ---: |
| Tổng rows | 1.097.231 |
| Unique TransactionID | 1.097.231 |
| Daily partitions | 365 |
| PIT features | 20 |
| Thời gian full run | khoảng 2 giờ 40 phút |
| Cloud Run cấu hình | 8 CPU, 32 GiB RAM |
| DuckDB memory limit | 20 GB |

Kết luận Tuần 3: Cloud Run phù hợp với daily processing và backfill có phạm vi. Full historical
backfill chạy được nhưng không nên chạy lại hằng ngày.

Full run 2 giờ 40 phút được dùng để tạo nền dữ liệu ban đầu hoặc phục hồi toàn bộ lịch sử. Daily run
chỉ xử lý ba observation dates nên thực tế hoàn thành trong khoảng hai phút ở acceptance test. Việc
tách hai chế độ giúp cân bằng giữa khả năng tái tạo toàn bộ dữ liệu và chi phí vận hành hằng ngày.

## 4. Công việc Tuần 4 — Daily pipeline và backfill an toàn

### 4.1. Cloud-safe publish contract

Cloud-safe publish contract là quy tắc bảo đảm dữ liệu mới chỉ được đưa vào sử dụng sau khi pipeline
đã tính xong và kiểm tra thành công. Nếu pipeline lỗi giữa chừng, hệ thống vẫn tiếp tục dùng phiên bản
cũ thay vì đọc dữ liệu mới chưa hoàn chỉnh.

#### Vấn đề nếu ghi đè trực tiếp

Giả sử feature ngày 08/01 đang được sử dụng. Khi cần backfill ngày này, một cách không an toàn là xóa
file cũ rồi ghi file mới vào đúng vị trí đó. Nếu job lỗi sau khi chỉ ghi được một phần, dữ liệu cũ đã
mất còn dữ liệu mới chưa đủ. Model có thể không tìm thấy feature hoặc đọc một tập dữ liệu nửa cũ nửa
mới.

Project sử dụng cách an toàn hơn:

```text
Giữ nguyên dữ liệu đang active
→ ghi kết quả mới vào một run riêng
→ kiểm tra kết quả mới
→ chỉ khi tất cả kiểm tra pass mới chuyển sang run mới
```

#### Ba thành phần cần nhớ

**1. Immutable run — dữ liệu của từng lần chạy**

Mỗi lần pipeline chạy có một `run_id` và thư mục riêng, ví dụ:

```text
daily_20170111_v1
backfill_20170108_20170110_v1
```

Immutable nghĩa là run đã được công bố sẽ không bị sửa đè. Nếu cần thay đổi dữ liệu, pipeline tạo run
mới và vẫn giữ run cũ. Nhờ vậy có thể so sánh, audit và rollback.

**2. Manifest — trạng thái của run**

Trong mỗi run có các file JSON mô tả trạng thái:

- `STAGING.json`: run đang xử lý, chưa được sử dụng;
- `PUBLISHED.json`: run đã tính và kiểm tra thành công, đủ điều kiện sử dụng;
- `FAILED.json`: run thất bại, không được đưa vào sử dụng.

Chỉ nhìn thấy folder hoặc file Parquet chưa chứng minh run đã hoàn chỉnh. `PUBLISHED.json` mới là bằng
chứng pipeline đã hoàn thành validation.

**3. Catalog — bảng chỉ dẫn dữ liệu đang active**

Catalog ánh xạ từng ngày tới run hiện đang được sử dụng:

```text
2017-01-08 → daily_20170111_v1
2017-01-09 → daily_20170112_v1
```

Model hoặc consumer đọc catalog, không tự chọn folder có tên mới nhất. Một folder mới có thể thuộc
run đang chạy dở hoặc đã thất bại.

#### Cấu trúc lưu trên GCS

```text
published/datasets/transaction_features/v1/runs/<run_id>/
  data/v1/observation_date=YYYY-MM-DD/
  manifests/STAGING.json
  manifests/PUBLISHED.json hoặc FAILED.json

published/catalog/transaction_features/v1/partitions.json
```

#### Luồng khi một run thành công

```text
1. Tạo run mới và STAGING.json
2. Tính feature, ghi Parquet vào run mới
3. Kiểm tra schema, row count, TransactionID và checksum
4. Tạo PUBLISHED.json
5. Cập nhật catalog để ngày cần xử lý trỏ tới run mới
```

Trong bốn bước đầu, catalog chưa đổi nên consumer vẫn đọc bản cũ. Run mới chỉ trở thành active ở bước
cuối cùng.

Các kiểm tra chính gồm:

- schema có đủ cột và đúng kiểu dữ liệu;
- row count hợp lý và không bị mất partition;
- mỗi `TransactionID` chỉ có một feature row;
- file Parquet đọc được và checksum khớp;
- kết quả gồm đúng các observation dates được yêu cầu.

#### Luồng khi run thất bại

Nếu job lỗi hoặc validation không pass, pipeline tạo `FAILED.json` và không cập nhật catalog:

```text
Run mới: FAILED
Catalog: không đổi
Consumer: tiếp tục đọc run cũ
```

Run lỗi vẫn được giữ để xem log và điều tra, nhưng không visible với consumer.

#### Ngăn hai pipeline ghi đè nhau

Mỗi phiên bản của catalog trên GCS có một số `generation`. Pipeline đọc catalog ở một generation cụ
thể và chỉ được cập nhật nếu generation đó chưa thay đổi.

Ví dụ pipeline A và B cùng đọc generation 100. A cập nhật trước, làm catalog chuyển thành generation
101. Khi B cố ghi với điều kiện catalog vẫn là 100, GCS từ chối. Nhờ vậy một process hoàn thành muộn
không thể ghi đè kết quả mới hơn. Cơ chế này được gọi là generation precondition.

#### Ví dụ backfill và rollback đã kiểm thử

Trước backfill:

```text
08/01 → daily_20170111_v1
09/01 → daily_20170111_v1
```

Sau khi run `backfill_20170108_20170110_v1` tính xong và pass validation, catalog mới chuyển sang:

```text
08/01 → backfill_20170108_20170110_v1
09/01 → backfill_20170108_20170110_v1
```

Khi rollback, catalog được chuyển lại về `daily_20170111_v1`. Dữ liệu backfill vẫn còn nguyên trên GCS
để audit; chỉ có pointer active thay đổi.

Như vậy, cloud-safe publish contract giúp failed run không làm hỏng active data, đồng thời cho phép
backfill và rollback mà không cần xóa dữ liệu cũ trước.

### 4.2. Daily rolling three-day window

Khi Workflow chạy cho ngày `D`, pipeline xử lý observations trong khoảng:

```text
[D - 3 ngày, D)
```

Ví dụ:

| Processing date | Observation dates được tính |
| --- | --- |
| 10/01/2017 | 07, 08, 09/01 |
| 11/01/2017 | 08, 09, 10/01 |
| 12/01/2017 | 09, 10, 11/01 |

Window chồng lặp giúp hấp thụ dữ liệu đến muộn trong ba ngày gần nhất. Ba ngày chỉ giới hạn output;
PIT computation vẫn đọc đủ lịch sử cần thiết trước từng observation.

Ví dụ giao dịch ngày 09/01 đến muộn vào ngày 11/01. Run ngày 10/01 có thể chưa nhìn thấy giao dịch
này, nhưng run ngày 12/01 vẫn tính lại ngày 09/01 nên dữ liệu đến muộn được đưa vào phiên bản mới.
Sau validation, catalog ngày 09/01 mới chuyển sang run mới. Đổi lại, một phần dữ liệu bị tính lại để
giảm nguy cơ bỏ sót late-arriving data.

Điểm quan trọng là “ba ngày” không có nghĩa feature chỉ nhìn lại ba ngày. Ví dụ feature count 7 ngày
vẫn đọc lịch sử trước observation theo window 7 ngày; chỉ các observation dates cần materialize mới
bị giới hạn trong ba ngày.

### 4.3. Idempotency

**Idempotency** nghĩa là cùng một yêu cầu được gửi lại nhiều lần nhưng kết quả cuối không bị nhân đôi
hoặc thay đổi sai. Điều này cần thiết vì Scheduler, Workflow hoặc người vận hành có thể retry sau lỗi
mạng dù lần chạy trước thực tế đã hoàn thành.

Daily `run_id` được xác định từ processing date và feature version, ví dụ:

```text
daily_20170110_v1
```

Khi gọi lại cùng run và catalog vẫn trỏ tới run đó, pipeline trả `ALREADY_PUBLISHED`, không tính lại
feature và không tạo duplicate.

Nếu một run cũ được gọi lại sau khi catalog đã chuyển sang version mới hơn, immutable precondition sẽ
không cho run cũ giành lại pointer. Hành vi này bảo vệ thứ tự version thay vì coi mọi rerun đều an toàn.

### 4.4. Manual backfill

**Backfill** là chạy lại dữ liệu của một khoảng thời gian trong quá khứ, thường do file đến muộn,
logic feature được sửa hoặc một partition bị thiếu. Backfill nhận khoảng `[start_date, end_date)` cùng
reason và requested_by. Dấu ngoặc `)` nghĩa là end date không được tính vào phạm vi; cách viết này
tránh nhập nhằng ở mốc 00:00.

Pipeline tạo immutable run mới, validate rồi chỉ thay pointers của các ngày được yêu cầu. `reason` và
`requested_by` giúp audit vì sao dữ liệu lịch sử thay đổi và ai yêu cầu thay đổi đó.

Ví dụ đã kiểm thử:

```text
start_date = 2017-01-08
end_date   = 2017-01-10
affected   = 08 và 09/01
```

Không có bước xóa active partitions trước compute. Do đó nếu backfill fail, phiên bản cũ vẫn dùng
được.

Đây là khác biệt giữa **safe replacement** và delete-first. Delete-first tạo khoảng thời gian consumer
không có dữ liệu nếu compute mới lỗi. Safe replacement giữ bản cũ active cho đến giây phút bản mới đã
pass toàn bộ kiểm tra.

### 4.5. Rollback

**Rollback** là đưa dữ liệu active về một version đã publish trước đó. Rollback không tính lại feature
và không copy lại Parquet; nó đổi partition pointers về run cũ. Vì dữ liệu các run là immutable, run
cũ vẫn nguyên vẹn và có thể active trở lại nhanh chóng.

Rollback dùng expected catalog generation để tránh ghi đè cập nhật mới của process khác. Output
backfill vẫn được giữ lại để audit, điều tra hoặc chuyển lại nếu cần. Trong acceptance test, rollback
hai ngày chỉ mất thời gian tạo một Cloud Run execution nhỏ và cập nhật catalog, không phải lặp lại
phần compute 7.785 rows.

### 4.6. Workflows và Scheduler

**Cloud Scheduler** tương đương một đồng hồ hẹn giờ trên cloud. Đến lịch cron, nó gửi HTTP request tới
Workflows Executions API. Scheduler không tự tính feature.

**Google Workflows** là lớp điều phối. Nó đọc input, xác định mode, xây arguments, gọi Cloud Run Job,
chờ long-running operation và trả trạng thái thành công hoặc thất bại. Nhờ vậy logic lịch chạy được
tách khỏi logic tính toán trong Python.

**Cloud Run Job** là nơi thực sự sử dụng CPU/RAM để đọc Silver và tạo PIT feature partitions. Job kết
thúc sau khi xử lý xong; nó không lắng nghe request liên tục như web server.

Workflow nhận hai mode:

- `daily`: processing date và rolling window ba ngày;
- `backfill`: start date, end date, reason và requested_by.

Scheduler chạy cron `30 0 * * *` theo UTC. Do IEEE-CIS là dataset lịch sử, Scheduler hiện được giữ ở
trạng thái `PAUSED`. Nó chỉ được resume tạm thời trong acceptance test rồi pause lại.

Cron `30 0 * * *` có nghĩa chạy lúc 00:30 UTC mỗi ngày. Dùng UTC giúp ranh giới ngày không thay đổi do
múi giờ địa phương hoặc daylight saving. Khi có daily source thật, Workflow có thể dùng ngày hiện tại
theo UTC; trong acceptance với IEEE-CIS, processing date lịch sử được truyền rõ ràng.

## 5. Kết quả kiểm thử trên Google Cloud

Acceptance test là bước chạy hệ thống thật sau khi code và hạ tầng đã được tạo. Unit test chứng minh
từng hàm hoạt động trong môi trường kiểm thử; acceptance test chứng minh các dịch vụ GCP có thể kết
nối với nhau, IAM đủ quyền và dữ liệu thật được publish đúng.

| Kiểm thử | Kết quả |
| --- | --- |
| Local quality gate | 114 tests passed; Ruff và diff check passed |
| GCS publish smoke | PASS; failed run không visible |
| Daily 10/01 | 11.502 rows; ngày 07–09 |
| Idempotent rerun | `ALREADY_PUBLISHED` |
| Rolling overlap 11/01 | 11.692 rows; ngày 08–10 |
| Backfill 08–09 | 7.785 rows |
| Rollback | pointers 08–09 quay về `daily_20170111_v1` |
| Scheduler acceptance 12/01 | 11.351 rows; Workflow `SUCCEEDED` |
| Terraform drift check | `No changes`, exit code 0 |

Ý nghĩa của các kết quả:

- **114 tests passed:** các contract ở mức code, gồm PIT edge cases, publish conflict và range logic,
  đều không phát hiện regression tại thời điểm build.
- **GCS publish smoke:** một run được cố ý đánh dấu failed không thể được consumer resolve; chỉ run có
  `PUBLISHED` manifest được catalog chọn.
- **Daily và rolling overlap:** pipeline tạo đúng ba observation dates, đồng thời chỉ thay pointers
  của các ngày bị chồng lặp.
- **Idempotent rerun:** retry cùng run không tạo một bộ Parquet mới và không nhân đôi row.
- **Backfill/rollback:** dữ liệu lịch sử có thể thay thế rồi quay về bản trước mà không delete-first.
- **Scheduler acceptance:** chuỗi nhiều dịch vụ `Scheduler → Workflow → Cloud Run → GCS` chạy thành
  công, không chỉ từng dịch vụ riêng lẻ.
- **Terraform no changes:** hạ tầng sau kiểm thử vẫn khớp configuration, không để lại drift ngoài ý
  muốn.

Row count giữa các daily run khác nhau là bình thường vì số giao dịch trong mỗi nhóm ba ngày không
giống nhau. Điều cần kiểm tra là row count khớp observations trong phạm vi, TransactionID không trùng,
partition dates đúng và manifest/catalog cùng tham chiếu một run hợp lệ.

Một số execution dùng làm bằng chứng:

```text
GCS smoke       : pit-publish-contract-smoke-hsv7h
Daily đầu tiên  : pit-features-incremental-n5wkt
Rollback        : pit-feature-rollback-smoke-4hkns
Scheduler flow  : d0758d74-1262-4778-a4fa-2ba18ce7a96b
```

## 6. Các lỗi thực tế và cách khắc phục

### 6.1. Cloud Run vượt giới hạn RAM

Nguyên nhân là tính full feature table trong một lần. Cách sửa là materialize theo ngày, giải phóng
intermediate state sau từng partition và giới hạn DuckDB memory ở 20 GB.

### 6.2. Workflows service agent chưa tồn tại

API đã bật nhưng Google-managed identity chưa được sinh. Service identity được tạo qua Service Usage
API và có `roles/workflows.serviceAgent`.

### 6.3. Workflow YAML parse error

Biểu thức `raise` có dấu hai chấm nhưng chưa được quote. Template được sửa để toàn bộ expression nằm
trong single quotes.

### 6.4. Workflow thiếu quyền theo dõi Cloud Run operation

`roles/run.developer` trên job cho phép execute với overrides nhưng không đủ để đọc project-level
operation. Workflow được thêm `roles/run.viewer`, cung cấp `run.operations.get`.

### 6.5. Run cũ không được phép chiếm lại catalog

Sau rolling overlap, run `daily_20170110_v1` không còn sở hữu toàn bộ ngày 07–09. Khi Scheduler thử
chạy lại run cũ, immutable precondition trả 412. Đây là failure an toàn: run cũ không thể ghi đè
pointers của run mới hơn. Acceptance Scheduler sau đó dùng một processing date chưa chạy.

## 7. Giá trị đạt được

Giai đoạn Tuần 3–4 không chỉ chứng minh code có thể chạy trên cloud. Kết quả quan trọng hơn là pipeline
có quy tắc vận hành rõ ràng:

- code chạy có version và truy ngược được về Git SHA/image digest;
- dữ liệu chỉ visible sau validation;
- failed run không làm hỏng active dataset;
- daily rerun không tạo duplicate;
- backfill có phạm vi và có lý do/người yêu cầu;
- rollback nhanh vì chỉ đổi metadata pointer;
- hạ tầng có thể tái tạo và kiểm tra drift bằng Terraform;
- execution có log và ID để audit.

## 8. Giới hạn hiện tại

- IEEE-CIS là dữ liệu tĩnh, chưa có upstream source gửi file mới mỗi ngày.
- Scheduler đang paused để không chạy vào ngày hiện tại không có dữ liệu.
- Publish contract mới được áp dụng đầy đủ cho PIT feature table; Bronze và Silver vẫn dùng layout
  Tuần 3.
- Daily scoring, BigQuery serving và monitoring dashboard chưa thuộc phạm vi Tuần 4.
- Cloud Run phù hợp quy mô hiện tại; nếu dữ liệu tăng lớn cần đánh giá BigQuery SQL, Dataflow hoặc
  Dataproc.

## 9. Kế hoạch tiếp theo

Sau khi PIT feature pipeline đã chạy daily, backfill và rollback trên cloud, giai đoạn tiếp theo là đưa
model vào luồng để tạo dự báo và lưu kết quả ở dạng dễ truy vấn. Kiến trúc dự kiến:

```text
Silver transactions + active PIT features
                    ↓
             Scoring dataset
                    ↓
          Approved CatBoost model
                    ↓
          Fraud probability/label
                    ↓
          BigQuery + dashboard
```

### 9.1. Tạo BigQuery dataset

BigQuery là kho dữ liệu phân tích cho phép truy vấn bằng SQL. Trong project này, BigQuery không thay
thế GCS offline feature store. GCS tiếp tục lưu Parquet, immutable runs, manifests và model artifacts;
BigQuery lưu các bảng nhỏ, có cấu trúc rõ để theo dõi pipeline và trình bày kết quả.

Dataset dự kiến là `pit_feature_store_ops`, cùng location với dữ liệu cloud. Các bảng chính:

| Bảng | Nội dung |
| --- | --- |
| `pipeline_runs` | run ID, mode, thời gian, trạng thái, row count và version |
| `data_quality_summary` | kết quả schema, uniqueness, missing rate và freshness checks |
| `daily_predictions` | xác suất fraud và predicted label của từng giao dịch |
| `model_evaluations` | ROC-AUC, PR-AUC, Recall@FPR, Precision@K theo model version |

Ví dụ các cột quan trọng của `daily_predictions`:

```text
TransactionID
prediction_time
fraud_probability
predicted_label
model_version
feature_version
feature_run_id
scoring_run_id
scored_at_utc
```

Nhờ lưu cả model version và feature run ID, mỗi prediction có thể truy ngược về đúng model và dữ liệu
đã tạo ra nó.

### 9.2. Đưa model đã được duyệt lên cloud

**Trạng thái hiện tại: đã hoàn thành model registry và active catalog.** Model
`raw_plus_pit_mvp` v1 đã được publish thành immutable run
`models_20261112T035049_3b581318`. Active catalog lưu model/preprocessor objects, 55 feature names,
feature version 1 và threshold `0.9069188733809237`. Model được tải ngược từ GCS và SHA-256 khớp
manifest, vì vậy scoring có thể resolve một artifact đã được kiểm chứng thay vì dùng file local.

Project đã có CatBoost model và preprocessing artifacts được xây ở giai đoạn local. Bước đầu không
cần train lại model mỗi ngày. Model đã được đánh giá sẽ được đóng gói và upload lên GCS theo version:

```text
models/fraud_catboost/v1/
  model.cbm
  preprocessing.json
  feature_contract.json
  model_manifest.json
  evaluation.json
```

`model_manifest.json` lưu model version, training data fingerprint, feature version, Git commit và
metrics. Scoring job chỉ dùng model có trạng thái approved, tránh việc một file model mới chưa kiểm
tra được đưa thẳng vào dự báo.

### 9.3. Xây scoring dataset đúng với model contract

**Phần resolver và scoring engine của bước này đã hoàn thành.** Trước khi tạo scoring dataset, code đọc active model
catalog và feature partition catalog để tạo `ScoringResolutionPlan`. Plan chỉ được tạo khi:

- active model catalog trỏ tới PUBLISHED model manifest cùng run/version/variant;
- feature contract tách đúng thành 15 raw, 20 PIT và 20 missing indicators;
- mỗi observation date có active partition reference;
- feature manifest là PUBLISHED, đúng version model yêu cầu và có validation evidence;
- output schema của partition chứa đủ 20 PIT columns.

Resolver cũng giữ model catalog generation và feature catalog generation. Đây là snapshot metadata
cho scoring run: nếu catalog đổi trong khi scoring đang chạy, bước publish prediction sau này có thể
phát hiện input không còn là version đã resolve lúc bắt đầu.

Kiểm tra thật trên GCS cho các ngày 11–13/01/2017 cho thấy cả ba partition thuộc
`daily_20170114_v1`, state PUBLISHED, feature version 1 và không thiếu PIT column. Phần còn lại của
task 9.3 tiếp tục đọc Silver raw columns, đọc đúng data prefix trong plan, join theo `TransactionID`
và áp dụng preprocessor để tạo ma trận 55 cột cho CatBoost.

Model MVP đã được train bằng 55 input features:

```text
15 raw features
20 PIT features
20 missing indicators
---------------------
55 model features
```

PIT feature table không tự chứa toàn bộ 55 cột. Scoring job phải kết hợp:

```text
Silver transactions
+ active PIT partitions đọc qua catalog
→ chọn 15 raw features
→ lấy 20 PIT features
→ tạo 20 cờ báo thiếu
→ áp dụng preprocessing đã fit trên training period
```

Feature names, thứ tự cột, kiểu dữ liệu, giá trị điền thiếu và category mapping phải khớp
`feature_contract.json`. Nếu contract không khớp, scoring job phải fail trước khi gọi model thay vì
âm thầm dự báo sai.

Phần đã triển khai hoạt động cụ thể như sau. Trước tiên, chương trình kiểm tra PIT partition không có
`TransactionID` trùng. Sau khi join, số row phải bằng số PIT observations và thời gian của row Silver
phải khớp thời gian của feature row. Sau đó chương trình dùng đúng preprocessing đã học từ training
period, tuyệt đối không tính lại median hay danh sách category trên batch đang dự báo.

Đối với 20 PIT columns, cờ báo thiếu được tạo **trước khi** điền giá trị thay thế. Ví dụ một entity chưa
có giao dịch trước đó thì `card_amount_avg_24h` có thể null: cột feature được điền bằng median từ train,
nhưng `card_amount_avg_24h__missing = 1` vẫn báo cho model biết giá trị ban đầu không tồn tại. Cách này
vừa tránh null khiến model lỗi, vừa không làm mất thông tin “chưa có lịch sử”.

CatBoost nhận đúng 55 cột theo thứ tự trong active model catalog và trả xác suất gian lận. Mỗi score
phải hữu hạn, nằm trong `[0, 1]` và số score phải bằng số input rows. Threshold validation
`0.9069188733809237` được áp dụng để tạo `predicted_label`; scoring không tự chọn lại threshold.

Kết quả được ghi thành `predictions.parquet` và `scoring_manifest.json`. Prediction giữ lineage gồm
model run/version, feature run/version và scoring run ID. Manifest giữ catalog generations, row count,
số dự báo positive và SHA-256 của model, preprocessing, training manifest và output, nhờ đó có thể
biết chính xác một prediction được tạo từ bộ artifact nào. Output không chứa `isFraud`, vì label thật
không tồn tại tại thời điểm dự báo.

Unit tests đã chứng minh happy path, phát hiện Silver/PIT time mismatch, từ chối PIT fill contract sai
và từ chối xác suất ngoài `[0, 1]`. Acceptance bằng CatBoost thật trên active partition ngày
13/01/2017 cũng đã pass: 4.164 transaction tạo đúng 4.164 prediction duy nhất, trong đó 77 prediction
vượt threshold `0.9069188733809237`. Model SHA-256 khi score khớp approved model manifest. Bước còn
lại trước khi chạy cloud là đóng gói training preprocessing manifest vào immutable model release,
rồi khai báo Cloud Run scoring job.

Phần chuẩn bị cloud sau đó cũng đã hoàn thành. Serving release v2 đã đóng gói thêm training dataset
manifest để job cloud có thể lấy đúng 20 PIT fill values đã học từ train. Active model catalog hiện
trỏ tới model, preprocessor và training manifest trong cùng một PUBLISHED release bất biến; training
run gốc vẫn được giữ riêng để truy vết.

Terraform đã khai báo `pit-fraud-scoring` dùng 4 CPU, 16 GiB RAM, timeout một giờ và cùng private GCS
mount. Plan được kiểm tra là `1 add, 0 change, 0 destroy`. Job chưa được apply với image cũ vì image đó
chưa chứa scoring code; bước vận hành kế tiếp là commit code, build image bằng Git SHA mới, cập nhật
image digest rồi mới apply và chạy acceptance trên Cloud Run.

Deployment sau đó đã hoàn thành bằng image gắn Git commit `b28ff989...` và immutable digest
`sha256:628cf0d3...`. Terraform tạo Cloud Run Job `pit-fraud-scoring` mà không destroy tài nguyên nào.
Execution `pit-fraud-scoring-f5rq4` chạy thành công cho ngày 13/01/2017: 4.164 transaction tạo 4.164
prediction duy nhất, trong đó 77 prediction vượt threshold. Output gồm Parquet và scoring manifest
được lưu trong vùng `published/predictions/.../score_20170113_cloud_b28ff98/` trên GCS.

Khi so sánh từng `TransactionID` giữa local và cloud, không có predicted label nào khác nhau; chênh
lệch score lớn nhất chỉ khoảng `5,55 × 10^-17`, tức sai số biểu diễn số thực. Kết quả này xác nhận image
cloud đang dùng đúng model, preprocessing, PIT feature order và decision threshold như local.

### 9.7. Đưa kết quả scoring vào BigQuery

Dataset `pit_feature_store_ops` đã được tạo tại cùng region `asia-southeast1` với bucket. BigQuery là
lớp phục vụ truy vấn: GCS tiếp tục giữ Parquet và manifest làm nguồn audit bất biến, còn BigQuery giúp
lọc theo ngày, tìm transaction rủi ro cao và tổng hợp kết quả nhanh khi demo.

Ba bảng được sử dụng là `daily_scores`, `scoring_runs` và `quality_summary`. Các bảng được partition
theo ngày để query một ngày không phải scan toàn bộ lịch sử, đồng thời cluster theo các cột thường lọc
như predicted label, model version và scoring run ID. Runtime service account chỉ có quyền ghi dữ liệu
trong dataset và chạy BigQuery job.

Acceptance ngày 13/01/2017 đã được load thành công: 4.164 rows, 4.164 transaction duy nhất, 77 cảnh
báo gian lận, không có score null và toàn bộ score nằm trong `[0, 1]`. Quality record trả `PASS`.
Serving tables không lưu card, email, address hoặc device; chúng chỉ lưu ID giao dịch, thời gian,
xác suất, quyết định và lineage cần cho audit. Query demo được lưu trong `docs/sql/demo_daily_scores.sql`.

### 9.8. Theo dõi vận hành và cảnh báo

Cloud Monitoring dashboard đã tổng hợp trạng thái Cloud Run Jobs: số execution thành công/thất bại,
job đang chạy, thời gian container tính phí, mức sử dụng RAM P99, số lần task attempt/retry và lỗi thiếu
partition. Row count và freshness nằm trong BigQuery `quality_summary`, vì đây là bằng chứng dữ liệu
chính xác theo từng scoring run chứ không chỉ là metric hạ tầng.

Hệ thống có bốn cảnh báo: job ghi ERROR, resolver thiếu partition, container hết RAM và RAM P99 vượt
90% liên tục năm phút. Alert được nối với email của project owner. Log mặc định được giữ 30 ngày; hiện
chưa loại log vì volume dev nhỏ và các log này còn cần cho demo/audit.

### 9.4. Tạo Cloud Run scoring job

Một Cloud Run Job riêng sẽ thực hiện dự báo cho batch mới:

```text
Đọc active PIT features qua catalog
→ join với Silver
→ tạo 55 model inputs
→ tải approved model version
→ chạy predict_proba
→ kiểm tra row count/uniqueness/range xác suất
→ ghi prediction output
→ append kết quả vào BigQuery
```

Các quality checks tối thiểu:

- mỗi `TransactionID` chỉ có một prediction;
- số prediction bằng số observations được yêu cầu;
- `fraud_probability` nằm trong khoảng 0 đến 1;
- không thiếu model/feature version;
- không ghi trùng cùng `scoring_run_id`;
- failed scoring run không publish partial result.

### 9.5. Nối scoring vào Workflow

Workflow daily sẽ được mở rộng:

```text
Incremental PIT feature job
→ feature validation và catalog publish thành công
→ scoring job
→ ghi daily_predictions
→ ghi pipeline run summary
```

Scoring chỉ chạy sau khi feature publish thành công. Nếu PIT job fail, Workflow không được chạy model
trên dữ liệu thiếu. Scoring job nhận rõ `processing_date`, `feature_version`, `model_version` và
`scoring_run_id` để bảo đảm tái lập.

### 9.6. Phân biệt scoring hằng ngày và retraining

Daily scoring dùng model đã được duyệt để tạo prediction cho batch mới. Nó không train model lại mỗi
ngày. Retraining cần được tách thành workflow riêng vì:

- fraud label thường xuất hiện muộn sau chargeback;
- train model tốn nhiều tài nguyên hơn predict;
- thay model liên tục làm kết quả khó so sánh;
- model mới phải được đánh giá và phê duyệt trước khi phục vụ.

Retraining chỉ nên chạy khi có đủ label mới, theo lịch tuần/tháng hoặc khi monitoring phát hiện drift
và performance giảm. Khi cần kiểm chứng cloud training, một Cloud Run training job có thể đọc
historical features, chia temporal 70/15/15, fit preprocessing trên training period, train CatBoost,
đánh giá test rồi xuất một model version mới.

### 9.7. Đánh giá model với delayed labels

Khi dự báo giao dịch mới, `isFraud` chưa có nên pipeline chỉ lưu probability và predicted label. Khi
chargeback label xuất hiện sau này, prediction được join với label theo `TransactionID` để tính:

- ROC-AUC;
- PR-AUC;
- Recall tại một mức FPR;
- Precision@K;
- số lượng và tỷ lệ giao dịch được cảnh báo.

Label tuyệt đối không tham gia tạo PIT features hoặc model input tại prediction time, vì như vậy sẽ
gây target leakage.

### 9.8. Monitoring, dashboard và hoàn thiện demo

Sau khi scoring hoạt động, giai đoạn cuối gồm:

1. tạo dashboard cho pipeline success/failure, runtime, rows, freshness, memory và retry;
2. tạo alert cho Workflow/Job failure, missing partition và OOM;
3. tạo BigQuery queries hiển thị top giao dịch có fraud probability cao;
4. so sánh prediction và metrics giữa local/cloud;
5. demo failed-run isolation, future invariance, late-event backfill và daily scoring;
6. tổng hợp chi phí, giới hạn và hoàn thiện báo cáo cuối.

## 10. Kết luận

Tuần 3 đã hoàn thiện cloud foundation và chứng minh full-data pipeline chạy được trên Cloud Run sau
tối ưu bộ nhớ. Tuần 4 đã chuyển từ một job chạy đơn lẻ thành daily/backfill PIT pipeline có publish
contract, idempotency, rollback, Workflows và Scheduler.

Kết quả acceptance cho thấy chuỗi `Scheduler → Workflow → Cloud Run → GCS catalog` hoạt động
end-to-end và hạ tầng không còn drift. Pipeline hiện sẵn sàng để mở rộng sang monitoring, serving và
demo hoàn chỉnh ở giai đoạn tiếp theo.

## 11. Kịch bản demo

Phần demo gồm hai nhóm: kiểm tra trực tiếp bằng Terminal và theo dõi tài nguyên trên Google Cloud
Console.

### 11.1. Terminal — Kiểm tra account và project

**Lệnh:**

```powershell
gcloud auth list --filter=status:ACTIVE --format="value(account)"
gcloud config get-value project
```

**Ý nghĩa:** Xác nhận đúng account và project trước mọi thao tác cloud, tránh chạy nhầm môi trường.
Project của demo là `pit-feature-store-dev`.

**Chỉ ra:** email đúng và Project ID đúng.

### 11.2. Terminal — Chứng minh Terraform không drift

**Lệnh:**

```powershell
cd "D:\AITC VinUni\Fintech project\infra\terraform"
terraform validate
terraform plan -var-file="dev.auto.tfvars" -detailed-exitcode
$LASTEXITCODE
```

**Ý nghĩa:** Terraform là bản mô tả hạ tầng mong muốn. `No changes` và exit code `0` cho thấy hạ tầng
thật đang khớp với code, không có thay đổi thủ công bị bỏ sót.

**Chỉ ra:** `No changes` và `0`.

### 11.3. Terminal — Xem active catalog

**Lệnh:**

```powershell
$bucketName = "pit-feature-store-dev-pit-data-dev"
$catalogUri = "gs://$bucketName/published/catalog/transaction_features/v1/partitions.json"
$catalog = gcloud storage cat $catalogUri | ConvertFrom-Json

$catalog.partitions.PSObject.Properties |
  Sort-Object Name |
  Select-Object Name, @{Name="RunId"; Expression={$_.Value.run_id}} |
  Format-Table -AutoSize
```

**Ý nghĩa:** Mỗi observation date chỉ tới một run active. Consumer đọc catalog thay vì tự chọn folder
mới nhất. Publish và rollback vì vậy chỉ đổi pointer có kiểm soát.

**Chỉ ra:** các ngày khác nhau có thể trỏ tới các run khác nhau.

### 11.4. Terminal — Xem immutable run

**Lệnh:**

```powershell
gcloud storage ls --recursive `
  "gs://$bucketName/published/datasets/transaction_features/v1/runs/daily_20170112_v1/**"
```

**Ý nghĩa:** Một run có Parquet theo observation date và manifest trạng thái. Catalog chỉ trỏ tới run
sau khi có `PUBLISHED.json`. Run chỉ có `STAGING` hoặc `FAILED` không visible với consumer.

**Chỉ ra:** `STAGING.json`, `PUBLISHED.json` và ba partition ngày 09–11.

### 11.5. Terminal — Demo idempotency

Chạy đoạn REST ở mục A6 của `HUONG_DAN_DEMO_GCP_PIT_FEATURE_STORE.md` với ngày `2017-01-12`.

Gọi lại processing date đã publish để kiểm tra trường hợp Scheduler gửi trùng request. Pipeline phải
không tính lại và không tạo duplicate.

**Kết quả cần chỉ:**

```text
status = ALREADY_PUBLISHED
run_id = daily_20170112_v1
```

`ALREADY_PUBLISHED` chứng minh rerun được nhận diện và kết thúc an toàn.

### 11.6. Console — Artifact Registry

**Mở:** `Artifact Registry → pit-feature-store → pipeline`.

**Ý nghĩa:** Image chứa code và dependencies. Cloud Run dùng digest `sha256:684a25...`, nên image đã
chạy không bị thay đổi nếu tag được dùng lại. Image được build từ Git commit `b6ef8ae1...`.

**Chỉ ra:** image digest và thời điểm publish.

### 11.7. Console — Cloud Scheduler

**Mở:** `Cloud Scheduler → pit-daily-trigger`.

**Ý nghĩa:** Scheduler có lịch 00:30 UTC và target là Workflows API. Trạng thái hiện tại là `PAUSED`
vì IEEE-CIS không có dữ liệu ngày hiện tại. Khi có upstream daily thật, historical override được bỏ
và Scheduler có thể resume.

**Chỉ ra:** schedule, timezone và trạng thái. Không bấm Resume.

### 11.8. Console — Workflow execution

**Mở:** `Workflows → pit-daily-pipeline → Executions`, chọn
`d0758d74-1262-4778-a4fa-2ba18ce7a96b`.

**Ý nghĩa:** Workflow nhận mode daily và processing date, tạo arguments rồi gọi Cloud Run. Workflow
chờ job hoàn thành và trả `SUCCEEDED`; nếu job fail, Workflow cũng fail.

**Chỉ ra:** input ngày `2017-01-12`, state `SUCCEEDED`, start/end time và Cloud Run execution.

### 11.9. Console — Cloud Run execution và log

**Mở:** `Cloud Run → Jobs → pit-features-incremental → Executions → Logs`.

**Ý nghĩa:** Cloud Run xử lý lần lượt ba partition 09, 10 và 11/01. Sau compute là validate và
publish. Run tạo 11.351 rows trong khoảng gần hai phút.

**Chỉ ra:** `[partition 1/3]`, `[partition 2/3]`, `[partition 3/3]` và JSON `PUBLISHED`.

### 11.10. Console — Cloud Storage và rollback evidence

**Mở:** bucket `pit-feature-store-dev-pit-data-dev → published`.

**Ý nghĩa:** Dữ liệu mỗi run được giữ bất biến trong `runs/<run_id>`. Catalog quyết định partition
active. Backfill output ngày 08–09 vẫn còn, nhưng catalog đã rollback hai ngày này về
`daily_20170111_v1`. Rollback không xóa bằng chứng và không phải tính lại feature.

**Chỉ ra:** run folders, manifests, Parquet, `partitions.json` và run backfill
`backfill_20170108_20170110_v1`.

### 11.11. Checklist sau demo

- [ ] Scheduler vẫn `PAUSED`.
- [ ] Không có temporary smoke/rollback job đang tồn tại.
- [ ] Không xóa catalog hoặc immutable run prefixes.
- [ ] Không hiển thị access token hay credential trên màn hình.
