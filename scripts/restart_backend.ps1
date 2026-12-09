$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$runtimeRoot = Join-Path $projectRoot "outputs\runtime"
$statePath = Join-Path $runtimeRoot "services.json"
$apiHealthUrl = "http://127.0.0.1:8000/api/health"
$apiOutputLog = Join-Path $runtimeRoot "api.log"
$apiErrorLog = Join-Path $runtimeRoot "api-error.log"

function Test-ApiUp {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri $apiHealthUrl -TimeoutSec 2
        return $response.StatusCode -ge 200 -and $response.StatusCode -lt 500
    }
    catch {
        return $false
    }
}

Set-Location $projectRoot
New-Item -ItemType Directory -Force -Path $runtimeRoot | Out-Null

Write-Host "==> Dung backend cu" -ForegroundColor Cyan
& (Join-Path $PSScriptRoot "stop_backend.ps1")

$portDeadline = (Get-Date).AddSeconds(15)
while ((Test-ApiUp) -and (Get-Date) -lt $portDeadline) {
    Start-Sleep -Milliseconds 500
}
if (Test-ApiUp) {
    throw "Cong 8000 van dang co tien trinh khac chiem. Hay tat no truoc."
}

$python = Join-Path $projectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    $python = (Get-Command python -ErrorAction Stop).Source
}
$env:PYTHONPATH = Join-Path $projectRoot "src"

Write-Host "`n==> Khoi dong backend (FastAPI, cong 8000)" -ForegroundColor Cyan
$apiProcess = Start-Process `
    -FilePath $python `
    -ArgumentList @("-m", "football_kg.api") `
    -WorkingDirectory $projectRoot `
    -WindowStyle Hidden `
    -RedirectStandardOutput $apiOutputLog `
    -RedirectStandardError $apiErrorLog `
    -PassThru

$state = [ordered]@{}
if (Test-Path $statePath) {
    try {
        (Get-Content $statePath -Raw | ConvertFrom-Json).PSObject.Properties |
            ForEach-Object { $state[$_.Name] = $_.Value }
    }
    catch {}
}
$state.api = $apiProcess.Id
$state | ConvertTo-Json | Set-Content -Encoding UTF8 $statePath

$deadline = (Get-Date).AddSeconds(120)
while (-not (Test-ApiUp)) {
    if ($apiProcess.HasExited -or (Get-Date) -gt $deadline) {
        Write-Host "`nLoi khoi dong. Cuoi file $apiErrorLog :" -ForegroundColor Yellow
        Get-Content $apiErrorLog -Tail 30 -ErrorAction SilentlyContinue
        throw "Backend khong khoi dong duoc."
    }
    Start-Sleep -Seconds 1
}

Write-Host "`nBackend da chay lai: http://127.0.0.1:8000/docs (PID $($apiProcess.Id))" -ForegroundColor Green
