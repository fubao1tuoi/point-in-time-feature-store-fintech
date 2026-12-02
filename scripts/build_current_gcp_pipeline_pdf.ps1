param(
    [string]$OutputPath = "docs/SO_DO_PIPELINE_GCP_HIEN_TAI_KIEN_TRUC.pdf",
    [switch]$IncludeScriptPage
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$outputFile = [System.IO.Path]::GetFullPath((Join-Path $projectRoot $OutputPath))
$edge = "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"

if (-not (Test-Path -LiteralPath $edge)) {
    throw "Microsoft Edge was not found: $edge"
}

$html = @'
<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8">
<title>Sơ đồ pipeline GCP hiện tại</title>
<style>
@page { size: A4 landscape; margin: 8mm; }
* { box-sizing: border-box; }
body { margin: 0; font-family: "Segoe UI", Arial, sans-serif; color: #14243b; background: #fff; }
.page { width: 100%; min-height: 188mm; padding: 2mm; position: relative; page-break-after: always; }
.page:last-child { page-break-after: auto; }
h1 { margin: 0; color: #113f67; font-size: 25px; }
.subtitle { margin: 1.5mm 0 4mm; color: #53677d; font-size: 11px; }
.grid { display: grid; grid-template-columns: 50mm 1fr 62mm; gap: 4mm; }
.panel { border: 1.4px solid #b4c8d9; border-radius: 11px; padding: 3mm; background: #f8fbfd; }
.panel-title { color: #315a7a; font-weight: 700; font-size: 11px; text-transform: uppercase; margin-bottom: 2mm; }
.box { border: 1.3px solid #87a6bc; border-radius: 8px; padding: 2.6mm; background: #fff; text-align: center; margin-bottom: 2mm; }
.box strong { display: block; font-size: 12px; margin-bottom: 1mm; }
.box small { display: block; color: #55697c; line-height: 1.35; font-size: 9px; }
.blue { background: #e7f3fc; border-color: #438fc0; }
.green { background: #e8f7ef; border-color: #519a70; }
.orange { background: #fff1dd; border-color: #d4943e; }
.purple { background: #f0ebfb; border-color: #8a6fba; }
.gray { background: #f0f3f6; border-color: #899bab; }
.red { background: #fcebec; border-color: #c96c74; }
.arrow { text-align: center; color: #2b6c95; font-size: 20px; line-height: 5mm; font-weight: 700; }
.flow { display: grid; grid-template-columns: 1fr 9mm 1fr 9mm 1fr; align-items: stretch; }
.flow .box { margin: 0; display: flex; flex-direction: column; justify-content: center; min-height: 26mm; }
.flow .arrow { display: flex; align-items: center; justify-content: center; }
.compute { margin-top: 3mm; }
.compute-flow { display: grid; grid-template-columns: repeat(7, auto); gap: 1.5mm; align-items: center; }
.compute-flow .box { margin: 0; min-height: 22mm; padding: 2mm; }
.compute-flow .arrow { font-size: 18px; }
.publish { margin-top: 3mm; display: grid; grid-template-columns: 1fr 1fr; gap: 3mm; }
.tree { font-family: Consolas, monospace; font-size: 8.8px; white-space: pre-line; line-height: 1.42; background: #fff; border: 1px solid #aebfcd; border-radius: 7px; padding: 2.5mm; }
.rules { margin: 0; padding-left: 5mm; font-size: 9px; line-height: 1.45; }
.strip { margin-top: 3mm; display: grid; grid-template-columns: repeat(4, 1fr); gap: 3mm; }
.strip .box { margin: 0; min-height: 20mm; }
.status { margin-top: 3mm; padding: 2.5mm; border-left: 5px solid #2d7ea6; background: #edf7fb; font-size: 9.5px; line-height: 1.45; }
.tag { display: inline-block; border-radius: 10px; padding: .7mm 2mm; margin: .5mm; font-size: 8.5px; font-weight: 700; }
.done { color: #276344; background: #dff3e7; }
.paused { color: #8b5a14; background: #fff0d4; }
.future { color: #606b78; background: #e9edf1; }
.footer { position: absolute; left: 2mm; right: 2mm; bottom: 0; display: flex; justify-content: space-between; color: #6f8090; font-size: 8px; }
.script-intro { padding: 3mm; margin: 3mm 0; border-left: 5px solid #2d7ea6; background: #edf7fb; font-size: 10px; line-height: 1.45; }
.script-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 3mm 4mm; }
.script-step { display: grid; grid-template-columns: 10mm 1fr; gap: 2.5mm; border: 1.2px solid #b4c8d9; border-radius: 9px; padding: 2.5mm; background: #f9fbfd; min-height: 24mm; }
.step-number { width: 9mm; height: 9mm; border-radius: 50%; background: #1c608a; color: white; font-weight: 700; display: flex; align-items: center; justify-content: center; font-size: 12px; }
.script-step h2 { margin: 0 0 1mm; color: #194f73; font-size: 12px; }
.script-step p { margin: 0; font-size: 9.2px; line-height: 1.42; text-align: justify; }
.three-flows { display: grid; grid-template-columns: repeat(3, 1fr); gap: 3mm; margin-top: 3mm; }
.flow-card { border-radius: 9px; padding: 3mm; border: 1.3px solid #8ea8bb; min-height: 29mm; }
.flow-card h3 { margin: 0 0 1.5mm; font-size: 12px; color: #164e72; }
.flow-card p { margin: 0; font-size: 9px; line-height: 1.42; }
</style>
</head>
<body>
<section class="page">
  <h1>Sơ đồ pipeline Point-in-Time Feature Store hiện tại trên Google Cloud</h1>
  <div class="subtitle">Phạm vi đã triển khai: Silver có sẵn trên GCS → daily/backfill PIT features → validate → publish catalog → rollback. Model scoring và BigQuery chưa nằm trong pipeline hiện tại.</div>

  <div class="grid">
    <div class="panel">
      <div class="panel-title">1. Code và hạ tầng</div>
      <div class="box gray"><strong>GitHub / Git SHA</strong><small>Source code có version<br>b6ef8ae1...</small></div>
      <div class="arrow">↓</div>
      <div class="box blue"><strong>Cloud Build</strong><small>Build + smoke check<br>non-root check</small></div>
      <div class="arrow">↓</div>
      <div class="box purple"><strong>Artifact Registry</strong><small>pipeline image<br>sha256:684a25...</small></div>
      <div class="arrow">↓</div>
      <div class="box gray"><strong>Terraform</strong><small>Cloud Run, Workflow, Scheduler, IAM<br>Plan: No changes</small></div>
    </div>

    <div>
      <div class="panel">
        <div class="panel-title">2. Ba cách kích hoạt pipeline</div>
        <div class="flow">
          <div class="box orange"><strong>Daily trigger</strong><small>processing_date = D<br>tính [D-3, D)</small></div>
          <div class="arrow">→</div>
          <div class="box blue"><strong>Google Workflows</strong><small>mode daily/backfill<br>build args, wait, propagate failure</small></div>
          <div class="arrow">←</div>
          <div>
            <div class="box orange"><strong>Manual backfill</strong><small>[start_date, end_date)<br>reason + requested_by</small></div>
            <div class="box gray"><strong>Rollback command</strong><small>đổi pointer về published run cũ</small></div>
          </div>
        </div>
        <div style="text-align:center;margin-top:2mm">
          <span class="tag paused">Scheduler hiện PAUSED</span>
          <span class="tag done">Workflow ACTIVE</span>
          <span class="tag done">Daily / backfill / rollback PASS</span>
        </div>
      </div>

      <div class="panel compute">
        <div class="panel-title">3. Cloud Run Job — pit-features-incremental</div>
        <div class="compute-flow">
          <div class="box green"><strong>Đọc Silver</strong><small>/silver/transactions<br>đọc đủ history</small></div>
          <div class="arrow">→</div>
          <div class="box blue"><strong>Chọn observation range</strong><small>daily: 3 ngày<br>backfill: range nhập vào</small></div>
          <div class="arrow">→</div>
          <div class="box blue"><strong>Tính 20 PIT features</strong><small>primary + secondary entity<br>strict past cutoff</small></div>
          <div class="arrow">→</div>
          <div class="box blue"><strong>Validate</strong><small>schema, rows, uniqueness<br>dates, checksum, fingerprint</small></div>
        </div>
        <div class="status"><strong>Daily rolling example:</strong> processing date 14/01 tạo lại observations 11, 12, 13/01. Chỉ output bị giới hạn ba ngày; feature vẫn đọc đủ lịch sử trước prediction time.</div>
      </div>

      <div class="publish">
        <div class="panel">
          <div class="panel-title">4. Cloud-safe publish</div>
          <div class="tree">runs/&lt;run_id&gt;/
  data/v1/observation_date=.../
  manifests/STAGING.json
  manifests/PUBLISHED.json | FAILED.json

catalog/transaction_features/v1/
  partitions.json</div>
        </div>
        <div class="panel">
          <div class="panel-title">Quy tắc an toàn</div>
          <ul class="rules">
            <li>Mỗi run ghi vào prefix riêng, không sửa run cũ.</li>
            <li>Chỉ run đã validate mới có PUBLISHED manifest.</li>
            <li>Catalog quyết định run active của từng ngày.</li>
            <li>Generation precondition chống ghi đè đồng thời.</li>
            <li>Run fail không đổi catalog.</li>
            <li>Rollback chỉ đổi pointer; Parquet cũ vẫn còn.</li>
          </ul>
        </div>
      </div>
    </div>

    <div class="panel">
      <div class="panel-title">5. Cloud Storage và kết quả</div>
      <div class="box green"><strong>Silver source</strong><small>1.097.231 transactions<br>365 daily partitions</small></div>
      <div class="arrow">↓</div>
      <div class="box green"><strong>Immutable feature runs</strong><small>daily_...<br>backfill_...</small></div>
      <div class="arrow">↓</div>
      <div class="box green"><strong>Manifests</strong><small>STAGING<br>PUBLISHED / FAILED</small></div>
      <div class="arrow">↓</div>
      <div class="box green"><strong>Partition catalog</strong><small>observation_date → active run_id</small></div>
      <div class="status"><strong>Consumer rule:</strong> luôn resolve catalog và kiểm tra PUBLISHED manifest; không tự chọn folder mới nhất.</div>
    </div>
  </div>

  <div class="strip">
    <div class="box gray"><strong>IAM</strong><small>builder, runner, workflow, scheduler service accounts<br>least privilege</small></div>
    <div class="box gray"><strong>Cloud Logging</strong><small>build, Workflow và Cloud Run execution logs</small></div>
    <div class="box gray"><strong>Current acceptance</strong><small>GCS smoke, daily, idempotency, overlap, backfill, rollback, Scheduler</small></div>
    <div class="box gray"><strong>Giai đoạn tiếp theo</strong><small>BigQuery, model artifacts, scoring job, predictions, monitoring</small></div>
  </div>

  <div class="footer">
    <span>Project: pit-feature-store-dev | Region: asia-southeast1 | Batch architecture</span>
    <span>Trang 1/2 | Cập nhật: 27/11/2026</span>
  </div>
</section>

<section class="page" id="script-page">
  <h1>Kịch bản mô tả pipeline theo thứ tự</h1>
  <div class="subtitle">Đọc lần lượt các bước dưới đây khi trình bày sơ đồ ở trang 1.</div>

  <div class="script-intro">
    Pipeline hiện tại bắt đầu từ Silver data đã có trên Cloud Storage và kết thúc khi PIT feature
    partitions được validate, publish và ghi nhận trong catalog. BigQuery và model scoring là giai
    đoạn tiếp theo, chưa nằm trong luồng chạy hiện tại.
  </div>

  <div class="script-grid">
    <div class="script-step">
      <div class="step-number">1</div>
      <div><h2>Code được đóng gói thành image</h2><p>Source code được lưu trên GitHub và gắn với Git commit SHA. Cloud Build đóng gói Python, DuckDB, dependencies và commands thành Docker image. Image được lưu trong Artifact Registry theo digest để Cloud Run luôn chạy đúng phiên bản đã kiểm tra.</p></div>
    </div>
    <div class="script-step">
      <div class="step-number">2</div>
      <div><h2>Terraform quản lý hạ tầng</h2><p>Terraform mô tả Cloud Run Job, Workflow, Scheduler, service accounts và IAM. Plan hiện trả No changes, nghĩa là hạ tầng thật đang khớp với configuration và không có drift ngoài ý muốn.</p></div>
    </div>
    <div class="script-step">
      <div class="step-number">3</div>
      <div><h2>Pipeline nhận yêu cầu chạy</h2><p>Daily run có processing date D và xử lý ba ngày [D-3, D). Backfill nhận start date và end date exclusive. Rollback nhận các partition cần trả về cùng target run đã publish trước đó.</p></div>
    </div>
    <div class="script-step">
      <div class="step-number">4</div>
      <div><h2>Workflow điều phối</h2><p>Google Workflows đọc mode và parameters, tạo arguments rồi gọi Cloud Run Job. Workflow chờ long-running operation hoàn tất. Nếu job fail thì Workflow cũng fail, không báo thành công khi phần compute bên dưới gặp lỗi.</p></div>
    </div>
    <div class="script-step">
      <div class="step-number">5</div>
      <div><h2>Cloud Run đọc Silver và history</h2><p>Job pit-features-incremental đọc Silver transactions trên GCS. Observation output chỉ thuộc phạm vi cần xử lý, nhưng feature windows vẫn được phép đọc đầy đủ history xảy ra trước prediction time.</p></div>
    </div>
    <div class="script-step">
      <div class="step-number">6</div>
      <div><h2>Tính primary và secondary PIT features</h2><p>Mỗi observation được tính 20 historical features theo card-address entity và card entity. Strict PIT cutoff bảo đảm event xảy ra sau observation không đi ngược vào feature của quá khứ.</p></div>
    </div>
    <div class="script-step">
      <div class="step-number">7</div>
      <div><h2>Ghi vào immutable run mới</h2><p>Kết quả không ghi đè dữ liệu active. Mỗi execution tạo một run ID và prefix riêng, chứa Parquet theo observation date cùng STAGING manifest. Run cũ vẫn nguyên vẹn trong lúc run mới đang tính.</p></div>
    </div>
    <div class="script-step">
      <div class="step-number">8</div>
      <div><h2>Validation trước publish</h2><p>Pipeline kiểm tra schema, row count, TransactionID uniqueness, partition dates, checksum và semantic fingerprint. Nếu một kiểm tra fail, run được đánh dấu FAILED và catalog không thay đổi.</p></div>
    </div>
    <div class="script-step">
      <div class="step-number">9</div>
      <div><h2>Publish manifest và catalog</h2><p>Khi validation pass, pipeline tạo PUBLISHED manifest rồi cập nhật partition catalog. Generation precondition ngăn hai process cùng ghi đè catalog. Consumer chỉ đọc run được catalog chọn và có PUBLISHED manifest.</p></div>
    </div>
    <div class="script-step">
      <div class="step-number">10</div>
      <div><h2>Logging và bằng chứng vận hành</h2><p>Cloud Logging giữ log của Workflow và Cloud Run execution. GCS giữ immutable runs, manifests và catalog. Nhờ run ID, image digest và Git SHA, kết quả có thể được truy ngược và audit.</p></div>
    </div>
  </div>

  <div class="three-flows">
    <div class="flow-card orange"><h3>Daily</h3><p>Ví dụ processing date 14/01 tạo lại observations 11, 12 và 13/01. Các ngày chồng lặp chỉ chuyển sang run mới sau khi validation pass.</p></div>
    <div class="flow-card blue"><h3>Backfill</h3><p>Tính lại đúng khoảng ngày trong quá khứ, ghi vào backfill run riêng, rồi thay catalog pointers. Không xóa active partitions trước compute.</p></div>
    <div class="flow-card green"><h3>Rollback</h3><p>Không tính feature lại. Catalog pointers được chuyển về một published run cũ; backfill output vẫn còn trên GCS để audit.</p></div>
  </div>

  <div class="footer">
    <span>Kết quả đã kiểm chứng: daily, idempotency, overlap, backfill, rollback và Scheduler</span>
    <span>Trang 2/2</span>
  </div>
</section>
</body>
</html>
'@

if (-not $IncludeScriptPage) {
    $html = [regex]::Replace(
        $html,
        '(?s)<section class="page" id="script-page">.*?</section>',
        ''
    )
    $html = $html.Replace('Trang 1/2 | ', '')
}

# Windows PowerShell 5.1 can parse a UTF-8-without-BOM script as the active
# Windows code page. Reverse that mojibake before writing the UTF-8 HTML file.
$windowsEncoding = [System.Text.Encoding]::GetEncoding(1252)
$html = [System.Text.Encoding]::UTF8.GetString($windowsEncoding.GetBytes($html))

$tempHtml = Join-Path ([System.IO.Path]::GetTempPath()) "pit-current-gcp-pipeline.html"
$tempPdf = Join-Path ([System.IO.Path]::GetTempPath()) "pit-current-gcp-pipeline-$([guid]::NewGuid()).pdf"
[System.IO.File]::WriteAllText($tempHtml, $html, [System.Text.UTF8Encoding]::new($false))
[System.IO.Directory]::CreateDirectory((Split-Path -Parent $outputFile)) | Out-Null

& $edge --headless --disable-gpu --no-pdf-header-footer `
    "--print-to-pdf=$tempPdf" ([System.Uri]$tempHtml).AbsoluteUri | Out-Null

if (-not (Test-Path -LiteralPath $tempPdf)) {
    throw "PDF generation failed: $outputFile"
}

Move-Item -LiteralPath $tempPdf -Destination $outputFile -Force
Write-Output "Generated: $outputFile"
