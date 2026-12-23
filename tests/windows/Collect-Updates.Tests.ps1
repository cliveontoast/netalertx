# Plain assertions (no Pester needed). Run with:  pwsh -NoProfile -File tests/windows/Collect-Updates.Tests.ps1
$ErrorActionPreference = 'Stop'
if (-not $env:LOCALAPPDATA) { $env:LOCALAPPDATA = [IO.Path]::GetTempPath() }   # so the script can load off Windows
if (-not $env:COMPUTERNAME) { $env:COMPUTERNAME = 'TESTPC' }
. (Join-Path $PSScriptRoot '..\..\collectors\windows\Collect-Updates.ps1')

$failures = 0
function Assert-Equal($Expected, $Actual, [string]$What) {
    if ($Expected -ne $Actual) { Write-Host "FAIL: $What - expected '$Expected', got '$Actual'"; $script:failures++ }
    else { Write-Host "ok:   $What" }
}

$sample = @(
    "   - `r   \ `r",
    'Name                               Id                           Version      Available    Source',
    '------------------------------------------------------------------------------------------------',
    'Mozilla Firefox (x64 en-US)        Mozilla.Firefox              132.0.2      133.0        winget',
    'Microsoft Visual Studio Code       Microsoft.VisualStudioCode   1.95.3       1.96.2       winget',
    '7-Zip 24.08 (x64)                  7zip.7zip                    24.08        24.09        winget',
    '3 upgrades available.',
    '',
    'The following packages have an upgrade available, but require explicit targeting for upgrade:',
    'Name                               Id                           Version      Available    Source',
    '------------------------------------------------------------------------------------------------',
    'Some Pinned App                    Pinned.App                   1.0          2.0          winget'
)
$rows = @(ConvertFrom-WingetTable $sample)
Assert-Equal 3 $rows.Count 'winget table: three upgrade rows, pinned table ignored'
Assert-Equal 'Mozilla Firefox (x64 en-US)' $rows[0].name 'winget table: name'
Assert-Equal 'Mozilla.Firefox' $rows[0].detail 'winget table: id'
Assert-Equal '132.0.2' $rows[0].installed 'winget table: installed version'
Assert-Equal '133.0' $rows[0].available 'winget table: available version'
Assert-Equal '24.09' $rows[2].available 'winget table: last row'

$none = @(ConvertFrom-WingetTable @('No installed package found matching input criteria.'))
Assert-Equal 0 $none.Count 'winget table: nothing to upgrade'

$report = New-UpdateReport ([ordered]@{ name = 'Windows 11 Pro'; version = '24H2'; build = '26100.2605' }) `
    ([ordered]@{ macs = @('aa:bb:cc:dd:ee:ff'); ips = @('192.168.1.20') }) $true $rows @()
$json = $report | ConvertTo-Json -Depth 6
$back = $json | ConvertFrom-Json
Assert-Equal 1 $back.schema_version 'report: schema version'
Assert-Equal 'windows' $back.device_type 'report: device type'
Assert-Equal 3 @($back.updates).Count 'report: updates kept as a list'
Assert-Equal 0 @($back.errors).Count 'report: empty errors list'
Assert-Equal $true $back.reboot_required 'report: reboot flag'
Assert-Equal $true ($json -match '"errors":\s*\[\s*\]') 'report: errors serialised as []'

# Save for the Python-side check that the receiver accepts it
if ($env:REPORT_OUT) { Set-Content -Path $env:REPORT_OUT -Value $json -Encoding UTF8 }

if ($failures) { Write-Host "$failures failure(s)"; exit 1 }
Write-Host 'All PowerShell checks passed'
