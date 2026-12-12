# Builds the Sunset UI page (if needed) and starts the factory console at http://127.0.0.1:8765
param([switch]$Rebuild)
$ErrorActionPreference = "Stop"
$web = Join-Path $PSScriptRoot "web"

# Saved user key is the server default; the page can override it per build
foreach ($n in 'NVIDIA_API_KEY', 'BUILDATHON_LLM_API_KEY') {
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
