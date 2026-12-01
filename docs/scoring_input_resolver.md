# Model và feature resolver cho scoring

## Mục tiêu

Scoring job không được tự chọn folder model hoặc feature run mới nhất. Resolver tạo một input plan
chỉ từ hai catalog active:

```text
published/catalog/models/fraud_detection/active.json
published/catalog/transaction_features/v1/partitions.json
```

Điều này bảo đảm inference dùng đúng model đã duyệt và đúng PIT feature partitions đã validation.

## Model resolution

Resolver đọc active model catalog, sau đó đọc PUBLISHED model manifest mà catalog tham chiếu. Hai file
phải khớp:

- model run ID;
- model version;
- active variant;
- thứ tự và tên 55 model features;
- model/preprocessor objects phải nằm bên trong chính immutable model run;
- model và preprocessor phải có trong artifact inventory của manifest.

55 features phải tách đúng thành:

```text
15 raw features
20 PIT features
20 PIT missing indicators
```

Mỗi missing indicator phải tương ứng đúng một PIT feature.

## Feature partition resolution

Mỗi observation date được tra trong partition catalog. Resolver từ chối ngày không có active pointer.
Với ngày tồn tại, nó đọc manifest và kiểm tra:

- state là `PUBLISHED`;
- run ID khớp partition reference;
- feature version khớp model contract;
- có validation evidence;
- row count lớn hơn 0;
- schema có đủ 20 PIT columns model yêu cầu.

Resolver không đọc `STAGING`, `FAILED`, run cũ không được catalog tham chiếu hoặc tự quét folder theo
thời gian cập nhật.

## Output plan

`ScoringResolutionPlan` gồm:

- model catalog generation;
- feature catalog generation;
- active model catalog;
- ba nhóm feature names;
- observation date, feature run ID, data prefix, row count và semantic fingerprint của từng
  partition.

Generation giúp bước publish prediction sau này phát hiện catalog đã đổi trong lúc scoring đang chạy.

## Command

Sau khi image mới chứa command này được build, có thể chạy:

```powershell
resolve-scoring-inputs `
  --bucket pit-feature-store-dev-pit-data-dev `
  --storage-prefix published `
  --observation-date 2017-01-11 `
  --observation-date 2017-01-12 `
  --observation-date 2017-01-13
```

Command chỉ resolve và in plan; chưa tải Parquet hoặc chạy CatBoost inference.

## Bằng chứng hiện tại

Đối chiếu trực tiếp GCS cho ngày 11–13/01/2017:

```text
feature run     = daily_20170114_v1
manifest state  = PUBLISHED
feature version = 1
required PIT    = 20
missing PIT     = 0
```

Chín unit tests của model registry và serving resolver pass; Ruff và `git diff --check` pass.
