# Regression for the production read-only SD collector (PowerShell 5.1).
# Uses a temporary fake SD tree under build/; never touches a real SD card.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$build = Join-Path $root 'build'
$id = [guid]::NewGuid().ToString('N')
$scratch = Join-Path $build ('.nx2-collector-regression-' + $id)
$name = "nx2-collector-regression-$id.zip"
$archivePath = Join-Path $build $name
$sd = Join-Path $scratch 'sd'
$logs2 = Join-Path $sd 'switch\autorun-nx2\logs2'
$guest = Join-Path $sd 'switch\autorun-nx2\drive_c'
$collector = Join-Path $PSScriptRoot 'collect-console-evidence.ps1'

if ((Test-Path -LiteralPath $scratch) -or (Test-Path -LiteralPath $archivePath)) {
    throw 'Refusing to replace an existing collector regression artifact.'
}

try {
    New-Item -ItemType Directory -Path $logs2, $guest -Force | Out-Null
    $testFiles = @(
        @{ Path = (Join-Path $logs2 'nx2-pe32-smoke.log'); Text = "[BUILD] nx2-pe-watch-retry-2706`n[PE WATCH] pc=0xffe6a688`n" },
        @{ Path = (Join-Path $guest 'autorun-nx2-pe32.log'); Text = 'PE32 guest ran' },
        @{ Path = (Join-Path $guest 'autorun-nx2-pe64.log'); Text = 'PE64 guest ran' }
    )
    $originalHashes = @{}
    foreach ($f in $testFiles) {
        [IO.File]::WriteAllText($f.Path, $f.Text)
        $originalHashes[$f.Path] = (Get-FileHash -LiteralPath $f.Path -Algorithm SHA256).Hash
    }

    & $collector -SdRoot $sd -OutputName $name -BuildMarker 'nx2-pe-watch-retry-2706' | Out-Null
    if (!(Test-Path -LiteralPath $archivePath -PathType Leaf)) {
        throw 'Collector produced no archive.'
    }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [IO.Compression.ZipFile]::OpenRead($archivePath)
    try {
        $entries = @($archive.Entries | ForEach-Object { $_.FullName })
        foreach ($expected in @('nx2-pe32-smoke.log', 'autorun-nx2-pe32.log',
                                'autorun-nx2-pe64.log', 'EVIDENCE.txt')) {
            if (@($entries | Where-Object { $_.EndsWith($expected) }).Count -ne 1) {
                throw "Collector archive missing or duplicating $expected"
            }
        }
        $evidence = $archive.GetEntry('EVIDENCE.txt')
        $reader = New-Object IO.StreamReader($evidence.Open())
        try { $report = $reader.ReadToEnd() } finally { $reader.Dispose() }
        if (!$report.Contains('nx2-pe-watch-retry-2706 found in logs: True') -or
            !$report.Contains('Guest program logs included: 2') -or
            !$report.Contains('PE WATCH diagnostic lines: 1')) {
            throw "Unexpected evidence summary: $report"
        }
    }
    finally { $archive.Dispose() }

    $existingHash = (Get-FileHash -LiteralPath $archivePath -Algorithm SHA256).Hash
    $refusedOverwrite = $false
    try {
        & $collector -SdRoot $sd -OutputName $name -BuildMarker 'nx2-pe-watch-retry-2706' | Out-Null
    }
    catch {
        $refusedOverwrite = $_.Exception.Message.Contains('Preserving existing evidence')
    }
    if (!$refusedOverwrite -or
        (Get-FileHash -LiteralPath $archivePath -Algorithm SHA256).Hash -ne $existingHash) {
        throw 'Collector did not preserve an existing archive.'
    }
    foreach ($f in $testFiles) {
        if ((Get-FileHash -LiteralPath $f.Path -Algorithm SHA256).Hash -ne $originalHashes[$f.Path]) {
            throw "Collector modified SD input: $($f.Path)"
        }
    }
    Write-Output 'PASS: logs2-only SD layout, both guest outputs, 2706 marker, watcher count, read-only inputs and no-overwrite safeguard.'
}
finally {
    if (Test-Path -LiteralPath $scratch) { Remove-Item -LiteralPath $scratch -Recurse -Force }
    if (Test-Path -LiteralPath $archivePath) { Remove-Item -LiteralPath $archivePath -Force }
}
