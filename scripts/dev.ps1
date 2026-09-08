# Genesis dev: start API + web. PowerShell 5.1 compatible.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root = Split-Path -Parent $Root
Set-Location $Root

$api = Start-Process python -ArgumentList "-m","uvicorn","genesis_api.main:app","--reload","--port","8000" -WorkingDirectory "$Root/apps/api" -PassThru
Write-Output "API pid $($api.Id) on http://127.0.0.1:8000"
if (Test-Path "$Root/apps/web/package.json") {
  $web = Start-Process npm -ArgumentList "run","dev" -WorkingDirectory "$Root/apps/web" -PassThru
  Write-Output "Web pid $($web.Id) on http://127.0.0.1:5173"
} else {
  Write-Output "apps/web not scaffolded yet; API only."
}
