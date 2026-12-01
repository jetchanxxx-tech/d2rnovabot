param([switch]$Preflight, [switch]$Start, [ValidateRange(0,100000)][int]$MaxRoutes = 0)
$ErrorActionPreference = "Stop"
Push-Location $PSScriptRoot
try {
    $python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
    if (-not (Test-Path -LiteralPath $python)) { throw "CN Python environment missing" }
    if ($Preflight) { & $python -X utf8 tools\cn_preflight.py }
    elseif ($Start) {
        if ($MaxRoutes -gt 0) { & $python -u -X utf8 src\main.py --start --max-routes $MaxRoutes }
        else { & $python -u -X utf8 src\main.py --start }
    }
    else {
        if ($MaxRoutes -gt 0) { & $python -u -X utf8 src\main.py --max-routes $MaxRoutes }
        else { & $python -u -X utf8 src\main.py }
    }
    if ($LASTEXITCODE -ne 0) { throw "Botty CN exited with code $LASTEXITCODE" }
} finally { Pop-Location }
