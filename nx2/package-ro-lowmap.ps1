param()
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$offline = Join-Path $root 'build\nx2-offline'
$nro = Join-Path $root 'build\upstream-nx2-audit\wine-nx-runtime.nro'
$ro = Join-Path $root 'nx2\deps\kaihen-20261128.1\ro\build\main'
$source = Join-Path $root 'nx2\deps\kaihen-20261128.1'
$release = Join-Path $root 'build\kaiHEN-20261128.1-upstream'
$zip = Join-Path $root 'build\autorun-nx2-kaihen-20261128.1-future-ro-2670.zip'
if (!(Test-Path $nro) -or !(Test-Path $ro) -or !(Test-Path $offline) -or !(Test-Path $release)) { throw 'Missing build artifact' }
$nroBytes = [IO.File]::ReadAllBytes($nro)
if ([Text.Encoding]::ASCII.GetString($nroBytes,16,4) -ne 'NRO0' -or
    !([Text.Encoding]::ASCII.GetString($nroBytes).Contains('nx2-ro-lowmap-2670'))) {
    throw 'Wine NRO is not the expected build'
}

$readme = @'
Autorun NX2 RO low-map experiment — kaiHEN 20261128.1 base

SD-CARD/: Copy the contents to the SD card root. It combines the official
kaiHEN 20261128.1 sdcard/ layout (SHA256 of upstream ZIP:
D053160EB39C56935CB1825719CC7E1D567A0D067A7A87A7E7419C4F132ED219)
with Autorun NX2's matching Wine NRO, DLLs, x86/x64 smoke programs,
FEX/Box64 files, and supporting data. The only modified kaiHEN SD file is
kaihen/bin/ro/main.

kaiHEN/ro/main: A duplicate of SD-CARD/kaihen/bin/ro/main, the modified
kaiHEN RO NSO built from the included source at official tag 20261128.1.
It adds private RO commands 65017-65019 for fixed
guest data map, unmap and permission changes, including partial unmapping,
permission subranges and stricter source ownership checks. The separate
ro:dmnt diagnostics command 0x524f0019 reports supported guest memory
operations and last failure details, without changing the older diagnostic
structure. Wine also excludes native NRO module memory from its low-address
search. The semi-untethered boot setup
must load this replacement RO component for the new NRO to use it. Back up
your current RO component first. The semi-untethered chain reads the copy at
sdmc:/kaihen/bin/ro/main. Your acquisition tool may also hold its own copy;
update that copy if it does not read the SD-card RO. No HEN or bootstrap
binaries were modified. For a semi-untethered SD boot chain,
SD-CARD/kaihen/bin/bootstrap.bin is the official release file. A PC
acquisition tool may instead read kaiHEN/bootstrap.bin directly.

kaiHEN/source/: Complete source tree without build products or .git metadata.
The changed files are libkaihen/include/kaihen/protocol.h, ro/source/session.cpp,
ro/source/session.h, ro/source/wire.cpp, ro/source/wire.h, and
ro/tests/session_test.cpp. Wine changes are in the project's source checkout.

After booting with the matching RO, launch wine-nx-runtime.nro from hbmenu.
Run the included PE64 then PE32 smoke programs. Return the new logs under
SD-CARD/switch/autorun-nx2/logs/ (or the actual SD-card logs directory).
RO is a resident service started during acquisition. Copying an updated RO
binary to SD while the console is running does not reload it. This package
does not introduce live RO replacement, which requires a separate safe
quiesce and handover facility. The Wine NRO can still be replaced and
relaunched from the SD card without updating RO.

The NRO and RO cross-build and RO host tests pass, but fixed low mapping and
Windows PE execution are NOT yet verified on hardware. A kernel refusal is
possible; do not interpret build success as a working runtime.
'@

Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
if (Test-Path $zip) { Remove-Item -LiteralPath $zip -Force }
$archive = [IO.Compression.ZipFile]::Open($zip,[IO.Compression.ZipArchiveMode]::Create)
try {
    $entry = $archive.CreateEntry('README.txt',[IO.Compression.CompressionLevel]::Optimal)
    $writer = [IO.StreamWriter]::new($entry.Open())
    try { $writer.Write($readme) } finally { $writer.Dispose() }

    foreach ($file in Get-ChildItem -LiteralPath $offline -Recurse -File) {
        $relative = $file.FullName.Substring($offline.Length + 1).Replace('\','/')
        if ($relative -eq 'TEST-INSTRUCTIONS.md') { continue }
        $input = if ($relative -eq 'switch/autorun-nx2/wine-nx-runtime.nro') { $nro } else { $file.FullName }
        [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive,$input,"SD-CARD/$relative",[IO.Compression.CompressionLevel]::Optimal) | Out-Null
    }
    $releaseSd = Join-Path $release 'sdcard'
    foreach ($file in Get-ChildItem -LiteralPath $releaseSd -Recurse -File) {
        $relative = $file.FullName.Substring($releaseSd.Length + 1).Replace('\','/')
        $input = if ($relative -eq 'kaihen/bin/ro/main') { $ro } else { $file.FullName }
        [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive,$input,"SD-CARD/$relative",[IO.Compression.CompressionLevel]::Optimal) | Out-Null
    }
    [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive,$ro,'kaiHEN/ro/main',[IO.Compression.CompressionLevel]::Optimal) | Out-Null
    [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive,(Join-Path $release 'bootstrap.bin'),'SD-CARD/kaihen/bin/bootstrap.bin',[IO.Compression.CompressionLevel]::Optimal) | Out-Null
    [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive,(Join-Path $release 'bootstrap.bin'),'kaiHEN/bootstrap.bin',[IO.Compression.CompressionLevel]::Optimal) | Out-Null
    $licenseDir = Join-Path $release 'licenses'
    foreach ($file in Get-ChildItem -LiteralPath $licenseDir -Recurse -File) {
        $relative = $file.FullName.Substring($licenseDir.Length + 1).Replace('\','/')
        [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive,$file.FullName,"kaiHEN/licenses/$relative",[IO.Compression.CompressionLevel]::Optimal) | Out-Null
    }
    foreach ($file in Get-ChildItem -LiteralPath $source -Recurse -File) {
        $relative = $file.FullName.Substring($source.Length + 1).Replace('\','/')
        if ($relative -match '(^|/)(\.git|build)/') { continue }
        [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive,$file.FullName,"kaiHEN/source/$relative",[IO.Compression.CompressionLevel]::Optimal) | Out-Null
    }
} finally { $archive.Dispose() }
Get-Item $zip | Select-Object FullName,Length
Get-FileHash -Algorithm SHA256 $zip,$nro,$ro | Select-Object Path,Hash
