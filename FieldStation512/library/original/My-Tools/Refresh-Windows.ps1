# FieldStation | Index the filenames of shop additions. No installer runs.
if ($env:OS -ne 'Windows_NT') { throw 'Windows is required.' }
$ErrorActionPreference = 'Stop'
$items = @()
foreach ($osname in 'Windows','Mac') {
    $folder = Get-Item -LiteralPath (Join-Path $PSScriptRoot $osname) -Force
    if (-not $folder.PSIsContainer -or ($folder.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Use the original Windows and Mac folders.' }
    foreach ($file in Get-ChildItem -LiteralPath $folder.FullName -File) {
        if ($file.Name.StartsWith('.') -or $file.Name -in @('desktop.ini','Thumbs.db','Icon') -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) { continue }
        if ($file.Name -match '[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]') { throw 'Remove hidden control characters from file names.' }
        $items += $osname + '/' + $file.Name
    }
}
if ($items.Count -gt 3000) { throw 'More than 3000 files. Archive multi-file tools as ZIP packages.' }
$payload = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes(($items -join "`n")))
$result = 'i{--ddk-filenames:DDK' + $payload + '}'
$dest = Join-Path $PSScriptRoot 'INDEX.css'
if (Test-Path -LiteralPath $dest) {
    $old = Get-Item -LiteralPath $dest -Force
    if ($old.PSIsContainer -or ($old.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $old.Length -gt 5000000 -or [IO.File]::ReadAllText($dest) -notmatch '^i\{--ddk-filenames:DDK[A-Za-z0-9+/=]*\}\s*$') { throw 'Unexpected INDEX.css. No change made.' }
}
$tmp = Join-Path $PSScriptRoot ('.ddk-index-' + [guid]::NewGuid().ToString('N'))
[IO.File]::WriteAllText($tmp, $result, [Text.Encoding]::ASCII)
if ([IO.File]::ReadAllText($tmp) -ne $result) { throw 'Index write failed.' }
Move-Item -LiteralPath $tmp -Destination $dest -Force
if ([IO.File]::ReadAllText($dest) -ne $result) { throw 'Index check failed.' }
Write-Host ('Indexed ' + $items.Count + ' additions. Reopen OPEN-TOOLS.html or reload its tab.')
