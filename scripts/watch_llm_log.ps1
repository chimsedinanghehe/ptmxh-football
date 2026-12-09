$projectRoot = Split-Path -Parent $PSScriptRoot
$logPath = if ($env:CHAT_LLM_LOG) { $env:CHAT_LLM_LOG } else { Join-Path $projectRoot "outputs\logs\llm.log" }

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$Host.UI.RawUI.WindowTitle = "LLM log - $logPath"

if (-not (Test-Path $logPath)) {
    New-Item -ItemType Directory -Force -Path (Split-Path $logPath) | Out-Null
    New-Item -ItemType File -Path $logPath | Out-Null
}

Write-Host "Dang theo doi $logPath (Ctrl+C de thoat)" -ForegroundColor Cyan
Write-Host ("-" * 70)
Get-Content -LiteralPath $logPath -Tail 40 -Wait -Encoding UTF8
