# Makes the dashboard reachable from your own devices through Tailscale.
# It uses "serve", which is private to your Tailscale account. It never uses "funnel", which is public.
$config = Join-Path $env:LOCALAPPDATA 'Rusuban\data\config.json'
if (-not (Test-Path $config)) { Write-Host 'Run Install.bat first.' -ForegroundColor Red; exit 1 }
$port = (Get-Content $config -Raw | ConvertFrom-Json).port

$ts = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
if (-not (Test-Path $ts)) {
    Write-Host 'Tailscale is not installed on this PC yet.' -ForegroundColor Yellow
    Write-Host 'Opening the download page. Install it, sign in, then run this file again.'
    Start-Process 'https://tailscale.com/download/windows'
    exit 1
}

$state = & $ts status --json | Out-String | ConvertFrom-Json
if ($state.BackendState -ne 'Running') {
    Write-Host 'Open Tailscale from the Start menu, sign in, then run this file again.' -ForegroundColor Yellow
    exit 1
}

# Without this, Tailscale disconnects whenever nobody is signed in to Windows
& $ts set --unattended=true
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Could not turn on "Run unattended". Right-click the Tailscale icon near the clock, then Preferences, and tick it there.' -ForegroundColor Yellow
}

Write-Host 'If a link appears below, open it and turn on HTTPS. This window waits for you.'
& $ts serve --bg $port
if ($LASTEXITCODE -ne 0) {
    Write-Host 'That did not work. Try right-clicking this file and choosing "Run as administrator".' -ForegroundColor Red
    exit 1
}

$address = 'https://' + $state.Self.DNSName.TrimEnd('.')
Write-Host ''
Write-Host 'Ready. On your phone, install Tailscale, sign in with the same account, then open:' -ForegroundColor Green
Write-Host ''
Write-Host "    $address" -ForegroundColor Green
Write-Host ''
Write-Host 'Add it to your Home Screen so it opens like an app.'
