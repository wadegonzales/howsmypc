$dest = Join-Path $env:LOCALAPPDATA 'Rusuban'
if ((Read-Host "Remove Rusuban, its password and its history from this PC? (y/n)") -notlike 'y*') { exit 0 }

$tasks = Join-Path $PSScriptRoot 'tasks.ps1'
$p = Start-Process powershell -Verb RunAs -Wait -PassThru -WindowStyle Hidden `
    -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$tasks`" -Remove"
if (-not $p -or $p.ExitCode -ne 0) { Write-Host 'Could not remove the scheduled tasks. Nothing else was changed.' -ForegroundColor Red; exit 1 }

$ts = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
if (Test-Path $ts) { & $ts serve --https=443 off }

Remove-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'Rusuban' -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe'" |
    Where-Object { $_.CommandLine -like "*$dest\app\*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 2
if (Test-Path $dest) { Remove-Item $dest -Recurse -Force }
Write-Host 'Removed. Tailscale and Python are still installed.' -ForegroundColor Green
