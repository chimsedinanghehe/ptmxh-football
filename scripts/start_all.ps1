[CmdletBinding()]
param(
    [switch]$SkipNeo4j,
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$webRoot = Join-Path $projectRoot "apps\web"
$runtimeRoot = Join-Path $projectRoot "outputs\runtime"
$apiHealthUrl = "http://127.0.0.1:8000/api/health"
$webUrl = "http://127.0.0.1:5173"
$neo4jUrl = "http://127.0.0.1:7474"

New-Item -ItemType Directory -Force -Path $runtimeRoot | Out-Null

function Write-Step([string]$Message) {
    Write-Host "`n==> $Message" -ForegroundColor Cyan
}

function Test-Http([string]$Url) {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 2
        return $response.StatusCode -ge 200 -and $response.StatusCode -lt 500
    }
    catch {
        return $false
    }
}

function Wait-Http {
    param(
        [string]$Url,
        [int]$TimeoutSeconds,
        [string]$ServiceName
    )

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    do {
        if (Test-Http $Url) {
            Write-Host "$ServiceName is ready: $Url" -ForegroundColor Green
            return $true
        }
        Start-Sleep -Seconds 1
    } while ((Get-Date) -lt $deadline)

    Write-Warning "$ServiceName did not become ready within $TimeoutSeconds seconds."
    return $false
}

function Get-PythonExecutable {
    $virtualEnvironmentPython = Join-Path $projectRoot ".venv\Scripts\python.exe"
    if (Test-Path $virtualEnvironmentPython) {
        return $virtualEnvironmentPython
    }

    $pythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if ($null -eq $pythonCommand) {
        throw "Python was not found. Install Python or create .venv first."
    }
    return $pythonCommand.Source
}

function Show-LogTail([string]$Path) {
    if (Test-Path $Path) {
        Write-Host "`nLast lines from $Path" -ForegroundColor Yellow
        Get-Content $Path -Tail 30
    }
}

function Test-DockerReady {
    $previousErrorAction = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        & docker info *> $null
        return $LASTEXITCODE -eq 0
    }
    finally {
        $ErrorActionPreference = $previousErrorAction
    }
}

function Test-BackendDependencies([string]$PythonExecutable) {
    $previousErrorAction = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        & $PythonExecutable -c "import fastapi, google.genai, igraph, leidenalg, neo4j, openai, pyarrow, uvicorn" 2>$null
        return $LASTEXITCODE -eq 0
    }
    finally {
        $ErrorActionPreference = $previousErrorAction
    }
}

Set-Location $projectRoot

$python = Get-PythonExecutable
$env:PYTHONPATH = Join-Path $projectRoot "src"

Write-Step "Checking backend dependencies"
if (-not (Test-BackendDependencies $python)) {
    Write-Host "Installing or updating backend dependencies (first run after an update)..."
    & $python -m pip install -e $projectRoot
    if ($LASTEXITCODE -ne 0) {
        throw "Could not install backend dependencies."
    }

    if (-not (Test-BackendDependencies $python)) {
        throw "Backend dependencies are still unavailable after installation."
    }
}

try {
    Start-Process `
        -FilePath $python `
        -ArgumentList @("-u", "scripts/warm_ollama.py") `
        -WorkingDirectory $projectRoot `
        -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $runtimeRoot "ollama-warmup.log") `
        -RedirectStandardError (Join-Path $runtimeRoot "ollama-warmup-error.log")
}
catch {
    Write-Warning "Could not start background model warmup: $($_.Exception.Message)"
}

if (-not $SkipNeo4j) {
    Write-Step "Starting Neo4j"
    if ($null -eq (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw "Docker was not found. Install Docker Desktop or run START_ALL.bat -SkipNeo4j."
    }

    if (-not (Test-DockerReady)) {
        $dockerDesktop = Join-Path $env:ProgramFiles "Docker\Docker\Docker Desktop.exe"
        if (-not (Test-Path $dockerDesktop)) {
            throw "Docker Desktop is not running and could not be located."
        }

        Write-Host "Docker Desktop is not running; starting it now..."
        Start-Process -FilePath $dockerDesktop | Out-Null
        $dockerDeadline = (Get-Date).AddSeconds(120)
        do {
            Start-Sleep -Seconds 3
            if (Test-DockerReady) {
                break
            }
        } while ((Get-Date) -lt $dockerDeadline)

        if (-not (Test-DockerReady)) {
            throw "Docker Desktop did not become ready within 120 seconds."
        }
    }

    & docker compose up -d neo4j
    if ($LASTEXITCODE -ne 0) {
        throw "Could not start the Neo4j container."
    }
    if (-not (Wait-Http -Url $neo4jUrl -TimeoutSeconds 90 -ServiceName "Neo4j")) {
        throw "Neo4j failed to start. Run 'docker compose logs neo4j' to inspect it."
    }
}
else {
    Write-Host "Neo4j startup skipped."
}

if (-not $SkipNeo4j) {
    Write-Step "Ensuring the active snapshot is synchronized to Neo4j"
    & $python -m football_kg.cli neo4j sync --merge
    if ($LASTEXITCODE -ne 0) {
        throw "Neo4j snapshot synchronization failed."
    }
}

$servicePids = [ordered]@{}

Write-Step "Starting FastAPI on port 8000"
if (Test-Http $apiHealthUrl) {
    Write-Host "FastAPI is already running: $apiHealthUrl" -ForegroundColor Green
}
else {
    $apiOutputLog = Join-Path $runtimeRoot "api.log"
    $apiErrorLog = Join-Path $runtimeRoot "api-error.log"
    $apiProcess = Start-Process `
        -FilePath $python `
        -ArgumentList @("-m", "football_kg.api") `
        -WorkingDirectory $projectRoot `
        -WindowStyle Hidden `
        -RedirectStandardOutput $apiOutputLog `
        -RedirectStandardError $apiErrorLog `
        -PassThru
    $servicePids.api = $apiProcess.Id

    if (-not (Wait-Http -Url $apiHealthUrl -TimeoutSeconds 120 -ServiceName "FastAPI")) {
        Show-LogTail $apiErrorLog
        throw "FastAPI failed to start."
    }
}

Write-Step "Preparing React frontend"
if ($null -eq (Get-Command npm.cmd -ErrorAction SilentlyContinue)) {
    throw "npm was not found. Install Node.js first."
}

if (-not (Test-Path (Join-Path $webRoot "node_modules"))) {
    Write-Host "Installing frontend dependencies (first run only)..."
    & npm.cmd install --prefix $webRoot
    if ($LASTEXITCODE -ne 0) {
        throw "npm install failed."
    }
}

Write-Step "Starting React/Vite on port 5173"
if (Test-Http $webUrl) {
    Write-Host "Frontend is already running: $webUrl" -ForegroundColor Green
}
else {
    $webOutputLog = Join-Path $runtimeRoot "web.log"
    $webErrorLog = Join-Path $runtimeRoot "web-error.log"
    $webProcess = Start-Process `
        -FilePath "npm.cmd" `
        -ArgumentList @("run", "dev") `
        -WorkingDirectory $webRoot `
        -WindowStyle Hidden `
        -RedirectStandardOutput $webOutputLog `
        -RedirectStandardError $webErrorLog `
        -PassThru
    $servicePids.web = $webProcess.Id

    if (-not (Wait-Http -Url $webUrl -TimeoutSeconds 45 -ServiceName "React/Vite")) {
        Show-LogTail $webErrorLog
        throw "React/Vite failed to start."
    }
}

if ($servicePids.Count -gt 0) {
    $servicePids | ConvertTo-Json | Set-Content -Encoding UTF8 (Join-Path $runtimeRoot "services.json")
}

Write-Host "`nAll requested services are ready." -ForegroundColor Green
Write-Host "Application : $webUrl"
Write-Host "API docs    : http://127.0.0.1:8000/docs"
if (-not $SkipNeo4j) {
    Write-Host "Neo4j       : $neo4jUrl"
}
Write-Host "Logs        : $runtimeRoot"

if (-not $NoBrowser) {
    Start-Process $webUrl | Out-Null
}
