# Terraform foundation — dev

Thư mục này khai báo các tài nguyên GCP đã được tạo và kiểm chứng thủ công trong tuần 3. Mục
tiêu đầu tiên là **import**, không tạo lại tài nguyên đang tồn tại.

## Nguyên tắc an toàn

- Không commit `terraform.tfstate`, plan file, `backend.dev.hcl` hoặc `dev.auto.tfvars`.
- Không dùng `google_project_iam_policy`; IAM resources đều là non-authoritative member để
  tránh ghi đè quyền ngoài Terraform.
- Data bucket có `force_destroy = false`, `deletion_policy = PREVENT` và `prevent_destroy`.
- Artifact Registry, service accounts và Cloud Run job cũng được bảo vệ khỏi destroy.
- API resources dùng `disable_on_destroy = false` và `deletion_policy = ABANDON`.
- Không tạo service-account key.
- Không chạy `terraform apply` nếu plan chứa `destroy` hoặc `replace`.

## State bucket bootstrap

Terraform backend phải dùng bucket riêng, không dùng chung data bucket. Tạo một lần bằng CLI:

```powershell
$tfStateBucket = "gs://pit-feature-store-dev-tfstate"

gcloud storage buckets create $tfStateBucket `
  --project="pit-feature-store-dev" `
  --location="asia-southeast1" `
  --default-storage-class="STANDARD" `
  --uniform-bucket-level-access `
  --public-access-prevention

gcloud storage buckets update $tfStateBucket --versioning
```

Bucket backend là bootstrap dependency nên chưa được quản lý bởi cùng state mà nó lưu.

## Chuẩn bị local files

Từ project root:

```powershell
Copy-Item infra/terraform/backend.dev.hcl.example infra/terraform/backend.dev.hcl
Copy-Item infra/terraform/terraform.tfvars.example infra/terraform/dev.auto.tfvars
```

Hai file đích đã nằm trong `.gitignore`.

Terraform Google provider dùng Application Default Credentials (ADC), tách với phiên đăng nhập
CLI thông thường. Thiết lập một lần trên máy phát triển:

```powershell
gcloud auth application-default login
gcloud auth application-default set-quota-project "pit-feature-store-dev"
```

ADC được lưu ngoài repository; không tạo hoặc commit service-account JSON key.

## Khởi tạo backend và provider

```powershell
cd "D:\AITC VinUni\Fintech project\infra\terraform"
terraform init -reconfigure -backend-config="backend.dev.hcl"
terraform fmt -check -recursive
terraform validate
```

## Import tài nguyên hiện có

Script có thể chạy lại: resource đã tồn tại trong state sẽ được bỏ qua.

```powershell
& ".\scripts\import_existing.ps1"
```

Import chỉ ghi mapping vào Terraform state; nó không sửa cấu hình GCP.

## Kiểm tra drift

```powershell
terraform plan -var-file="dev.auto.tfvars" -out="dev.tfplan"
terraform show "dev.tfplan"
```

Kết quả lý tưởng sau khi code khớp resource thật:

```text
No changes. Your infrastructure matches the configuration.
```

Nếu chỉ có thay đổi metadata an toàn như label, phải review riêng. Nếu có `-/+`, `destroy`,
thay bucket name/location hoặc thay service-account ID thì dừng, không apply.

## Apply

Chưa apply trong giai đoạn import. Chỉ chạy sau khi plan đã được review:

```powershell
terraform apply "dev.tfplan"
```
