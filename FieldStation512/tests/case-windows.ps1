param([Parameter(Mandatory=$true)][string]$Target)
# All platform sources below are synthetic. No device inventory.
. "$PSScriptRoot/../incident/Sweep.ps1"
$script:CaseDir=(New-Item -ItemType Directory -Path (Join-Path $Target 'DDK-fixture-win')).FullName
$script:Number=0
$script:Pass=1
$env:SystemRoot='fixture'
$env:ProgramFiles='fixture'
$env:ProgramData='fixture'
function Get-CimInstance { [pscustomobject]@{Caption='Fixture';LastBootUpTime=[DateTime]::UtcNow;StartMode='Auto';Name='support';DisplayName='example';State='running'} }
function Get-MpComputerStatus { [pscustomobject]@{AntivirusEnabled=$true;RealTimeProtectionEnabled=$true} }
function Get-NetFirewallProfile {throw 'Deliberate coverage failure'}
function Get-ItemPropertyValue {1}
function Get-Process { if($script:Pass -eq 1){[pscustomobject]@{ProcessName='AnyDesk'}} }
function Get-ScheduledTask { [pscustomobject]@{TaskName='test-task';TaskPath='\Other\';State='Ready'} }
function Get-AppxPackage { [pscustomobject]@{Name='Fixture'} }
function Get-ItemProperty {
    [pscustomobject]@{DisplayName='Browser';DisplayVersion=[string]$script:Pass;InstallDate=[DateTime]::Now.ToString('yyyyMMdd')}
    if($script:Pass -eq 1){[pscustomobject]@{DisplayName='TeamViewer';DisplayVersion='1';InstallDate='20260101'}}
}
function Get-Item {throw 'Simulated missing startup key'}
function Get-WinEvent { param($FilterHashtable,$MaxEvents,$ErrorAction)
    if($FilterHashtable.LogName -eq 'Security' -and $FilterHashtable.Id -contains 4720){
        [pscustomobject]@{Id=4720;RecordId=9;TimeCreated=[DateTime]::UtcNow;Message='NEVER-COPY-THIS'}
    }
}
function Read-Surface { Add-Record Change '<script>alert(1)</script>' 'Modified' 'Dummy system file' }
Journal 'Fixture' 'Started'
Run-Snapshot
function Read-Host { 'D' }
Manual-Step 'Remote software cleanup'
$script:Pass=2
Run-Snapshot
$initial=[IO.File]::ReadAllText((Join-Path $script:CaseDir 'Scan-001.tsv'))
foreach($match in 'Remote\s+AnyDesk','Remote\s+TeamViewer','Account created','Unavailable or partial','Registry date','Automatic service'){
    if($initial -notmatch $match){throw "Missing $match"}
}
if($initial -match 'NEVER-COPY-THIS'){throw 'Unexpected event message'}
if([IO.File]::ReadAllText((Join-Path $script:CaseDir 'Scan-002.tsv')) -match 'TeamViewer'){throw 'Stale inventory'}
Write-Output 'PASS synthetic Windows survey, partial coverage, event minimization and rescan'
