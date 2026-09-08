# Genesis demo: register user, create restaurant-SaaS project, run pipeline, poll COMPLETED.
# PowerShell 5.1 compatible.
$ErrorActionPreference = "Stop"
$Api = "http://127.0.0.1:8000"
$Email = "demo@example.com"
$Pass = "Passw0rd!"

function Post-Json($url, $obj, $token) {
  $body = $obj | ConvertTo-Json -Depth 6
  $h = @{ "Content-Type" = "application/json" }
  if ($token) { $h["Authorization"] = "Bearer $token" }
  return Invoke-RestMethod -Uri $url -Method Post -Headers $h -Body $body
}

try { $reg = Post-Json "$Api/api/v1/auth/register" @{ email = $Email; password = $Pass; org_name = "demo-org" } $null }
catch { $reg = Post-Json "$Api/api/v1/auth/login" @{ email = $Email; password = $Pass } $null }
$token = $reg.token
if (-not $token) { $token = $reg.data.token }
Write-Output "token acquired for $Email"

$proj = Post-Json "$Api/api/v1/projects" @{ name = "restaurant-saas"; idea = "Build a SaaS platform for managing restaurants, with authentication, subscriptions, dashboards, team management and analytics." } $token
$pid = $proj.id
if (-not $pid) { $pid = $proj.data.id }
Write-Output "project $pid created"

Post-Json "$Api/api/v1/projects/$pid/run" @{} $token | Out-Null
Write-Output "pipeline started; polling..."
$done = $false
for ($i = 0; $i -lt 60; $i++) {
  $h = @{ Authorization = "Bearer $token" }
  $p = Invoke-RestMethod -Uri "$Api/api/v1/projects/$pid" -Headers $h
  $st = $p.status
  if (-not $st) { $st = $p.data.status }
  Write-Output "status: $st"
  if ("$st" -eq "COMPLETED") { $done = $true; break }
  Start-Sleep -Seconds 3
}
if ($done) { Write-Output "DEMO OK: project COMPLETED. API: $Api  Web: http://127.0.0.1:5173" }
else { Write-Error "Demo timed out waiting for COMPLETED" }
