#Requires -Version 5.1
# Current privileges only. No remote calls, software installation or account changes.
[CmdletBinding()]
param([string]$Destination, [ValidateRange(1,30)][int]$Days=7)
$ErrorActionPreference='Stop'
$script:Base=$PSScriptRoot
$script:UTF=New-Object System.Text.UTF8Encoding($false)
$script:Clock='yyyy-MM-ddTHH:mm:ssZ'
function Case-Time { [DateTime]::UtcNow.ToString($script:Clock) }
function Safe-Field($Value) {
    $s=([string]$Value -replace '[\x00-\x1f\x7f]',' ').Trim()
    if($s -match '^[=+@-]'){$s="'"+$s}
    if($s.Length -gt 170){$s=$s.Substring(0,170)}
    return $s
}
function Add-Record($Group,$Item,$Detail,$Source,$When=$script:Now) {
    if($script:Rows.Count -ge 30000 -and $Group -ne 'Coverage'){$script:Capped=$true;return}
    $line=(@($When,$Group,$Item,$Detail,$Source) | ForEach-Object { Safe-Field $_ }) -join "`t"
    [void]$script:Rows.Add($line)
}
function Check-Source($Label,[scriptblock]$Work) {
    $before=$script:Rows.Count
    try {
        & $Work
        Add-Record Coverage $Label ("Read / "+($script:Rows.Count-$before)+" rows") 'Source check'
    } catch {
        Add-Record Coverage $Label 'Unavailable or partial / check privileges and OS support' 'Source check'
    }
}
function Find-Remote($Product,$Where) {
    $s=([string]$Product).ToLowerInvariant() -replace '[^a-z0-9]',''
    if(!$s -or $s -notmatch $script:Any){return}
    foreach($r in $script:Patterns){
        if($s -match $r[1]){
            $key=$Where+'|'+$r[0]
            if(!$script:Seen.ContainsKey($key)){
                $script:Seen[$key]=1
                Add-Record Remote $r[0] 'Name match / verify use and owner' $Where
            }
        }
    }
}
function Event-Slice($Log,$Provider,$Names,$Label) {
    $filter=@{LogName=$Log;Id=[int[]]$Names.Keys;StartTime=$script:Since.ToLocalTime()}
    if($Provider){$filter.ProviderName=$Provider}
    try {
        $events=@(Get-WinEvent -FilterHashtable $filter -MaxEvents 1000 -ErrorAction Stop)
        foreach($e in $events){
            $at=$e.TimeCreated.ToUniversalTime().ToString($script:Clock)
            Add-Record Event ($Names[[int]$e.Id]) ("ID "+$e.Id+" / record "+$e.RecordId) $Label $at
        }
        $msg="Read / "+$events.Count+" selected events"
        if($events.Count -eq 1000){$msg+=' / capped at newest 1000'}
    } catch {
        $msg='Unavailable or partial / access or log configuration'
        if($_.FullyQualifiedErrorId -like 'NoMatchingEventsFound*'){$msg='No matching records returned / retention unknown'}
    }
    Add-Record Coverage $Label $msg 'Event log'
}
function Read-Surface($Root,$Label,$Levels) {
    if(!(Test-Path -LiteralPath $Root -PathType Container)){Add-Record Coverage $Label 'Folder absent or unavailable' 'Directory';return}
    $queue=New-Object System.Collections.Queue
    $queue.Enqueue(@($Root,0))
    $count=0;$errors=0;$emitted=0
    while($queue.Count -gt 0 -and $count -lt 90000 -and $emitted -lt 1800){
        $pair=$queue.Dequeue()
        try {
            foreach($x in (Get-ChildItem -LiteralPath $pair[0] -Force -ErrorAction Stop)){
                $count++
                if(($x.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0){continue}
                if($x.PSIsContainer){
                    if($pair[1] -lt $Levels){$queue.Enqueue(@($x.FullName,($pair[1]+1)))}
                    if($pair[1] -eq 0){Find-Remote $x.Name $Label}
                    continue
                }
                if($x.Extension -notmatch '^\.(exe|dll|sys|msi|ps1|vbs|bat|cmd|lnk|scr|com|cpl)$'){continue}
                if($x.Extension -match '^\.(exe|lnk)$'){Find-Remote $x.Name $Label}
                if($x.LastWriteTimeUtc -ge $script:Since){
                    $emitted++
                    $relative=$x.FullName.Substring($Root.Length).TrimStart('\')
                    Add-Record Change $relative ("Modified / "+$x.Length+" bytes") $Label ($x.LastWriteTimeUtc.ToString($script:Clock))
                    if($emitted -ge 1800){break}
                }
                if($count -ge 90000){break}
            }
        } catch {$errors++}
    }
    $msg="Depth $Levels / $count entries / errors $errors"
    if($queue.Count -or $count -ge 90000 -or $emitted -ge 1800){$msg+=' / capped'}
    Add-Record Coverage $Label $msg 'Directory'
}
function Snapshot {
    $script:Now=Case-Time
    $script:Since=[DateTime]::UtcNow.AddDays(-$Days)
    $script:Rows=New-Object 'System.Collections.Generic.List[string]'
    $script:Capped=$false
    $script:Seen=@{}
    $script:Patterns=@(Get-Content -LiteralPath (Join-Path $script:Base 'remote.tsv') | ForEach-Object {
        $p=$_ -split "`t",2
        if($p.Count -ne 2 -or $p[1] -notmatch '^[a-z0-9|]+$'){throw 'Check remote.tsv'}
        ,$p
    })
    $script:Any=($script:Patterns | ForEach-Object {$_[1]}) -join '|'
    Add-Record Snapshot Windows "$Days day lookback / UTC" 'Current user and system'
    Check-Source 'OS' {
        $o=Get-CimInstance Win32_OperatingSystem -OperationTimeoutSec 20
        Add-Record Control 'OS' ($o.Caption+' / build '+$o.BuildNumber) 'Operating system'
        Add-Record Event 'Last boot' 'Current boot' 'Operating system' ($o.LastBootUpTime.ToUniversalTime().ToString($script:Clock))
    }
    Check-Source 'Defender' {
        $s=Get-MpComputerStatus
        foreach($k in 'AntivirusEnabled','RealTimeProtectionEnabled','IsTamperProtected','AntivirusSignatureAge','QuickScanAge','FullScanAge'){
            if($null -ne $s.$k){Add-Record Control $k $s.$k 'Defender'}
        }
    }
    Check-Source 'Firewall' {Get-NetFirewallProfile | ForEach-Object {Add-Record Control $_.Name ("Enabled "+$_.Enabled) 'Firewall'}}
    Check-Source 'Remote Desktop policy' {
        $v=Get-ItemPropertyValue -LiteralPath 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server' -Name fDenyTSConnections
        Add-Record Control 'Remote Desktop' $(if($v -eq 1){'Denied by setting'}else{'Permitted by setting / verify exposure'}) 'Windows setting'
    }
    Check-Source 'Running image names' {Get-Process | ForEach-Object {Find-Remote $_.ProcessName 'Running process'}}
    Check-Source 'Services' {
        Get-CimInstance Win32_Service -OperationTimeoutSec 25 | ForEach-Object {
            Find-Remote ($_.Name+' '+$_.DisplayName) 'Service'
            if($_.StartMode -eq 'Auto'){Add-Record Startup $_.Name $_.State 'Automatic service'}
        }
    }
    Check-Source 'Scheduled tasks' {
        Get-ScheduledTask | Where-Object {$_.TaskPath -notlike '\Microsoft\*'} | ForEach-Object {
            Find-Remote $_.TaskName 'Task'
            Add-Record Startup $_.TaskName $_.State 'Task outside Microsoft folder'
        }
    }
    Check-Source 'App packages' {Get-AppxPackage | ForEach-Object {Find-Remote $_.Name 'Current-user app package'}}
    foreach($scope in 'HKLM:\SOFTWARE','HKLM:\SOFTWARE\WOW6432Node','HKCU:\SOFTWARE'){
        $key=$scope+'\Microsoft\Windows\CurrentVersion'
        $tag=if($scope -like 'HKCU*'){'User'}elseif($scope -like '*WOW*'){'System 32-bit'}else{'System'}
        Check-Source ("Installed / "+$tag) {
            Get-ItemProperty -Path ($key+'\Uninstall\*') | Where-Object {$_.DisplayName} | ForEach-Object {
                $product=$_.DisplayName
                Find-Remote $product ($tag+' installed')
                Add-Record Installed $product $_.DisplayVersion $tag
                if([string]$_.InstallDate -match '^\d{8}$'){
                    $dt=[datetime]::MinValue
                    if([datetime]::TryParseExact([string]$_.InstallDate,'yyyyMMdd',[cultureinfo]::InvariantCulture,[Globalization.DateTimeStyles]::None,[ref]$dt) -and $dt.Date -ge $script:Since.ToLocalTime().Date){
                        Add-Record Install $product 'Registry date / may be repair or update' $tag ($dt.ToString('yyyy-MM-dd'))
                    }
                }
            }
        }
        foreach($suffix in 'Run','RunOnce'){
            Check-Source ($tag+' '+$suffix) {
                $entries=(Get-Item -LiteralPath ($key+'\'+$suffix)).GetValueNames()
                foreach($name in $entries){Find-Remote $name 'Registry startup';Add-Record Startup $name $suffix $tag}
            }
        }
    }
    Event-Slice 'Security' 'Microsoft-Windows-Security-Auditing' @{4625='Failed logon';4698='Task created';4702='Task updated';4719='Audit policy change';4720='Account created';4722='Account enabled';4724='Account reset attempt';4726='Account removed';4732='Group member added';4733='Group member removed';4778='Session reconnected'} 'Security'
    Event-Slice 'Security' 'Microsoft-Windows-Eventlog' @{1102='Security log cleared'} 'Audit'
    Event-Slice 'System' 'Service Control Manager' @{7045='Service installed';7040='Service start type changed'} 'Services'
    Event-Slice 'Application' 'MsiInstaller' @{11707='MSI install completed';11724='MSI removal completed';1033='MSI install event'} 'Installer'
    Event-Slice 'Microsoft-Windows-Windows Defender/Operational' '' @{1116='Detection';1117='Action';5001='Real-time protection disabled';5007='Configuration change';1000='Scan started';1001='Scan finished'} 'Defender'
    Event-Slice 'Microsoft-Windows-TerminalServices-LocalSessionManager/Operational' '' @{21='Session logon';23='Session logoff';24='Session disconnected';25='Session reconnected'} 'Terminal Services'
    Read-Surface ($env:SystemRoot+'\System32') 'System32' 0
    Read-Surface ($env:SystemRoot+'\System32\drivers') 'Drivers' 1
    Read-Surface $env:ProgramFiles 'Program Files' 3
    if(${env:ProgramFiles(x86)}){Read-Surface ${env:ProgramFiles(x86)} 'Program Files x86' 3}
    Read-Surface $env:ProgramData 'ProgramData' 2
    Read-Surface ([Environment]::GetFolderPath('CommonStartup')) 'Machine startup' 1
    Read-Surface ([Environment]::GetFolderPath('Startup')) 'User startup' 1
    if($script:Capped){Add-Record Coverage 'Row limit' 'Partial / capped at 30000 rows' 'Collector'}
    return [string]::Join("`n",$script:Rows)
}

function Journal($Task,$Result) {
    $line=(Case-Time)+"`tAction`t"+(Safe-Field $Task)+"`t"+(Safe-Field $Result)+"`tOperator session`n"
    [IO.File]::AppendAllText((Join-Path $script:CaseDir 'Actions.tsv'),$line,$script:UTF)
}
function Publish-Report {
    $first=Join-Path $script:CaseDir 'Scan-001.tsv'
    if(!(Test-Path -LiteralPath $first)){return}
    $html=[IO.File]::ReadAllText((Join-Path $script:Base 'Report.template.html'))
    $last=Join-Path $script:CaseDir ('Scan-{0:D3}.tsv' -f $script:Number)
    $journal=Join-Path $script:CaseDir 'Actions.tsv'
    $html=$html.Replace('@FIRST@',[Convert]::ToBase64String([IO.File]::ReadAllBytes($first)))
    $html=$html.Replace('@LAST@',[Convert]::ToBase64String([IO.File]::ReadAllBytes($last)))
    $html=$html.Replace('@ACTIONS@',[Convert]::ToBase64String([IO.File]::ReadAllBytes($journal)))
    $html=$html.Replace('@CASE@',(Split-Path $script:CaseDir -Leaf))
    [IO.File]::WriteAllText((Join-Path $script:CaseDir 'Report.html'),$html,$script:UTF)
    $lines=foreach($f in (Get-ChildItem -LiteralPath $script:CaseDir -File | Sort-Object Name)){
        if($f.Name -notmatch '^(Scan-\d+\.tsv|Actions\.tsv|Report\.html)$'){continue}
        (Get-FileHash -Algorithm SHA256 -LiteralPath $f.FullName).Hash.ToLowerInvariant()+'  '+$f.Name
    }
    [IO.File]::WriteAllText((Join-Path $script:CaseDir 'SHA256SUMS'),(($lines -join "`n")+"`n"),$script:UTF)
}
function Run-Snapshot {
    $n=$script:Number+1
    Journal "Sweep $n" 'Started'
    try {
        Write-Host "Checking installed software, services, recent changes and event channels. Sweep $n..."
        $result=Snapshot
        $path=Join-Path $script:CaseDir ('Scan-{0:D3}.tsv' -f $n)
        if(Test-Path -LiteralPath $path){throw 'Existing scan'}
        [IO.File]::WriteAllText($path,($result+"`n"),$script:UTF)
        $script:Number=$n
        Journal "Sweep $n" ('Saved SHA-256 '+(Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant())
        Publish-Report
        Write-Host 'Saved Report.html. Read Coverage for unavailable sources and limits.'
    } catch {
        Journal "Sweep $n" 'Incomplete / check output access and remaining space'
        throw 'Scan or report incomplete. Preserve partial output.'
    }
}
function Manual-Step($Task) {
    Journal $Task 'Started / operator'
    Publish-Report
    Write-Host 'Perform the authorized step now. No other window is monitored.'
    $answer=Read-Host '[D] Completed [P] Partial [F] Failed [C] Cancelled'
    $outcome=switch($answer){D{'Reported complete'} P{'Reported partial'} F{'Reported failed'} C{'Cancelled'} default{'Unconfirmed'}}
    Journal $Task $outcome
}
function Step-Window($Task,$Uri) {
    Journal $Task 'Requested'
    try {Start-Process -FilePath $Uri;Journal $Task 'Open request sent / review manually'}
    catch {Journal $Task 'Open failed';return}
    Manual-Step $Task
}
function Start-Case {
    if([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT){throw 'Run the Windows collector on Windows.'}
    if([Environment]::Is64BitOperatingSystem -and ![Environment]::Is64BitProcess){throw 'Use 64-bit Windows PowerShell.'}
    Write-Host 'DDK / Incident desk  |  Live triage writes to your selected case drive.'
    Write-Host 'Use only with permission. Preserve evidence first. Output can reveal software and file names.'
    Write-Host 'No elevation, software changes or antivirus scan during the initial sweep.'
    if((Read-Host 'Type YES for authorized collection on this device') -cne 'YES'){return}
    if(!$Destination){
        Add-Type -AssemblyName System.Windows.Forms
        $dlg=New-Object System.Windows.Forms.FolderBrowserDialog
        $dlg.Description='Choose an approved local encrypted case folder outside the toolkit. No cloud sync.'
        if($dlg.ShowDialog() -ne 'OK'){return}
        $Destination=$dlg.SelectedPath
        $dlg.Dispose()
    }
    $dir=Get-Item -LiteralPath $Destination
    if(!$dir.PSIsContainer -or $dir.PSProvider.Name -ne 'FileSystem' -or $dir.FullName -notmatch '^[A-Za-z]:\\' -or
       $dir.FullName.StartsWith($script:Base,[StringComparison]::OrdinalIgnoreCase) -or
       ([IO.DriveInfo]::new($dir.PSDrive.Root)).DriveType -eq [IO.DriveType]::Network -or
       (Test-Path -LiteralPath (Join-Path $dir.PSDrive.Root 'Fieldstation\fieldstation.json'))){throw 'Use a separate approved local case location.'}
    $val=Read-Host "Days of history 1-30 [Enter uses $Days]"
    if($val){if($val -notmatch '^([1-9]|[12][0-9]|30)$'){throw 'Invalid day count'};$script:Days=[int]$val}
    $script:CaseDir=Join-Path $dir.FullName ('DDK-'+[datetime]::UtcNow.ToString('yyyyMMdd-HHmmss')+'-'+[Guid]::NewGuid().ToString('N').Substring(0,8))
    [void](New-Item -Type Directory -Path $script:CaseDir)
    $script:Number=0
    Write-Host ('Case folder '+$script:CaseDir)
    Journal 'Triage authorized' "$Days days / technician confirmation"
    Run-Snapshot
    while($true){
        Write-Host '1 Report   2 Rescan   3 Review installed apps   4 Review startup   5 Protection history'
        Write-Host '6 Defender quick scan   A Defender full scan   7 Isolation   8 Remote software cleanup   9 Account recovery'
        Write-Host 'B Browser review   M Malware review   E Evidence preserved   V Verify owner access   R Other remediation'
        Write-Host 'F Closing scan and finish   Q Finish without another scan'
        $a=Read-Host 'Choose'
        switch($a){
            '1' {Start-Process -FilePath (Join-Path $script:CaseDir 'Report.html');continue}
            '2' {Run-Snapshot}
            '3' {Step-Window 'Review installed apps' 'ms-settings:appsfeatures'}
            '4' {Step-Window 'Review startup apps' 'ms-settings:startupapps'}
            '5' {Step-Window 'Review protection history' 'windowsdefender://history'}
            {$_ -in '6','A'} {
                $kind=if($a -eq 'A'){'FullScan'}else{'QuickScan'}
                $job='Defender '+$kind
                Write-Host 'Defender can quarantine files or submit samples under existing policy. Check policy and evidence first.'
                if((Read-Host ("Type SCAN to authorize "+$kind)) -ceq 'SCAN'){
                    Journal $job 'Started / operator authorized'
                    Publish-Report
                    try {Start-MpScan -ScanType $kind -ErrorAction Stop;Journal $job 'Command returned / verify Protection history'}
                    catch {Journal $job 'Failed or unavailable / review Protection history'}
                }else{Journal $job 'Cancelled'}
            }
            '7' {Manual-Step 'Network isolation'}
            '8' {Manual-Step 'Remote software cleanup'}
            '9' {Manual-Step 'Owner account recovery'}
            'B' {Manual-Step 'Browser review'}
            'E' {Manual-Step 'Evidence preservation'}
            'V' {Manual-Step 'Verify owner access'}
            'M' {Manual-Step 'Malware review'}
            'R' {Manual-Step 'Other authorized remediation'}
            'F' {Run-Snapshot;Journal 'Session closed' 'With comparison';Publish-Report;return}
            'Q' {Journal 'Session closed' 'No additional scan';Publish-Report;return}
            default {Write-Host 'Choose one of the displayed actions.'}
        }
        Publish-Report
    }
}
if($MyInvocation.InvocationName -ne '.') { Start-Case }
