# Run as administrator by install.ps1 and uninstall.ps1. Adds or removes the two scheduled tasks.
param(
    [string]$User,
    [string]$Root,
    [switch]$Remove
)
$ErrorActionPreference = 'Stop'
$names = 'Rusuban server', 'Rusuban helper'
try {
    foreach ($n in $names) {
        if (Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue) {
            Stop-ScheduledTask -TaskName $n
            Unregister-ScheduledTask -TaskName $n -Confirm:$false
        }
    }
    if ($Remove) { exit 0 }

    $pythonw = Join-Path $Root 'venv\Scripts\pythonw.exe'
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 100 -RestartInterval (New-TimeSpan -Minutes 1) `
        -MultipleInstances IgnoreNew -StartWhenAvailable

    # Server: starts when the PC does, even if nobody signs in. S4U means no saved Windows password.
    Register-ScheduledTask -TaskName $names[0] -Settings $settings `
        -Description 'Shows whether this PC is on and serves the Rusuban dashboard.' `
        -Action (New-ScheduledTaskAction -Execute $pythonw -Argument "-B `"$Root\app\server.py`"" -WorkingDirectory "$Root\app") `
        -Trigger (New-ScheduledTaskTrigger -AtStartup) `
        -Principal (New-ScheduledTaskPrincipal -UserId $User -LogonType S4U -RunLevel Limited) | Out-Null

    # Helper: runs in your signed-in session, because only that can see the screen.
    Register-ScheduledTask -TaskName $names[1] -Settings $settings `
        -Description 'Shares the screen and input with the Rusuban dashboard.' `
        -Action (New-ScheduledTaskAction -Execute $pythonw -Argument "-B `"$Root\app\helper.py`"" -WorkingDirectory "$Root\app") `
        -Trigger @(
            (New-ScheduledTaskTrigger -AtLogOn -User $User),
            # Checks every 5 minutes and starts it again if it ever stopped
            (New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5))
        ) `
        -Principal (New-ScheduledTaskPrincipal -UserId $User -LogonType Interactive -RunLevel Limited) | Out-Null

    foreach ($n in $names) { Start-ScheduledTask -TaskName $n }
    exit 0
} catch {
    if ($Root) { $_.Exception.Message | Set-Content (Join-Path $Root 'tasks-error.txt') }
    exit 1
}
