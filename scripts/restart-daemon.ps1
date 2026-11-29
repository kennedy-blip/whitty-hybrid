# Whitty Hybrid - restart the daemon and PROVE it picked up new code.
#
#   .\scripts\restart-daemon.ps1
#
# A git pull changes files on disk but the running python process keeps the old
# code in memory. This stops the task, kills anything still holding port 8765,
# starts it again and then reads /health so you can see the build string.
param(
  [int]$Port = 8765,
  [string]$TaskName = "WhittyHybridDaemon"
)

$ErrorActionPreference = "Continue"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

Write-Host ""
Write-Host "  Whitty Hybrid - restart daemon" -ForegroundColor Cyan

if (Get-Command Stop-ScheduledTask -ErrorAction SilentlyContinue) {
  $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
  if ($task) {
    Write-Host "  stopping task $TaskName" -ForegroundColor DarkGray
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
  } else {
    Write-Host "  ! task '$TaskName' not found - run .\scripts\install-service.ps1 -StartNow -Elevate" -ForegroundColor Yellow
  }
}

Start-Sleep -Seconds 2

# Anything still listening is an orphaned python process holding the old code.
$listeners = @()
try {
  $listeners = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
} catch { }
foreach ($l in $listeners) {
  $procId = $l.OwningProcess
  $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
  if ($proc) {
    Write-Host "  killing orphan $($proc.ProcessName) (PID $procId) still holding port $Port" -ForegroundColor Yellow
    Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
  }
}
Start-Sleep -Seconds 2

if (Get-Command Start-ScheduledTask -ErrorAction SilentlyContinue) {
  $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
  if ($task) {
    Write-Host "  starting task $TaskName" -ForegroundColor DarkGray
    Start-ScheduledTask -TaskName $TaskName
  }
} else {
  # no scheduled task: start it detached so this window can close
  $py = Join-Path $root "daemon\.venv\Scripts\pythonw.exe"
  if (-not (Test-Path -LiteralPath $py)) { $py = Join-Path $root "daemon\.venv2\Scripts\pythonw.exe" }
  if (Test-Path -LiteralPath $py) {
    Write-Host "  starting daemon directly (pythonw)" -ForegroundColor DarkGray
    Start-Process -FilePath $py -ArgumentList "main.py" -WorkingDirectory (Join-Path $root "daemon") -WindowStyle Hidden
  } else {
    Write-Host "  X no pythonw.exe found - run .\scripts\activate.ps1 first" -ForegroundColor Red
    exit 1
  }
}

Write-Host "  waiting for the daemon to answer ..." -ForegroundColor DarkGray
$health = $null
for ($i = 0; $i -lt 15; $i++) {
  Start-Sleep -Seconds 2
  try {
    $health = Invoke-RestMethod -Uri "http://localhost:$Port/health" -TimeoutSec 4
    break
  } catch { }
}

if (-not $health) {
  Write-Host "  X no answer on http://localhost:$Port/health" -ForegroundColor Red
  Write-Host "    Daemon log tail:" -ForegroundColor Yellow
  $log = Join-Path $root "daemon\daemon.log"
  if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log -Tail 20 | ForEach-Object { Write-Host "      $_" -ForegroundColor DarkGray } }
  Write-Host "    Or run it in the foreground to see the error:" -ForegroundColor Yellow
  Write-Host "      cd $root\daemon" -ForegroundColor White
  Write-Host "      .\.venv\Scripts\python.exe main.py" -ForegroundColor White
  exit 1
}

Write-Host ""
Write-Host "  daemon answered:" -ForegroundColor Green
$health | ConvertTo-Json -Compress | Write-Host "    $_" -ForegroundColor DarkGray

$required = @("connect_wifi", "network_state", "network_doctor", "open_captive_portal", "wifi_saved_passwords")
$tools = @()
if ($health.PSObject.Properties.Name -contains "tools") { $tools = @($health.tools) }
$missing = $required | Where-Object { $tools -notcontains $_ }

Write-Host ""
if (-not ($health.PSObject.Properties.Name -contains "build")) {
  Write-Host "  X STILL OLD CODE - /health has no build field." -ForegroundColor Red
  Write-Host "    The process that answered is not the one this task started." -ForegroundColor Yellow
  Write-Host "    Check:  Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | Select ProcessId,CommandLine" -ForegroundColor White
  exit 1
}
Write-Host "  build: $($health.build)" -ForegroundColor Green
if ($missing.Count -gt 0) {
  Write-Host "  ! build is current but these tools are missing: $($missing -join ', ')" -ForegroundColor Yellow
} else {
  Write-Host "  all expected tools are present" -ForegroundColor Green
}
if ($health.PSObject.Properties.Name -contains "elevated") {
  if ($health.elevated) {
    Write-Host "  elevated: yes (Wi-Fi passwords readable)" -ForegroundColor Green
  } else {
    Write-Host "  elevated: NO - Wi-Fi passwords will be withheld." -ForegroundColor Yellow
    Write-Host "    Fix: .\scripts\install-service.ps1 -StartNow -Elevate" -ForegroundColor White
  }
}
Write-Host "  local console: http://localhost:$Port" -ForegroundColor DarkGray
Write-Host ""
