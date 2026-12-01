param([int]$MaxRoutes = 0)
$ErrorActionPreference = "Stop"
if ($MaxRoutes -lt 0) { throw 'MaxRoutes must be zero or positive.' }
$python = Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe'
$launcher = Join-Path $PSScriptRoot 'src\cn_launcher.py'
$argsList = @('"'+$launcher+'"')
if ($MaxRoutes -gt 0) { $argsList += @('--max-routes', [string]$MaxRoutes) }
Start-Process -FilePath $python -ArgumentList $argsList -WorkingDirectory $PSScriptRoot -WindowStyle Hidden
