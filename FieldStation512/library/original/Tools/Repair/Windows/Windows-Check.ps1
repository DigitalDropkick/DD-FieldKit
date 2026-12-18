# Digital Dropkick | Windows bench check
# Interactive, local, read-only queries. No elevation, file export or network tests.
# In PowerShell 5.1 or newer, review the script and run .\Windows-Check.ps1
# from this directory where policy allows. Do not change execution policy.
if ($env:OS -ne 'Windows_NT') { throw 'This check requires Windows.' }
& {
    $ErrorActionPreference = 'Stop'
    $WarningPreference = 'SilentlyContinue'
    $ProgressPreference = 'SilentlyContinue'
    function Show-Check([string] $Label, [scriptblock] $Read) {
        try {
            $answer = @(& $Read)
            if ($answer.Count -eq 0 -or [string]::IsNullOrWhiteSpace([string] $answer[0])) { throw 'Empty' }
            '{0,-28} {1}' -f $Label, ($answer -join ' | ')
        } catch { '{0,-28} unavailable' -f $Label }
    }
    'DIGITAL DROPKICK   /   Windows bench check'
    'Screen only. Unavailable means the query was unsupported, blocked or empty.'
    Show-Check 'Windows' {
        $system = Get-CimInstance -ClassName Win32_OperatingSystem -Property Caption,BuildNumber,OSArchitecture
        '{0} / build {1} / {2}' -f $system.Caption, $system.BuildNumber, $system.OSArchitecture
    }
    Show-Check 'Last boot' {
        $boot = (Get-CimInstance -ClassName Win32_OperatingSystem -Property LastBootUpTime).LastBootUpTime
        '{0:N1} hours ago' -f ((Get-Date) - $boot).TotalHours
    }
    Show-Check 'RAM' {
        $os = Get-CimInstance -ClassName Win32_OperatingSystem -Property TotalVisibleMemorySize,FreePhysicalMemory
        '{0:N1} GiB free of {1:N1} GiB' -f ($os.FreePhysicalMemory / 1MB), ($os.TotalVisibleMemorySize / 1MB)
    }
    Show-Check 'System volume' {
        $disk = Get-CimInstance -ClassName Win32_LogicalDisk -Filter "DeviceID='$env:SystemDrive'" -Property Size,FreeSpace
        if ($disk.Size -le 0) { throw 'Empty' }
        '{0:N1} GiB free of {1:N1} GiB ({2:N0}% free)' -f ($disk.FreeSpace/1GB), ($disk.Size/1GB), (100*$disk.FreeSpace/$disk.Size)
    }
    Show-Check 'Storage health (all disks)' {
        Get-PhysicalDisk | Group-Object HealthStatus | ForEach-Object { '{0} x {1}' -f $_.Count, $_.Name }
    }
    Show-Check 'Problem device count' {
        $devices = @(Get-CimInstance -ClassName Win32_PnPEntity -Property ConfigManagerErrorCode,Present)
        if ($devices.Count -eq 0) { throw 'Empty' }
        @($devices | Where-Object { $_.Present -and $_.ConfigManagerErrorCode -gt 0 }).Count
    }
    Show-Check 'Update / transfer / print' {
        foreach ($svc in 'wuauserv','BITS','Spooler') { (Get-Service -Name $svc).Status.ToString() }
    }
    Show-Check 'Defender' {
        $m = Get-MpComputerStatus
        'AV enabled {0}, real time {1}, definitions age {2} days' -f $m.AntivirusEnabled,$m.RealTimeProtectionEnabled,$m.AntivirusSignatureAge
    }
    Show-Check 'Active network adapters' {
        @(Get-NetAdapter | Where-Object { $_.Status -eq 'Up' }).Count
    }
    Show-Check 'IPv4 default routes' {
        @(Get-NetRoute -AddressFamily IPv4 | Where-Object { $_.DestinationPrefix -eq '0.0.0.0/0' }).Count
    }
    Show-Check 'DNS entries (all adapters)' {
        @(Get-DnsClientServerAddress | ForEach-Object { $_.ServerAddresses } | Where-Object { $_ }).Count
    }
    'Inspect trends before acting. Trigger-start services can be stopped normally.'
    'A route does not prove Internet access. A healthy flag cannot rule out disk failure.'
    'Confirm a backup and recovery keys before any repair. See REPAIR-DESK.html.'
}
