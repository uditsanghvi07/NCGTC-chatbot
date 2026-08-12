# Start API + chat widget bound for VS Code / Dev Tunnels port forwarding.
# Share the forwarded URL for the widget port (default 5174) — API is proxied.

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

Write-Host "Starting FastAPI on 0.0.0.0:8000 ..." -ForegroundColor Cyan
$api = Start-Process -PassThru -NoNewWindow -FilePath "$root\.venv\Scripts\python.exe" -ArgumentList @(
  "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"
)

Start-Sleep -Seconds 2

Write-Host "Starting chat widget (Vite host 0.0.0.0) ..." -ForegroundColor Cyan
$widget = Start-Process -PassThru -NoNewWindow -FilePath "npm" -ArgumentList @(
  "run", "dev", "--prefix", "widget", "--", "--host", "0.0.0.0", "--port", "5174"
)

Write-Host ""
Write-Host "Ready for port forwarding:" -ForegroundColor Green
Write-Host "  1. In VS Code: Ports panel → Forward 5174 (set visibility to Public)"
Write-Host "  2. Copy the forwarded HTTPS URL and send it to the other person"
Write-Host "  3. They open that URL — chat, uploads, and API all go through that same link"
Write-Host "  4. Keep widget/.env VITE_API_BASE_URL empty (required for remote uploads)"
Write-Host "  5. Do NOT forward only 8000 — remote browsers cannot use your localhost API"
Write-Host ""
Write-Host "Optional: also forward 5173 for admin (npm run dev --prefix admin -- --host 0.0.0.0)"
Write-Host "Press Ctrl+C in this window is not enough — stop PIDs below when done:"
Write-Host "  API PID=$($api.Id)  Widget PID=$($widget.Id)"

Wait-Process -Id $api.Id, $widget.Id
