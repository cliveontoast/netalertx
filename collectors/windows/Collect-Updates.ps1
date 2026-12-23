<#
.SYNOPSIS
    Collects pending updates on this Windows PC and pushes a report to the update receiver.

.DESCRIPTION
    Checks:
      * Windows Update (quality, feature, driver and Defender definition updates), through the
        built-in Windows Update Agent COM API, so nothing extra has to be installed
      * apps with a newer version in winget (Microsoft.WinGet.Client module if installed,
        otherwise the winget command line)
      * whether a reboot is pending

    The report format is described in docs/report-format.md. Works in Windows PowerShell 5.1
    and PowerShell 7.

.PARAMETER ReceiverUrl
    Base URL of the receiver on the Pi, for example http://192.168.1.2:8765. If omitted, the
    value saved in the config file by Install-UpdateTask.ps1 is used.

.PARAMETER Token
    Receiver token. If omitted, the value from the config file is used.

.PARAMETER OutputPath
    Also write the report to this file.

.PARAMETER NoPush
    Don't send the report; print it instead (handy for testing).

.EXAMPLE
    .\Collect-Updates.ps1 -NoPush
#>
[CmdletBinding()]
param(
    [string]$ReceiverUrl,
    [string]$Token,
    [string]$OutputPath,
    [switch]$NoPush,
    [string]$ConfigPath = (Join-Path $env:LOCALAPPDATA 'UpdateChecker\config.json')
)

$ErrorActionPreference = 'Stop'
$CollectorVersion = '0.1.0'
$errors = New-Object System.Collections.ArrayList
$updates = New-Object System.Collections.ArrayList

function Add-CollectorError([string]$Source, [string]$Message) {
    [void]$errors.Add([ordered]@{ source = $Source; message = $Message })
}

function Get-WindowsUpdatePending {
    # Windows Update Agent API: https://learn.microsoft.com/windows/win32/wua_sdk/searching--downloading--and-installing-updates
    $session = New-Object -ComObject Microsoft.Update.Session
    $searcher = $session.CreateUpdateSearcher()
    $result = $searcher.Search("IsInstalled=0 and IsHidden=0")
    foreach ($u in $result.Updates) {
        $categories = @($u.Categories | ForEach-Object { $_.Name })
        $kb = @($u.KBArticleIDs | ForEach-Object { "KB$_" }) -join ','
        $security = ($categories -contains 'Security Updates') -or [bool]$u.MsrcSeverity
        [ordered]@{
            source    = 'windows_update'
            name      = $u.Title
            installed = $null
            available = $(if ($kb) { $kb } else { $null })
            security  = $security
            detail    = (@($categories) + @($(if ($u.MsrcSeverity) { "Severity: $($u.MsrcSeverity)" }))) -join '; '
        }
    }
}

function ConvertFrom-WingetTable([string[]]$Lines) {
    # Parses the table printed by 'winget upgrade'. Columns are found from the header line
    # (the line just above the row of dashes), so it copes with any column widths.
    $Lines = @($Lines | ForEach-Object { ($_ -split "`r")[-1] })   # drop progress-spinner output
    $dash = -1
    for ($i = 0; $i -lt $Lines.Count; $i++) {
        if ($Lines[$i] -match '^-{10,}\s*$') { $dash = $i; break }
    }
    if ($dash -lt 1) { return }
    $header = $Lines[$dash - 1]
    $starts = @()
    foreach ($m in [regex]::Matches($header, '\S+')) { $starts += $m.Index }
    if ($starts.Count -lt 4) { return }
    for ($i = $dash + 1; $i -lt $Lines.Count; $i++) {
        $line = $Lines[$i]
        # The table ends at the first blank line or summary line ("3 upgrades available.").
        # Anything after it (such as pinned packages) is not part of the upgrade list.
        if (-not $line.Trim() -or $line -match '^\d+ \S') { break }
        if ($line.Length -le $starts[2]) { continue }
        $cols = @()
        for ($c = 0; $c -lt $starts.Count; $c++) {
            $from = $starts[$c]
            $to = $(if ($c + 1 -lt $starts.Count) { $starts[$c + 1] } else { $line.Length })
            if ($from -ge $line.Length) { $cols += ''; continue }
            $to = [Math]::Min($to, $line.Length)
            $cols += $line.Substring($from, $to - $from).Trim()
        }
        if (-not $cols[1] -or -not $cols[3]) { continue }
        [ordered]@{
            source    = 'winget'
            name      = $cols[0]
            installed = $cols[2]
            available = $cols[3]
            security  = $null
            detail    = $cols[1]
        }
    }
}

function Get-WingetPending {
    if (Get-Module -ListAvailable -Name Microsoft.WinGet.Client) {
        Import-Module Microsoft.WinGet.Client
        foreach ($p in (Get-WinGetPackage | Where-Object { $_.IsUpdateAvailable })) {
            [ordered]@{
                source    = 'winget'
                name      = $p.Name
                installed = [string]$p.InstalledVersion
                available = [string]@($p.AvailableVersions)[0]
                security  = $null
                detail    = $p.Id
            }
        }
        return
    }
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if (-not $winget) { throw 'winget not found (install App Installer from the Microsoft Store)' }
    $prev = [Console]::OutputEncoding
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    try {
        $out = & $winget.Source upgrade --include-unknown --accept-source-agreements --disable-interactivity 2>&1 |
            ForEach-Object { [string]$_ }
    } finally { [Console]::OutputEncoding = $prev }
    ConvertFrom-WingetTable $out
}

function Test-RebootPending {
    $keys = @(
        'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired',
        'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending'
    )
    foreach ($k in $keys) { if (Test-Path $k) { return $true } }
    return $false
}

function Get-NetworkInfo {
    $macs = @(); $ips = @()
    try {
        foreach ($a in (Get-NetAdapter -Physical | Where-Object Status -eq 'Up')) {
            $macs += ($a.MacAddress -replace '-', ':').ToLower()
            $ips += @(Get-NetIPAddress -InterfaceIndex $a.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue |
                ForEach-Object IPAddress)
        }
    } catch { Add-CollectorError 'network' $_.Exception.Message }
    [ordered]@{ macs = @($macs); ips = @($ips) }
}

function Get-OsInfo {
    $os = Get-CimInstance Win32_OperatingSystem
    $cv = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion'
    $build = "$($os.BuildNumber)"
    if ($null -ne $cv.UBR) { $build = "$build.$($cv.UBR)" }
    [ordered]@{ name = $os.Caption; version = $cv.DisplayVersion; build = $build }
}

# Pure helper used by the main body and by the tests.
function New-UpdateReport($OsInfo, $Network, [bool]$RebootRequired, $Updates, $Errors) {
    [ordered]@{
        schema_version    = 1
        collector_version = $CollectorVersion
        hostname          = $env:COMPUTERNAME
        device_type       = 'windows'
        model             = $null
        collected_at      = (Get-Date).ToString('yyyy-MM-ddTHH:mm:sszzz')
        os                = $OsInfo
        network           = $Network
        reboot_required   = $RebootRequired
        updates           = @($Updates)
        errors            = @($Errors)
    }
}

if ($MyInvocation.InvocationName -eq '.') { return }   # dot-sourced by tests: load functions only

try { foreach ($u in @(Get-WindowsUpdatePending)) { [void]$updates.Add($u) } }
catch { Add-CollectorError 'windows_update' $_.Exception.Message }

try { foreach ($u in @(Get-WingetPending)) { [void]$updates.Add($u) } }
catch { Add-CollectorError 'winget' $_.Exception.Message }

$osInfo = $null
try { $osInfo = Get-OsInfo } catch { Add-CollectorError 'os' $_.Exception.Message }

$report = New-UpdateReport $osInfo (Get-NetworkInfo) (Test-RebootPending) $updates $errors
$json = $report | ConvertTo-Json -Depth 6

if ($OutputPath) { Set-Content -Path $OutputPath -Value $json -Encoding UTF8 }

if ($NoPush) {
    $json
    return
}

if ((-not $ReceiverUrl -or -not $Token) -and (Test-Path $ConfigPath)) {
    $cfg = Get-Content $ConfigPath -Raw | ConvertFrom-Json
    if (-not $ReceiverUrl) { $ReceiverUrl = $cfg.receiver_url }
    if (-not $Token) { $Token = $cfg.token }
}
if (-not $ReceiverUrl -or -not $Token) {
    throw "No receiver configured. Pass -ReceiverUrl and -Token, or run Install-UpdateTask.ps1."
}

$name = ($env:COMPUTERNAME -replace '[^A-Za-z0-9._-]', '-')
$uri = $ReceiverUrl.TrimEnd('/') + "/reports/$name"
$body = [System.Text.Encoding]::UTF8.GetBytes($json)
Invoke-RestMethod -Method Post -Uri $uri -Body $body -ContentType 'application/json; charset=utf-8' `
    -Headers @{ Authorization = "Bearer $Token" } -TimeoutSec 60 -UseBasicParsing | Out-Null
Write-Host "Sent report for $env:COMPUTERNAME ($($updates.Count) pending updates) to $uri"
