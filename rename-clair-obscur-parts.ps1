param(
    [string]$Folder = 'C:\Users\thedi\OneDrive\Downloads\Clair Obscur',
    [switch]$Preview
)

$ErrorActionPreference = 'Stop'
$sevenZip = 'C:\Program Files\7-Zip\7z.exe'
if (!(Test-Path -LiteralPath $sevenZip -PathType Leaf)) { throw '7-Zip is required to read embedded RAR volume indexes.' }
if (!(Test-Path -LiteralPath $Folder -PathType Container)) { throw "Folder does not exist: $Folder" }

$files = @(Get-ChildItem -LiteralPath $Folder -File | Where-Object { $_.Name -match '^Part(?: \(\d+\))?$' })
if ($files.Count -ne 69) { throw "Expected 69 original Part files, found $($files.Count). No files renamed." }

$map = foreach ($file in $files) {
    $listing = & $sevenZip l -slt -- $file.FullName 2>&1
    $volumeLine = @($listing | Select-String '^Volume Index = (\d+)$' | Select-Object -First 1)
    if ($volumeLine.Count -ne 1) { throw "RAR volume index missing for $($file.Name)" }
    $index = [int]$volumeLine[0].Matches[0].Groups[1].Value
    [pscustomobject]@{ OldName = $file.Name; Index = $index; NewName = ('Clair Obscur.part{0:D2}.rar' -f ($index + 1)) }
}

$indexes = @($map | ForEach-Object Index | Sort-Object -Unique)
if ($indexes.Count -ne 69 -or $indexes[0] -ne 0 -or $indexes[68] -ne 68) { throw 'Missing or duplicate embedded RAR volume indexes. No files renamed.' }
foreach ($entry in $map) {
    if (Test-Path -LiteralPath (Join-Path $Folder $entry.NewName)) { throw "Destination already exists: $($entry.NewName). No files renamed." }
}

$map = @($map | Sort-Object Index)
if ($Preview) {
    $map | Format-Table Index, OldName, NewName -AutoSize
    return
}

# First rename to collision-free temporary names. Then assign canonical RAR names.
$done = @()
try {
    foreach ($entry in $map) {
        $entry | Add-Member -NotePropertyName TempName -NotePropertyValue ('.rar-rename-' + [guid]::NewGuid().ToString('N') + '.tmp')
        Rename-Item -LiteralPath (Join-Path $Folder $entry.OldName) -NewName $entry.TempName
        $done += $entry
    }
    foreach ($entry in $map) {
        Rename-Item -LiteralPath (Join-Path $Folder $entry.TempName) -NewName $entry.NewName
    }
} catch {
    $problem = $_
    foreach ($entry in $done) {
        $newPath = Join-Path $Folder $entry.NewName
        $tempPath = Join-Path $Folder $entry.TempName
        if (Test-Path -LiteralPath $newPath) { Rename-Item -LiteralPath $newPath -NewName $entry.OldName }
        elseif (Test-Path -LiteralPath $tempPath) { Rename-Item -LiteralPath $tempPath -NewName $entry.OldName }
    }
    throw $problem
}

Write-Output 'Renamed all 69 RAR volumes in their embedded order.'
Write-Output ('Open with 7-Zip: ' + (Join-Path $Folder 'Clair Obscur.part01.rar'))
