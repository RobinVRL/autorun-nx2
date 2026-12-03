# Read-only collection of Autorun NX2 smoke logs from a mounted SD card.
# Run after testing PE32 and PE64 separately on the physical Switch 2.
param(
    [string]$SdRoot,
    [string]$OutputName = 'autorun-nx2-2706-console-evidence.zip',
    [string]$BuildMarker = 'nx2-pe-watch-retry-2706'
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$build = Join-Path $root 'build'
if (!$SdRoot) { $SdRoot = Read-Host 'Mounted Switch SD root (for example E:\)' }
if (!$SdRoot -or !(Test-Path -LiteralPath $SdRoot -PathType Container)) {
    throw 'A mounted Switch SD card root is required.'
}
if ($OutputName -notmatch '^[a-zA-Z0-9][a-zA-Z0-9_-]{2,80}\.zip$') {
    throw 'OutputName must be a plain .zip filename.'
}
if ($BuildMarker -notmatch '^nx2-[a-zA-Z0-9][a-zA-Z0-9_-]{2,80}$') {
    throw 'BuildMarker must be an NX2 build marker.'
}
$sd = (Resolve-Path -LiteralPath $SdRoot).Path
$runtime = Join-Path $sd 'switch\autorun-nx2'
if (!(Test-Path -LiteralPath $runtime -PathType Container)) {
    throw "Missing switch/autorun-nx2 folder at $sd; select the SD card root, not its switch folder."
}
$output = Join-Path $build $OutputName
if (Test-Path -LiteralPath $output) {
    throw "Preserving existing evidence; choose a different -OutputName: $output"
}

$stage = Join-Path $build ('.nx2-console-capture-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $stage -ErrorAction Stop | Out-Null
$found = New-Object 'System.Collections.Generic.List[string]'
$guestCount = 0
try {
    # Preserve the original paths: earlier physical tests wrote into logs2
    # as well as logs, the runtime root, and the SD switch directory.
    foreach ($folder in @('switch\autorun-nx2\logs', 'switch\autorun-nx2\logs2',
                          'switch\autorun-nx2', 'switch')) {
        $source = Join-Path $sd $folder
        if (!(Test-Path -LiteralPath $source -PathType Container)) { continue }
        foreach ($log in (Get-ChildItem -LiteralPath $source -File -Filter '*.log')) {
            $relative = Join-Path $folder $log.Name
            $dest = Join-Path $stage $relative
            New-Item -ItemType Directory -Path (Split-Path -Parent $dest) -Force | Out-Null
            Copy-Item -LiteralPath $log.FullName -Destination $dest -ErrorAction Stop
            $found.Add($relative)
        }
    }
    # The smoke executables can write proof of actual guest entry into drive_c.
    # These files were previously omitted even when present on the mounted SD.
    foreach ($relative in @('switch\autorun-nx2\drive_c\autorun-nx2-pe32.log',
                           'switch\autorun-nx2\drive_c\autorun-nx2-pe64.log')) {
        $source = Join-Path $sd $relative
        if (!(Test-Path -LiteralPath $source -PathType Leaf)) { continue }
        $dest = Join-Path $stage $relative
        New-Item -ItemType Directory -Path (Split-Path -Parent $dest) -Force | Out-Null
        Copy-Item -LiteralPath $source -Destination $dest -ErrorAction Stop
        $found.Add($relative)
        $guestCount++
    }
    if (!$found.Count) { throw "No runtime or guest .log files found beneath switch/autorun-nx2 or switch on $sd" }

    $report = New-Object 'System.Collections.Generic.List[string]'
    $report.Add('Autorun NX2 physical evidence collection (read-only SD access)')
    $report.Add("Captured: $(Get-Date -Format o)")
    $report.Add("SD root: $sd")
    $report.Add("Expected build marker: $BuildMarker")
    $markerSeen = $false
    $watchCount = 0
    $preloaderCount = 0
    foreach ($path in @('switch\autorun-nx2\wine-nx-runtime.nro',
                       'switch\autorun-nx2\drive_c\windows\system32\ntdll.dll')) {
        $file = Join-Path $sd $path
        if (Test-Path -LiteralPath $file -PathType Leaf) {
            $hash = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash
            $report.Add("INSTALLED $path SHA256 $hash")
        }
        else { $report.Add("MISSING $path") }
    }
    foreach ($relative in $found) {
        $file = Join-Path $stage $relative
        $hash = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash
        $report.Add("LOG $relative BYTES $((Get-Item -LiteralPath $file).Length) SHA256 $hash")
        if (Select-String -LiteralPath $file -SimpleMatch -Pattern $BuildMarker -Quiet) {
            $markerSeen = $true
        }
        $watchCount += @(Select-String -LiteralPath $file -SimpleMatch -Pattern '[PE WATCH]').Count
        $preloaderCount += @(Select-String -LiteralPath $file -SimpleMatch -Pattern '[AMD64 PRELOADER]').Count
    }
    $report.Add("$BuildMarker found in logs: $markerSeen")
    $report.Add("PE WATCH diagnostic lines: $watchCount")
    $report.Add("AMD64 PRELOADER diagnostic lines: $preloaderCount")
    $report.Add("Guest program logs included: $guestCount")
    if (!$markerSeen) {
        Write-Warning "No $BuildMarker build marker in collected logs. This may be stale evidence from an earlier runtime."
    }
    $report.Add('Look for [BUILD], [PE WATCH], [AMD64 PRELOADER], [LDR NTDLL] and [STALL].')
    $report.Add('No guest execution is proven solely by a host build or an armed watcher.')
    [IO.File]::WriteAllLines((Join-Path $stage 'EVIDENCE.txt'), $report.ToArray())
    Compress-Archive -Path (Join-Path $stage '*') -DestinationPath $output -CompressionLevel Optimal
    Write-Output "Evidence archive: $output"
    Write-Output "SHA256: $((Get-FileHash -LiteralPath $output -Algorithm SHA256).Hash)"
    Write-Output "Log files captured: $($found.Count)"
    Write-Output "Guest program logs captured: $guestCount"
}
finally {
    if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
}
