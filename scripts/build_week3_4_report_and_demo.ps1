$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$renderer = Join-Path $PSScriptRoot "build_proposal_pdf.ps1"

Push-Location $projectRoot
try {
    & $renderer `
        -InputPath "docs/BAO_CAO_TUAN_3_4_GCP_PIT_FEATURE_STORE.md" `
        -OutputPath "docs/BAO_CAO_TUAN_3_4_GCP_PIT_FEATURE_STORE_DAY_DU_V6.pdf"

    & $renderer `
        -InputPath "docs/HUONG_DAN_DEMO_GCP_PIT_FEATURE_STORE.md" `
        -OutputPath "docs/HUONG_DAN_DEMO_GCP_PIT_FEATURE_STORE.pdf"
}
finally {
    Pop-Location
}

Write-Output "Generated Week 3-4 report and demo PDFs."
