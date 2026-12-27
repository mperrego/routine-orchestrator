# run.ps1 -- routine-orchestrator's test launcher. Written 2026-12-27 from ecosystem-core templates/run.ps1.template
# (Standards Rule 35, Fast test runs); the project's own file from here on. The app itself starts with bootstrap.py.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File run.ps1 -Test                  # affected tests, or full when due
#   powershell -NoProfile -ExecutionPolicy Bypass -File run.ps1 -Test -Full            # every test
#   powershell -NoProfile -ExecutionPolicy Bypass -File run.ps1 -Test -Full -Why batch # ...and why (recorded)
#   powershell -NoProfile -ExecutionPolicy Bypass -File run.ps1 -Test -TaskDone 4.87   # count a finished task
#   powershell -NoProfile -ExecutionPolicy Bypass -File run.ps1 -Test -MaxWorkers 2    # cap the parallel workers
#   powershell -NoProfile -ExecutionPolicy Bypass -File run.ps1 -Test -Report          # the latest timing log
#   powershell -NoProfile -ExecutionPolicy Bypass -File run.ps1 -Test tests\test_x.py  # a narrowed run
#   powershell -NoProfile -ExecutionPolicy Bypass -File run.ps1 -Test -Pytest "-k name --tb=short"
#
# -Why names why a full run happens (batch, phase_close, hard_stop, asked; the timing log records it).
# -TaskDone counts a finished task toward the batch: only for a project whose config/test_runner.json
# sets "full_run_policy": "batch" (Rule 35, Michael's D of 2026-12-12; the runner refuses it otherwise).
#
# Test paths go loose after -Test; pytest's own flags go in ONE -Pytest string, split on spaces. A bare
# "--" cannot be used: under powershell -File it is read as a parameter with an empty name (found
# 2026-12-07 by shared_utils/tests/test_test_runner.py).
#
# -Test calls the ONE shared runner, $env:ECOSYSTEM_CORE_PATH\shared_utils\test_runner.py, with this
# project's settings (config/test_runner.json: the shared-file list, the worker cap, when affected runs
# start). Run -Full before every hard stop that asks the owner something and at every phase close; the
# runner itself runs full on a computer's first run and whenever a shared file changed. Its record lives
# in %LOCALAPPDATA%\<project>\test_runs, never in this folder or in Google Drive.
#
# -Python names the interpreter: by default this computer's own venv, which bootstrap.py builds. A venv built
# before 2026-12-27 has no pytest-xdist yet: install requirements.txt into it once, or pass -Python python.
# PositionalBinding off: PowerShell must not bind a loose test path to -Python.
[CmdletBinding(PositionalBinding = $false)]
param(
    [switch]$Test,
    [switch]$Full,
    [switch]$Report,
    [int]$MaxWorkers = 0,
    [string]$Why = "",
    [string]$TaskDone = "",
    [string]$Python = (Join-Path $env:LOCALAPPDATA "routine-orchestrator\venv\Scripts\python.exe"),
    [string]$Pytest = "",
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$Rest
)

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

if ($Test) {
    if (-not $env:ECOSYSTEM_CORE_PATH) {
        Write-Error "ECOSYSTEM_CORE_PATH is not set: the shared test runner lives in ecosystem-core."
        exit 2
    }
    $runner = Join-Path $env:ECOSYSTEM_CORE_PATH "shared_utils\test_runner.py"
    $runnerArgs = @($runner, "--project-root", $PSScriptRoot)
    if ($Full) { $runnerArgs += "--full" }
    if ($Report) { $runnerArgs += "--report" }
    if ($Why) { $runnerArgs += @("--why", $Why) }
    if ($TaskDone) { $runnerArgs += @("--task-done", $TaskDone) }
    if ($MaxWorkers -gt 0) { $runnerArgs += @("--max-workers", "$MaxWorkers") }
    $extra = @($Rest | Where-Object { $_ }) + @($Pytest -split "\s+" | Where-Object { $_ })
    if ($extra.Count -gt 0) { $runnerArgs += "--"; $runnerArgs += $extra }
    & $Python @runnerArgs
    exit $LASTEXITCODE
}

Write-Host "Usage: run.ps1 -Test [-Full [-Why batch|phase_close|hard_stop|asked]] [-Report] [-TaskDone ID] [-MaxWorkers N] [test paths] [-Pytest `"<pytest flags>`"]"
exit 0
