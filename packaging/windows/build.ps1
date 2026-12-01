param(
    [string]$ISCC = "",
    [string]$ReleaseDir = "",
    [string]$TesseractDir = "C:\Program Files\Tesseract-OCR",
    [switch]$SkipFreeze
)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
if (-not $ReleaseDir) { $ReleaseDir = Join-Path $root 'dist\BottyCN-0.2.4-cn.20261202.1' }
if (-not $ISCC) { $ISCC = Join-Path $root 'runtime\build-tools\InnoSetup\ISCC.exe' }
if (-not (Test-Path -LiteralPath $ISCC)) { throw 'Inno Setup compiler missing. Pass -ISCC with its full path.' }
$python = Join-Path $root 'botty-cn\.venv\Scripts\python.exe'
$buildArgs = @((Join-Path $PSScriptRoot 'build_release.py'), '--release-dir', $ReleaseDir, '--tesseract-dir', $TesseractDir)
if ($SkipFreeze) { $buildArgs += '--skip-freeze' }
Push-Location $root
try {
    & $python @buildArgs
    if ($LASTEXITCODE -ne 0) { throw 'Freeze/staging failed.' }
    $app = Join-Path $ReleaseDir 'app\BottyCN'
    & (Join-Path $app 'BottyCN-Console.exe') --diagnose --report (Join-Path $ReleaseDir 'frozen-diagnostic.json')
    if ($LASTEXITCODE -ne 0) { throw 'Frozen diagnostic failed; installer build refused.' }
    & $ISCC ('/DStageDir='+$app) ('/DOutputRoot='+$ReleaseDir) (Join-Path $PSScriptRoot 'BottyCN.iss')
    if ($LASTEXITCODE -ne 0) { throw 'Installer compilation failed.' }
    Copy-Item -LiteralPath (Join-Path $root 'docs\安装版使用说明.md') -Destination (Join-Path $ReleaseDir '使用说明.md')
    Copy-Item -LiteralPath (Join-Path $root 'docs\安装版使用说明.html') -Destination (Join-Path $ReleaseDir '使用说明.html')
    Get-ChildItem -LiteralPath $ReleaseDir -Filter '*-Setup.exe' | Get-FileHash -Algorithm SHA256 | Format-List
} finally { Pop-Location }
