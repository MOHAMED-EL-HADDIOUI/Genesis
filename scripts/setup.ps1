# Genesis setup (PowerShell 5.1 compatible). Run from repo root.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root = Split-Path -Parent $Root
Set-Location $Root

function Check-Cmd($name) {
  $c = Get-Command $name -ErrorAction SilentlyContinue
  if (-not $c) { Write-Error "Missing required command: $name"; exit 1 }
  Write-Output "$name -> $($c.Source)"
}

Check-Cmd python
Check-Cmd node
Check-Cmd npm

if (Test-Path "apps/api/requirements.txt") {
  python -m pip install -r apps/api/requirements.txt
} else {
  Write-Output "apps/api/requirements.txt not present yet (backend worker pending); skipping pip install."
}

if (Test-Path "apps/web/package.json") {
  Push-Location apps/web
  npm install
  Pop-Location
} else {
  Write-Output "apps/web/package.json not present yet; skipping npm install."
}

if ((Test-Path ".env.example") -and (-not (Test-Path ".env"))) {
  Copy-Item ".env.example" ".env"
  Write-Output "Copied .env.example -> .env"
}
if ((Test-Path "apps/web/.env.example") -and (-not (Test-Path "apps/web/.env"))) {
  Copy-Item "apps/web/.env.example" "apps/web/.env"
  Write-Output "Copied apps/web .env example."
}
Write-Output "Setup complete."
