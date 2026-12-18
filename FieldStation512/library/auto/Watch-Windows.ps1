# FieldStation | user-session insertion watcher for an enrolled Windows PC.
# Run this reviewed local copy in an ordinary PowerShell session. Ctrl+C stops it.
# This script installs nothing and never executes programs from the volume.
if ($env:OS -ne 'Windows_NT') { throw 'Windows is required.' }
$ErrorActionPreference = 'Stop'
$expected = '@DIGEST@'
$serial = '@SERIAL@'
function Get-FieldStationRoot {
    $volumes = @(Get-CimInstance -ClassName Win32_LogicalDisk -Filter "DriveType=2 OR DriveType=3" -Property DeviceID,VolumeSerialNumber,VolumeName,FileSystem)
    $vol = @($volumes | Where-Object {
        $_.DeviceID -match '^[A-Z]:$' -and $_.FileSystem -eq 'exFAT' -and
        $_.VolumeName -eq 'Ventoy' -and $_.VolumeSerialNumber -eq $serial
    })
    if ($vol.Count -eq 1) { return $vol[0].DeviceID + '\' }
}
function Open-VerifiedFieldStation([string] $Root) {
    if ($Root -notmatch '^[A-Z]:\\$') { return $false }
    $path = $Root + 'OPEN-TOOLS.html'
    $file = Get-Item -LiteralPath $path -Force
    if ($file.PSIsContainer -or $file.Length -ne @LENGTH@ -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) { return $false }
    if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $expected) { return $false }
    Start-Process -FilePath $path
    return $true
}
Write-Host 'Digital Dropkick FieldStation | Listening for the enrolled drive. Ctrl+C stops this session.'
$previous = ''
$notice = $false
while ($true) {
    try {
        $current = [string](Get-FieldStationRoot)
        if (-not $current) { $previous = ''; $notice = $false }
        elseif ($current -ne $previous) {
            if (Open-VerifiedFieldStation $current) {
                Write-Host 'Requested the verified tools page. No tool was started.'
            } else {
                Write-Warning 'Page did not match. Verify the drive against the trusted library before use.'
            }
            $previous = $current
            $notice = $false
        }
    } catch {
        if (-not $notice) { Write-Warning 'Unable to read the volume or open the page. Retrying. Check local policy and browser settings.' }
        $notice = $true
    }
    Start-Sleep -Seconds 4
}
