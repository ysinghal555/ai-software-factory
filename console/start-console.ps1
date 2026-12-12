# Builds the Sunset UI page (if needed) and starts the factory console at http://127.0.0.1:8765
param([switch]$Rebuild)
$ErrorActionPreference = "Stop"
$web = Join-Path $PSScriptRoot "web"

# Saved user key is the server default; the page can override it per build
# Model keys and progress-board settings (runs started from the page report to the board)
foreach ($n in 'NVIDIA_API_KEY', 'BUILDATHON_LLM_API_KEY', 'OPENROUTER_API_KEY', 'FACTORY_FLOOR_URL', 'FACTORY_FLOOR_TOKEN', 'SUNSET_REGISTRY', 'FACTORY_HEARTBEAT') {
    if (-not (Get-Item "env:$n" -ErrorAction SilentlyContinue)) { $v = [Environment]::GetEnvironmentVariable($n, 'User'); if ($v) { Set-Item "env:$n" $v } }
}

if ($Rebuild -or -not (Test-Path (Join-Path $web "dist\index.html"))) {
    Push-Location $web
    if (-not (Test-Path "node_modules")) { npm install --no-audit --no-fund }
    npx vite build
    Pop-Location
}

Write-Host "Factory console: http://127.0.0.1:8765"
python (Join-Path $PSScriptRoot "api\main.py") 8765
