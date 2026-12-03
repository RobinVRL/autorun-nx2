$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$dir = Join-Path $root 'logs'
if (!(Test-Path -LiteralPath $dir -PathType Container)) { throw "Missing logs folder: $dir" }
$files = @(Get-ChildItem -LiteralPath $dir -File | Where-Object { $_.Extension -in '.log','.txt' -and $_.BaseName -notmatch '-part-\d+$' })
foreach ($file in $files) {
    $prefix = $file.BaseName + '-part-'
    $old = @(Get-ChildItem -LiteralPath $dir -File | Where-Object { $_.Name -match ('^' + [regex]::Escape($prefix) + '\d+\.txt$') })
    foreach ($p in $old) { Remove-Item -LiteralPath $p.FullName }
    if ($file.Length -le 500000) { Write-Host "Already small: $($file.Name)"; continue }
    $reader = [IO.File]::OpenText($file.FullName)
    $writer = $null
    $part = 0; $bytes = 0; $lines = 0
    try {
        while (($line = $reader.ReadLine()) -ne $null) {
            $size = [Text.Encoding]::UTF8.GetByteCount($line) + 2
            if ($null -eq $writer -or ($lines -gt 0 -and ($bytes + $size -gt 400000 -or $lines -ge 2000))) {
                if ($null -ne $writer) { $writer.Dispose() }
                $out = Join-Path $dir ($prefix + $part + '.txt')
                $writer = [IO.StreamWriter]::new($out,$false,[Text.UTF8Encoding]::new($false))
                Write-Host "Writing $out"
                $part++; $bytes = 0; $lines = 0
            }
            $writer.WriteLine($line)
            $bytes += $size; $lines++
        }
    } finally { if ($null -ne $writer) { $writer.Dispose() }; $reader.Dispose() }
}
Write-Host 'Done. Originals preserved. Review and git add logs; commit and push when ready.'
