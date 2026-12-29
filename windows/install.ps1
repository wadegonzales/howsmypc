# Installs Rusuban for the current Windows user. Safe to run again to update.
$ErrorActionPreference = 'Stop'
$source = Split-Path -Parent $PSScriptRoot
$dest = Join-Path $env:LOCALAPPDATA 'Rusuban'

function Say($text) { Write-Host ''; Write-Host $text -ForegroundColor Yellow }

# Returns the path of a Python 3.10+ from python.org or winget. The Microsoft
# Store version is skipped because it can't start before you sign in.
function Find-Python {
    $tries = @()
    $launchers = @('py.exe', (Join-Path $env:LOCALAPPDATA 'Programs\Python\Launcher\py.exe'), 'C:\Windows\py.exe')
    foreach ($l in $launchers) {
        if (Get-Command $l -ErrorAction SilentlyContinue) { $tries += , @($l, '-3') }
    }
    foreach ($dir in @((Join-Path $env:LOCALAPPDATA 'Programs\Python'), $env:ProgramFiles)) {
        Get-ChildItem -Path $dir -Filter 'Python3*' -Directory -ErrorAction SilentlyContinue |
            Sort-Object Name -Descending |
            ForEach-Object { $tries += , @((Join-Path $_.FullName 'python.exe')) }
    }
    if (Get-Command 'python.exe' -ErrorAction SilentlyContinue) { $tries += , @('python.exe') }

    foreach ($t in $tries) {
        try {
            $exe = $t[0]
            $rest = @($t | Select-Object -Skip 1) + @('-c', 'import sys; print(sys.executable if sys.version_info >= (3, 10) else 0)')
            $path = (& $exe $rest | Select-Object -Last 1)
            if ($path -and $path -ne '0' -and $path -notlike '*WindowsApps*' -and (Test-Path $path)) { return $path }
        } catch { }
    }
    return $null
}

try {
    Say '1 of 5  Looking for Python'
    $python = Find-Python
    if (-not $python) {
        if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
            throw 'Python is missing. Install it from https://www.python.org/downloads/ and run Install.bat again.'
        }
        if ((Read-Host 'Python is needed and is not installed. Install it now? (y/n)') -notlike 'y*') { throw 'Stopped. Nothing was installed.' }
        & winget install --exact --id Python.Python.3.12 --source winget
        $python = Find-Python
        if (-not $python) { throw 'Python was installed but not found yet. Close this window and run Install.bat again.' }
    }
    Write-Host "Using $python"

    Say '2 of 5  Copying files'
    # Stop a running copy first, so its files can be replaced
    Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe'" |
        Where-Object { $_.CommandLine -like "*$dest\app\*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    New-Item -ItemType Directory -Force -Path $dest | Out-Null
    foreach ($folder in 'app', 'web') {
        $target = Join-Path $dest $folder
        if (Test-Path $target) { Remove-Item $target -Recurse -Force }
        Copy-Item (Join-Path $source $folder) $target -Recurse
    }

    Say '3 of 5  Installing what it needs (about a minute)'
    $venv = Join-Path $dest 'venv'
    $venvPython = Join-Path $venv 'Scripts\python.exe'
    if (-not (Test-Path $venvPython)) {
        & $python -m venv $venv
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python environment.' }
    }
    & $venvPython -m pip install --quiet --disable-pip-version-check -r (Join-Path $dest 'app\requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw 'Could not download the Python packages. Check your internet and run Install.bat again.' }

    Say '4 of 5  Name and password'
    & $venvPython (Join-Path $dest 'app\setup.py')
    if ($LASTEXITCODE -ne 0) { throw 'Setup was not finished.' }

    Say '5 of 5  Starting with Windows (Windows will ask for permission)'
    $user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    $tasks = Join-Path $PSScriptRoot 'tasks.ps1'
    $line = "-NoProfile -ExecutionPolicy Bypass -File `"$tasks`" -User `"$user`" -Root `"$dest`""
    $p = Start-Process powershell -Verb RunAs -Wait -PassThru -WindowStyle Hidden -ArgumentList $line
    if ($p.ExitCode -ne 0) {
        $why = Get-Content (Join-Path $dest 'tasks-error.txt') -ErrorAction SilentlyContinue
        throw "Could not set it to start with Windows. $why"
    }

    $port = (Get-Content (Join-Path $dest 'data\config.json') -Raw | ConvertFrom-Json).port
    $up = $false
    for ($i = 0; $i -lt 20 -and -not $up; $i++) {
        Start-Sleep -Seconds 1
        try { Invoke-RestMethod "http://127.0.0.1:$port/api/me" -TimeoutSec 3 | Out-Null; $up = $true } catch { }
    }
    if (-not $up) { throw "It was installed but did not start. Look in $dest\data\server.log for the reason" }

    # Second way to start the screen part when you sign in, in case Windows skips the task
    $pythonw = Join-Path $venv 'Scripts\pythonw.exe'
    $helper = Join-Path $dest 'app\helper.py'
    Set-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'Rusuban' -Value "`"$pythonw`" -B `"$helper`""

    Write-Host 'Checking that the screen can be shown...'
    $token = (Get-Content (Join-Path $dest 'data\config.json') -Raw | ConvertFrom-Json).helper_token
    function Wait-Screen($seconds) {
        for ($i = 0; $i -lt $seconds; $i++) {
            try {
                $s = Invoke-RestMethod "http://127.0.0.1:$port/ws/helper/state" -Headers @{ 'X-Helper-Token' = $token } -TimeoutSec 3
                if ($s.connected) { return $true }
            } catch { }
            Start-Sleep -Seconds 1
        }
        return $false
    }
    $screen = Wait-Screen 12
    if (-not $screen) {
        Write-Host 'The scheduled task did not start it. Starting it directly...'
        Start-Process $pythonw -ArgumentList "-B `"$helper`"" -WorkingDirectory (Join-Path $dest 'app')
        $screen = Wait-Screen 15
    }
    if (-not $screen) {
        Write-Host ''
        Write-Host 'The screen part is not starting. Take a screenshot of everything below:' -ForegroundColor Red
        Write-Host '--------------------------------------------------------------'
        & $venvPython --version
        Get-ScheduledTaskInfo -TaskName 'Rusuban helper' -ErrorAction SilentlyContinue |
            Format-List LastRunTime, LastTaskResult | Out-String | Write-Host
        foreach ($f in 'helper-error.txt', 'helper.log') {
            $path = Join-Path $dest "data\$f"
            if (Test-Path $path) { Write-Host "[$f]"; Get-Content $path -Tail 25 } else { Write-Host "[$f] does not exist" }
        }
        exit 1
    }

    Write-Host ''
    Write-Host "Rusuban is running and can show the screen. Open http://localhost:$port on this PC to try it." -ForegroundColor Green
    Write-Host 'Next: double-click "Connect phone.bat" to reach it from outside.' -ForegroundColor Green
} catch {
    Write-Host ''
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
