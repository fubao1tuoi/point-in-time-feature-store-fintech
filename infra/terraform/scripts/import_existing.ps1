param(
    [string]$ProjectId = "pit-feature-store-dev",
    [string]$Region = "asia-southeast1",
    [string]$DataBucket = "pit-feature-store-dev-pit-data-dev",
    [string]$BuildSourceBucket = "pit-feature-store-dev_cloudbuild",
    [string]$Repository = "pit-feature-store",
    [string]$RunnerServiceAccountId = "pit-runner-dev",
    [string]$BuilderServiceAccountId = "pit-builder-dev",
    [string]$FeaturesJob = "pit-features"
)

$ErrorActionPreference = "Stop"
$terraformRoot = Split-Path -Parent $PSScriptRoot
Push-Location $terraformRoot

try {
    # Read the state once instead of probing each address with `terraform state show`.
    # A missing address makes `state show` write to stderr; with ErrorActionPreference=Stop,
    # Windows PowerShell turns that expected result into a terminating NativeCommandError.
    $script:stateAddresses = @(& terraform state list)
    if ($LASTEXITCODE -ne 0) {
        throw "Unable to read Terraform state. Run terraform init first."
    }

    $runnerEmail = "$RunnerServiceAccountId@$ProjectId.iam.gserviceaccount.com"
    $builderEmail = "$BuilderServiceAccountId@$ProjectId.iam.gserviceaccount.com"
    $runnerMember = "serviceAccount:$runnerEmail"
    $builderMember = "serviceAccount:$builderEmail"

    function Import-IfMissing {
        param(
            [Parameter(Mandatory)][string]$Address,
            [Parameter(Mandatory)][string]$Id
        )

        if ($script:stateAddresses -contains $Address) {
            Write-Host "[skip] $Address is already in state" -ForegroundColor DarkGray
            return
        }

        Write-Host "[import] $Address" -ForegroundColor Cyan
        # Windows PowerShell removes the inner quotes from for_each addresses when it
        # marshals arguments to a native executable. Escape them so Terraform receives
        # resource[\"key\"] instead of the invalid resource[key].
        $nativeAddress = $Address.Replace('"', '\"')
        & terraform import $nativeAddress $Id
        if ($LASTEXITCODE -ne 0) {
            throw "Terraform import failed for $Address"
        }

        $script:stateAddresses += $Address
    }

    $services = @(
        "artifactregistry.googleapis.com",
        "bigquery.googleapis.com",
        "cloudbuild.googleapis.com",
        "cloudresourcemanager.googleapis.com",
        "cloudscheduler.googleapis.com",
        "iam.googleapis.com",
        "logging.googleapis.com",
        "monitoring.googleapis.com",
        "orgpolicy.googleapis.com",
        "run.googleapis.com",
        "serviceusage.googleapis.com",
        "storage.googleapis.com",
        "workflowexecutions.googleapis.com",
        "workflows.googleapis.com"
    )

    foreach ($service in $services) {
        Import-IfMissing `
            -Address "google_project_service.required[`"$service`"]" `
            -Id "$ProjectId/$service"
    }

    Import-IfMissing -Address "google_storage_bucket.data" -Id $DataBucket
    Import-IfMissing `
        -Address "google_artifact_registry_repository.pipeline" `
        -Id "projects/$ProjectId/locations/$Region/repositories/$Repository"
    Import-IfMissing `
        -Address "google_service_account.runner" `
        -Id "projects/$ProjectId/serviceAccounts/$runnerEmail"
    Import-IfMissing `
        -Address "google_service_account.builder" `
        -Id "projects/$ProjectId/serviceAccounts/$builderEmail"

    Import-IfMissing `
        -Address "google_storage_bucket_iam_member.runner_data_object_user" `
        -Id "b/$DataBucket roles/storage.objectUser $runnerMember"
    Import-IfMissing `
        -Address "google_artifact_registry_repository_iam_member.builder_writer" `
        -Id "projects/$ProjectId/locations/$Region/repositories/$Repository roles/artifactregistry.writer $builderMember"

    foreach ($role in @("roles/logging.logWriter", "roles/serviceusage.serviceUsageConsumer")) {
        Import-IfMissing `
            -Address "google_project_iam_member.builder[`"$role`"]" `
            -Id "$ProjectId $role $builderMember"
    }

    foreach ($role in @("roles/storage.legacyBucketReader", "roles/storage.objectViewer")) {
        Import-IfMissing `
            -Address "google_storage_bucket_iam_member.builder_source_reader[`"$role`"]" `
            -Id "b/$BuildSourceBucket $role $builderMember"
    }

    Import-IfMissing `
        -Address "google_cloud_run_v2_job.features" `
        -Id "projects/$ProjectId/locations/$Region/jobs/$FeaturesJob"

    Write-Host "All existing resources are represented in Terraform state." -ForegroundColor Green
}
finally {
    Pop-Location
}
