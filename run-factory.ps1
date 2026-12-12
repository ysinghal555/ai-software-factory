# Runs the factory through OpenCode. All settings come from .env in this folder.
#
# Event run (problem statement in a file):
#   .\run-factory.ps1 -ProblemFile .\problem.md
# Any slash command (old usage still works):
#   .\run-factory.ps1 "/factory-build <problem statement>"
param(
    [string]$Message = "",
    [string]$ProblemFile = ""
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# 1. Load .env into this process (real env vars already set win)
if (Test-Path ".env") {
    foreach ($line in Get-Content ".env") {
        $t = $line.Trim()
        if (-not $t -or $t.StartsWith("#") -or -not $t.Contains("=")) { continue }
        $k, $v = $t.Split("=", 2)
        $k = $k.Trim(); $v = $v.Trim().Trim('"').Trim("'")
        if (-not (Get-Item "env:$k" -ErrorAction SilentlyContinue)) { Set-Item "env:$k" $v }
    }
}
# Pick up user-level vars too (terminals opened before they were set)
foreach ($name in 'NVIDIA_API_KEY', 'NVIDIA_MODEL') {
    if (-not (Get-Item "env:$name" -ErrorAction SilentlyContinue)) {
        $u = [Environment]::GetEnvironmentVariable($name, 'User')
        if ($u) { Set-Item "env:$name" $u }
    }
}

# 2. Model: FACTORY_OPENCODE_MODEL (provider/model) or nvidia/$NVIDIA_MODEL
$model = $env:FACTORY_OPENCODE_MODEL
if (-not $model) {
    if (-not $env:NVIDIA_MODEL) { throw "Set FACTORY_OPENCODE_MODEL (or NVIDIA_MODEL) in .env" }
    $model = "nvidia/$env:NVIDIA_MODEL"
    $env:FACTORY_OPENCODE_MODEL = $model
}

# 3. Message: event run from a problem file, or the given slash command
if ($ProblemFile) {
    $problemPath = (Resolve-Path $ProblemFile).Path
    New-Item -ItemType Directory -Force "factory\state\trail" | Out-Null
    Copy-Item $problemPath "factory\state\trail\problem.md" -Force
    $Message = "/factory-event $problemPath"
}
if (-not $Message) { throw "Give -ProblemFile <file> or a slash command message" }

# 4. Heartbeat runs on its own, outside the agent (keeps going across restarts)
python factory\core\cli.py board pipeline
python factory\core\cli.py board start

# 5. Run the orchestrator; full output kept for factory-logs/
New-Item -ItemType Directory -Force "factory\state\logs" | Out-Null
$log = "factory\state\logs\opencode-$(Get-Date -Format 'yyyyMMdd-HHmmss').log"
Write-Host "Model: $model | log: $log"
opencode run --standalone --auto --agent factory-orchestrator -m $model $Message 2>&1 | Tee-Object -FilePath $log

# 6. If the agent stopped without finishing, say so on the board (never a fake done)
$status = (Get-Content "factory\state\board.json" -Raw | ConvertFrom-Json).status
if ($status -ne "done") {
    python factory\core\cli.py board status blocked --now "Agent session ended before done; restart needed"
    Write-Host "Agent ended before 'done'. Restart: .\run-factory.ps1 -ProblemFile $ProblemFile"
}
