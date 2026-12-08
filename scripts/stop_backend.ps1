[CmdletBinding(SupportsShouldProcess)]
param()

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$venvPython = Join-Path $projectRoot ".venv\Scripts\python.exe"
$statePath = Join-Path $projectRoot "outputs\runtime\services.json"
$stateFile = Get-Item -LiteralPath $statePath -ErrorAction SilentlyContinue
$trackedApiId = 0

if ($stateFile) {
    try {
        $serviceState = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
        [void][int]::TryParse([string]$serviceState.api, [ref]$trackedApiId)
    }
    catch {
        Write-Verbose "Could not read the saved API process ID."
    }
}

$backends = @(Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" | Where-Object {
    $_.CommandLine -match '(?:^|\s)-m\s+"?football_kg\.api"?(?:\s|$)' -and (
        $_.ExecutablePath -eq $venvPython -or (
            $trackedApiId -gt 0 -and $_.ProcessId -eq $trackedApiId -and
            $_.CreationDate -le $stateFile.LastWriteTime
        )
    )
})

if ($backends.Count -eq 0) {
    Write-Host "Backend Football KG dang tat."
    return
}

foreach ($backend in $backends) {
    $current = Get-CimInstance Win32_Process -Filter "ProcessId = $($backend.ProcessId)"
    if ($null -eq $current -or $current.CreationDate -ne $backend.CreationDate) {
        continue
    }
    if ($PSCmdlet.ShouldProcess("Football KG backend (PID $($backend.ProcessId))", "Stop process tree")) {
        & taskkill.exe /PID $backend.ProcessId /T /F
        if ($LASTEXITCODE -ne 0) {
            $current = Get-CimInstance Win32_Process -Filter "ProcessId = $($backend.ProcessId)"
            if ($current -and $current.CreationDate -eq $backend.CreationDate) {
                throw "Khong the dung backend Football KG (PID $($backend.ProcessId))."
            }
        }
    }
}

if (-not $WhatIfPreference) {
    Write-Host "Da dung backend Football KG." -ForegroundColor Green
}
