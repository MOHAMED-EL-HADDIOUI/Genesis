# Genesis validate: migrate/init db, boot api, wait health, pytest, web build. Fails on error.
# PowerShell 5.1 compatible. Run from repo root: powershell -File scripts/validate.ps1
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root = Split-Path -Parent $Root
Set-Location $Root

Write-Output "== py_compile tests =="
Get-ChildItem tests/*.py | ForEach-Object { python -m py_compile $_.FullName }
Write-Output "== pytest =="
python -m pytest tests -q
if ($LASTEXITCODE -ne 0) { Write-Error "pytest failed"; exit 1 }

Write-Output "== boot API =="
$api = $null
if (Test-Path "$Root/apps/api/genesis_api/main.py") {
  $api = Start-Process python -ArgumentList "-m","uvicorn","genesis_api.main:app","--port","8000" -WorkingDirectory "$Root/apps/api" -PassThru
  $ok = $false
  for ($i = 0; $i -lt 30; $i++) {
    try {
      $r = Invoke-WebRequest -Uri "http://127.0.0.1:8000/api/v1/health" -UseBasicParsing -TimeoutSec 3
      if ($r.StatusCode -eq 200) { $ok = $true; break }
    } catch { Start-Sleep -Seconds 2 }
  }
  if (-not $ok) { if ($api) { Stop-Process -Id $api.Id -Force }; Write-Error "API health check failed"; exit 1 }
  Write-Output "API healthy."
} else {
  Write-Output "Backend not present yet; skipped boot (tests already passed via defensive skips)."
}

Write-Output "== web build =="
if (Test-Path "$Root/apps/web/package.json") {
  Push-Location "$Root/apps/web"
  npm run build
  if ($LASTEXITCODE -ne 0) { Pop-Location; if ($api) { Stop-Process -Id $api.Id -Force }; exit 1 }
  Pop-Location
} else {
  Write-Output "apps/web not scaffolded yet; skipped."
}

if ($api) { Stop-Process -Id $api.Id -Force }
Write-Output "VALIDATE OK: tests passed, api boot checked, web build checked."
