<#
.SYNOPSIS
    Sets up the daily update check on this Windows PC.

.DESCRIPTION
    * Copies Collect-Updates.ps1 to %LOCALAPPDATA%\UpdateChecker
    * Saves the receiver URL and token there (config.json, readable only by you)
    * Creates a scheduled task "Update Checker" that runs every day at -At and at logon,
      as the current user. It runs as you rather than SYSTEM because winget only works in a
      user session. If the PC is off at the set time, the task runs when it is next on.
    * Runs the check once straight away so you can see it working

.EXAMPLE
    .\Install-UpdateTask.ps1 -ReceiverUrl http://192.168.1.2:8765 -Token (Get-Content .\token.txt)

.EXAMPLE
    .\Install-UpdateTask.ps1 -Uninstall
#>
[CmdletBinding(DefaultParameterSetName = 'Install')]
param(
    [Parameter(Mandatory, ParameterSetName = 'Install')][string]$ReceiverUrl,
    [Parameter(Mandatory, ParameterSetName = 'Install')][string]$Token,
    [Parameter(ParameterSetName = 'Install')][string]$At = '07:00',
    [Parameter(ParameterSetName = 'Install')][switch]$InstallWingetModule,
    [Parameter(ParameterSetName = 'Uninstall')][switch]$Uninstall
)

$ErrorActionPreference = 'Stop'
$TaskName = 'Update Checker'
$InstallDir = Join-Path $env:LOCALAPPDATA 'UpdateChecker'

if ($Uninstall) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Remove-Item -Recurse -Force $InstallDir -ErrorAction SilentlyContinue
    Write-Host "Removed the '$TaskName' task and $InstallDir"
    return
}

New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
Copy-Item -Force (Join-Path $PSScriptRoot 'Collect-Updates.ps1') $InstallDir
# Scripts from a downloaded ZIP are marked as coming from the internet; clear that mark on our copy.
Unblock-File -Path (Join-Path $InstallDir 'Collect-Updates.ps1') -ErrorAction SilentlyContinue

$configPath = Join-Path $InstallDir 'config.json'
[ordered]@{ receiver_url = $ReceiverUrl; token = $Token } | ConvertTo-Json | Set-Content -Path $configPath -Encoding UTF8
# Limit the config file (it holds the token) to the current user.
& icacls $configPath /inheritance:r /grant:r "$($env:USERNAME):(R,W)" | Out-Null

if ($InstallWingetModule -and -not (Get-Module -ListAvailable -Name Microsoft.WinGet.Client)) {
    Install-Module Microsoft.WinGet.Client -Scope CurrentUser -Force
}

$script = Join-Path $InstallDir 'Collect-Updates.ps1'
$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`""
$triggers = @(
    (New-ScheduledTaskTrigger -Daily -At $At),
    (New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME")
)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $triggers -Settings $settings `
    -Principal $principal -Description 'Daily check for Windows and app updates; sends the result to the update receiver.' `
    -Force | Out-Null
Write-Host "Scheduled '$TaskName' daily at $At and at logon."

Write-Host 'Running the first check now (Windows Update can take a few minutes)...'
& $script
