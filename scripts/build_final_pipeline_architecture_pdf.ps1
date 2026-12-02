param(
    [string]$OutputPath = "docs/KIEN_TRUC_TONG_THE_POINT_IN_TIME_FEATURE_STORE.pdf"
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
<title>Kiến trúc tổng thể Point-in-Time Feature Store</title>
<style>
@page { size: A3 landscape; margin: 9mm; }
* { box-sizing: border-box; }
body {
  margin: 0;
  background: #ffffff;
  color: #18324a;
  font-family: "Segoe UI", Arial, sans-serif;
}
.page { width: 100%; min-height: 275mm; position: relative; padding: 1mm 2mm 8mm; }
h1 { margin: 0; font-size: 29px; color: #174b6d; letter-spacing: .1px; }
.subtitle { margin: 1.5mm 0 4mm; color: #64778a; font-size: 12px; }
.band {
  border: 1.2px solid #cbd8e3;
  border-radius: 12px;
  padding: 3mm;
  background: #fbfcfd;
  box-shadow: 0 2px 7px rgba(28, 61, 88, .07);
  margin-bottom: 3mm;
}
.band-title {
  display: flex;
  align-items: center;
  gap: 2mm;
  margin: 0 0 2.5mm;
  color: #365a76;
  font-size: 12px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: .6px;
}
.number {
  width: 7mm; height: 7mm; border-radius: 50%;
  display: inline-flex; align-items: center; justify-content: center;
  background: #2d6d92; color: white; font-size: 11px;
}
.flow { display: flex; align-items: stretch; gap: 2.2mm; }
.box {
  flex: 1;
  min-width: 0;
  min-height: 21mm;
  padding: 2.7mm;
  border: 1.25px solid #9cb2c4;
  border-radius: 9px;
  display: flex;
  flex-direction: column;
  justify-content: center;
  text-align: center;
  background: #fff;
}
.box strong { display: block; font-size: 12px; margin-bottom: 1mm; }
.box small { display: block; color: #52697b; font-size: 9.2px; line-height: 1.35; }
.arrow {
  flex: 0 0 8mm;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #4b7896;
  font-size: 22px;
  font-weight: 700;
}
.blue { background: #eaf4fb; border-color: #6ca3c4; }
.green { background: #ebf7f0; border-color: #75ad8b; }
.purple { background: #f3eefb; border-color: #9b84bd; }
.orange { background: #fff4e5; border-color: #d5a15d; }
.teal { background: #e9f7f7; border-color: #67a9aa; }
.gray { background: #f3f5f7; border-color: #9caab7; }
.rose { background: #fceff1; border-color: #c98c96; }
.trigger { display: grid; grid-template-columns: 1fr 8mm 1.3fr 8mm 1.2fr 8mm 1.1fr; }
.trigger .arrow { flex: auto; }
.branch-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 4mm; }
.lane { border-radius: 10px; padding: 3mm; border: 1px solid #d2dce5; }
.lane.training { background: #faf8fd; }
.lane.operating { background: #f7fbf9; }
.lane-title { font-weight: 700; font-size: 12px; margin-bottom: 2mm; color: #405c72; }
.lane .box { min-height: 23mm; }
.merge-label { margin: 2mm 0; text-align: center; font-size: 10px; color: #64788a; }
.input-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 3mm; }
.input-grid .box { min-height: 25mm; }
.down { text-align: center; height: 7mm; color: #4b7896; font-size: 24px; font-weight: 700; line-height: 7mm; }
.score-flow { display: grid; grid-template-columns: 1.25fr 8mm 1fr 8mm 1fr 8mm 1fr; align-items: stretch; }
.score-flow .arrow { flex: auto; }
.serving-grid { display: grid; grid-template-columns: 1fr 8mm 1.15fr 8mm 1fr 8mm 1.15fr; align-items: stretch; }
.serving-grid .arrow { flex: auto; }
.gate { position: relative; }
.gate::after {
  content: "FAIL → giữ pointer cũ";
  position: absolute;
  left: 2mm; right: 2mm; bottom: -5mm;
  color: #a05660; font-size: 8.5px; font-weight: 600;
}
.control-grid { display: grid; grid-template-columns: repeat(6, 1fr); gap: 2.5mm; }
.control-grid .box { min-height: 18mm; padding: 2mm; }
.control-grid strong { font-size: 10.5px; }
.control-grid small { font-size: 8.5px; }
.legend { display: flex; justify-content: center; gap: 5mm; margin-top: 2.5mm; font-size: 9px; color: #617486; }
.legend span { display: inline-flex; align-items: center; gap: 1mm; }
.dot { width: 7px; height: 7px; border-radius: 50%; display: inline-block; }
.footer {
  position: absolute; left: 2mm; right: 2mm; bottom: 0;
  display: flex; justify-content: space-between;
  color: #738494; font-size: 8.5px;
}
</style>
</head>
<body>
<section class="page">
  <h1>Kiến trúc tổng thể Point-in-Time Correct Feature Store</h1>
  <div class="subtitle">Từ IEEE-CIS raw data đến PIT features, CatBoost model, daily scoring và lớp kết quả đang active trên BigQuery</div>

  <div class="band">
    <div class="band-title"><span class="number">1</span> Nguồn dữ liệu và lớp dữ liệu chuẩn</div>
    <div class="flow">
      <div class="box blue"><strong>IEEE-CIS Raw CSV</strong><small>Transaction + Identity<br>Train có nhãn isFraud</small></div>
      <div class="arrow">→</div>
      <div class="box blue"><strong>Bronze</strong><small>Giữ dữ liệu nguồn<br>Thêm ingestion metadata + checksum</small></div>
      <div class="arrow">→</div>
      <div class="box blue"><strong>Silver Transactions</strong><small>Cast, deduplicate, event_time<br>Join identity + entity IDs</small></div>
    </div>
  </div>

  <div class="branch-grid">
    <div class="band lane training">
      <div class="band-title"><span class="number">2A</span> Nhánh huấn luyện model</div>
      <div class="flow">
        <div class="box green"><strong>Full Offline PIT Store</strong><small>20 PIT features cho toàn bộ lịch sử<br>Primary + secondary entity</small></div>
        <div class="arrow">→</div>
        <div class="box purple"><strong>Training Dataset</strong><small>15 raw + 20 PIT<br>+ 20 missing flags = 55 inputs</small></div>
        <div class="arrow">→</div>
        <div class="box purple"><strong>CatBoost Training</strong><small>Temporal 70/15/15<br>Metrics + threshold policy</small></div>
        <div class="arrow">→</div>
        <div class="box purple"><strong>Model Bundle</strong><small>Model + preprocessing + threshold<br>Active Model Catalog</small></div>
      </div>
    </div>

    <div class="band lane operating">
      <div class="band-title"><span class="number">2B</span> Nhánh daily / backfill PIT features</div>
      <div class="flow">
        <div class="box green"><strong>Cloud Run Feature Job</strong><small>Daily [D-3,D)<br>hoặc backfill [start,end)</small></div>
        <div class="arrow">→</div>
        <div class="box green"><strong>20 PIT Features</strong><small>Strict past cutoff<br>theo event_time + TransactionID</small></div>
        <div class="arrow">→</div>
        <div class="box green"><strong>Immutable PIT Run</strong><small>Parquet + manifests<br>STAGING → PUBLISHED</small></div>
        <div class="arrow">→</div>
        <div class="box green"><strong>Feature Catalog</strong><small>observation_date<br>→ active feature_run_id</small></div>
      </div>
    </div>
  </div>

  <div class="band">
    <div class="band-title"><span class="number">3</span> Scoring — ba đầu vào được kiểm tra trước khi dự đoán</div>
    <div class="input-grid">
      <div class="box blue"><strong>Silver daily rows</strong><small>Observation + prediction_time<br>15 raw features</small></div>
      <div class="box green"><strong>Published PIT partitions</strong><small>Feature Catalog chọn đúng run<br>20 historical features</small></div>
      <div class="box purple"><strong>Active Model Bundle</strong><small>Preprocessing + fill values<br>CatBoost + decision threshold</small></div>
    </div>
    <div class="down">↓</div>
    <div class="score-flow">
      <div class="box orange"><strong>Scoring Dataset</strong><small>Join Silver + PIT theo TransactionID<br>Tạo 20 missing flags → đúng 55 cột</small></div>
      <div class="arrow">→</div>
      <div class="box orange"><strong>CatBoost Inference</strong><small>Tính fraud_score<br>cho từng observation</small></div>
      <div class="arrow">→</div>
      <div class="box orange"><strong>Decision Policy</strong><small>score ≥ threshold<br>→ predicted_label = 1</small></div>
      <div class="arrow">→</div>
      <div class="box orange"><strong>Prediction Run trên GCS</strong><small>predictions.parquet<br>+ scoring_manifest.json</small></div>
    </div>
  </div>

  <div class="band">
    <div class="band-title"><span class="number">4</span> BigQuery serving và quality gate</div>
    <div class="serving-grid">
      <div class="box teal"><strong>History & audit</strong><small>daily_scores<br>scoring_runs</small></div>
      <div class="arrow">→</div>
      <div class="box teal"><strong>quality_summary</strong><small>Rows = unique IDs<br>Không null, score trong [0,1]</small></div>
      <div class="arrow">→</div>
      <div class="box rose gate"><strong>Tất cả ngày PASS?</strong><small>PASS mới được đổi pointer<br>FAIL không ảnh hưởng bản đang dùng</small></div>
      <div class="arrow">→</div>
      <div class="box teal"><strong>Active serving</strong><small>active_score_partition<br>→ active_daily_scores</small></div>
    </div>
  </div>

  <div class="band">
    <div class="band-title"><span class="number">5</span> Điều phối, triển khai và giám sát</div>
    <div class="control-grid">
      <div class="box gray"><strong>Cloud Scheduler / Operator</strong><small>Kích hoạt daily hoặc backfill</small></div>
      <div class="box gray"><strong>Google Workflows</strong><small>Validate args, chạy feature trước scoring</small></div>
      <div class="box gray"><strong>Cloud Run Jobs</strong><small>Batch compute, tự dừng khi hoàn thành</small></div>
      <div class="box gray"><strong>Cloud Storage</strong><small>Parquet, model, manifests, catalogs</small></div>
      <div class="box gray"><strong>Terraform + IAM</strong><small>Hạ tầng bằng code, least privilege</small></div>
      <div class="box gray"><strong>Logging + Monitoring</strong><small>Execution logs, dashboard và alerts</small></div>
    </div>
  </div>

  <div class="legend">
    <span><i class="dot" style="background:#b9dbef"></i> Data foundation</span>
    <span><i class="dot" style="background:#bfe2ca"></i> PIT feature platform</span>
    <span><i class="dot" style="background:#d3c4e8"></i> Model lifecycle</span>
    <span><i class="dot" style="background:#efd19e"></i> Scoring</span>
    <span><i class="dot" style="background:#b6dedf"></i> Serving</span>
    <span><i class="dot" style="background:#ced5db"></i> Cloud control plane</span>
  </div>

  <div class="footer">
    <span>Project: pit-feature-store-dev · Region: asia-southeast1 · Batch architecture</span>
    <span>Phiên bản kiến trúc hoàn chỉnh · 02/12/2026</span>
  </div>
</section>
</body>
</html>
'@

# Windows PowerShell 5.1 can interpret a UTF-8-without-BOM script using the
# active Windows code page. Reverse that mojibake before writing UTF-8 HTML.
$windowsEncoding = [System.Text.Encoding]::GetEncoding(1252)
$html = [System.Text.Encoding]::UTF8.GetString($windowsEncoding.GetBytes($html))

$tempHtml = Join-Path ([System.IO.Path]::GetTempPath()) "pit-final-architecture.html"
$tempPdf = Join-Path ([System.IO.Path]::GetTempPath()) "pit-final-architecture-$([guid]::NewGuid()).pdf"
[System.IO.File]::WriteAllText($tempHtml, $html, [System.Text.UTF8Encoding]::new($false))
[System.IO.Directory]::CreateDirectory((Split-Path -Parent $outputFile)) | Out-Null

& $edge --headless --disable-gpu --no-pdf-header-footer `
    "--print-to-pdf=$tempPdf" ([System.Uri]$tempHtml).AbsoluteUri | Out-Null

if (-not (Test-Path -LiteralPath $tempPdf)) {
    throw "PDF generation failed: $outputFile"
}

Move-Item -LiteralPath $tempPdf -Destination $outputFile -Force
Write-Output "Generated: $outputFile"
