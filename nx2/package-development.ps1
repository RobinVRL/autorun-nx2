# Create an immutable, verified NX2 Wine deployment archive from a completed NRO build.
# This updates only Wine files; it never touches the installed Switch environment.
param(
    [Parameter(Mandatory = $true)][string]$ReleaseName,
    [string]$NroSource,
    [string]$DllSource
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$build = Join-Path $root 'build'
if ($ReleaseName -notmatch '^[a-zA-Z0-9][a-zA-Z0-9_-]{2,48}$') {
    throw 'ReleaseName must contain only letters, numbers, hyphens and underscores.'
}
if (!$NroSource) { $NroSource = Join-Path $build 'upstream-nx2-audit\wine-nx-runtime.nro' }
if (!$DllSource) {
    # The repository's generic horizon-dlls ntdll is NOT the verified ARM64X PE DLL.
    $DllSource = Join-Path $build 'autorun-nx2-pe-bti-2704-nro-only\switch\ntdll.dll'
}
$nroOutput = Join-Path $build "autorun-nx2-$ReleaseName.nro"
$zipOutput = Join-Path $build "autorun-nx2-$ReleaseName.zip"
$stage = Join-Path $build "autorun-nx2-$ReleaseName-stage"
foreach ($inputPath in @($NroSource, $DllSource)) {
    if (!(Test-Path -LiteralPath $inputPath -PathType Leaf)) { throw "Missing required input: $inputPath" }
}
foreach ($outputPath in @($nroOutput, $zipOutput, $stage)) {
    if (Test-Path -LiteralPath $outputPath) { throw "Preserving existing output; refusing overwrite: $outputPath" }
}

$runtimeSource = Get-Content -LiteralPath (Join-Path $root 'upstream\horizon-wine\source\runtime.c') -Raw
$match = [regex]::Match($runtimeSource, '#define WINE_NX_RUNTIME_BUILD "([^"]+)"')
if (!$match.Success) { throw 'Missing NX2 runtime build marker' }
$marker = $match.Groups[1].Value
$nro = [IO.File]::ReadAllBytes($NroSource)
if ($nro.Length -lt 20 -or [Text.Encoding]::ASCII.GetString($nro, 16, 4) -ne 'NRO0') {
    throw 'NX2 output is not an NRO0 binary'
}
$text = [Text.Encoding]::ASCII.GetString($nro)
if (!$text.Contains($marker)) { throw "Compiled NRO does not contain source marker $marker" }
$expectedDllHash = 'FB35ABB7D6D88B2B568D549862E5FB2EE0DF0444022BC79EAA5CDB632B0E4566'
$actualDllHash = (Get-FileHash -LiteralPath $DllSource -Algorithm SHA256).Hash
$dllLength = (Get-Item -LiteralPath $DllSource).Length
if ($actualDllHash -ne $expectedDllHash -or $dllLength -ne 2293760) {
    throw "The selected DLL does not match the paired verified ARM64X build: $actualDllHash ($dllLength bytes)"
}
$priorProtectedDll = 'ea2b06b23ed2e0ec567462bb3d8b71db3512a1dd36f0b7f93d8078a390210ca6'
if (!$text.Contains($expectedDllHash.ToLowerInvariant()) -or !$text.Contains($priorProtectedDll)) {
    throw 'Compiled NRO is missing the pinned current/rollback ntdll DLL guard'
}
foreach ($target in @('wine-horizon-real.dir', 'wine-virtual-real.dir', 'wine-ntdll-loader-real.dir')) {
    $flags = Join-Path $build "upstream-nx2-audit\CMakeFiles\$target\flags.make"
    if (!(Test-Path -LiteralPath $flags) -or !(Select-String -LiteralPath $flags -Pattern '__SWITCH2__' -Quiet)) {
        throw "Missing NX2 compiler flags for $target"
    }
}

$nroHash = (Get-FileHash -LiteralPath $NroSource -Algorithm SHA256).Hash
$nroRel = 'switch/autorun-nx2/wine-nx-runtime.nro'
$dllRel = 'switch/autorun-nx2/drive_c/windows/system32/ntdll.dll'
$readme = @"
Autorun NX2 development deployment: $ReleaseName
Build marker: $marker

Copy the two files in this archive to the matching paths on the SD card.
Close Autorun first, and back up the installed NRO and DLL before replacing.
The ZIP paths are relative to the root of the SD card.

$nroRel
SHA256 $nroHash
$dllRel
SHA256 $actualDllHash

The source-pinned ARM64X ntdll.dll is required; do not substitute the generic
ntdll.dll from the horizon-dlls repository. The NRO retains the strict DLL
identity and rollback protections.

This package does not replace kernel, RO, kaiHEN, forwarder or dependencies.
The latest available hardware tests stopped in PE32 RtlCreateHeap and the PE64
ARM64EC loader transition. New hardware verification is required before any
claim of full Windows application execution or playable games.

Run nx2-pe32-smoke.exe and nx2-pe64-smoke.exe separately on Switch 2, and
collect their logs plus autorun_runtime.log and any console crash record.
"@
$checksums = @"
$nroHash  $nroRel
$actualDllHash  $dllRel
"@

$stageRuntime = Join-Path $stage 'switch\autorun-nx2'
$stageSystem32 = Join-Path $stageRuntime 'drive_c\windows\system32'
New-Item -ItemType Directory -Force -Path $stageSystem32 | Out-Null
Copy-Item -LiteralPath $NroSource -Destination (Join-Path $stageRuntime 'wine-nx-runtime.nro')
Copy-Item -LiteralPath $DllSource -Destination (Join-Path $stageSystem32 'ntdll.dll')
[IO.File]::WriteAllText((Join-Path $stage 'README.txt'), $readme, [Text.Encoding]::UTF8)
[IO.File]::WriteAllText((Join-Path $stage 'SHA256SUMS.txt'), $checksums, [Text.Encoding]::UTF8)
Copy-Item -LiteralPath $NroSource -Destination $nroOutput

Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$entries = @($nroRel, $dllRel, 'README.txt', 'SHA256SUMS.txt')
$zip = [IO.Compression.ZipFile]::Open($zipOutput, [IO.Compression.ZipArchiveMode]::Create)
try {
    foreach ($relative in $entries) {
        $source = Join-Path $stage ($relative.Replace('/', '\'))
        $entry = $zip.CreateEntry($relative, [IO.Compression.CompressionLevel]::Optimal)
        $srcStream = [IO.File]::OpenRead($source)
        $dstStream = $entry.Open()
        try { $srcStream.CopyTo($dstStream) }
        finally { $dstStream.Dispose(); $srcStream.Dispose() }
    }
}
finally { $zip.Dispose() }

$zip = [IO.Compression.ZipFile]::OpenRead($zipOutput)
try {
    if ($zip.Entries.Count -ne $entries.Count) { throw 'ZIP has an unexpected number of entries' }
    foreach ($relative in $entries) {
        $entry = $zip.GetEntry($relative)
        if ($null -eq $entry) { throw "Missing ZIP entry: $relative" }
        $expected = Get-FileHash -LiteralPath (Join-Path $stage ($relative.Replace('/', '\'))) -Algorithm SHA256
        $stream = $entry.Open()
        $sha = [Security.Cryptography.SHA256]::Create()
        try { $actual = [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '') }
        finally { $sha.Dispose(); $stream.Dispose() }
        if ($actual -ne $expected.Hash) { throw "ZIP payload checksum mismatch: $relative" }
    }
}
finally { $zip.Dispose() }

Write-Host "PASS: NX2 marker=$marker, NRO0 header, strict DLL guard and all ZIP payload hashes"
Write-Host "NRO: $nroOutput"
Write-Host "NRO_SHA256: $nroHash"
Write-Host "DLL_SHA256: $actualDllHash"
Write-Host "ZIP: $zipOutput"
Write-Host "ZIP_SHA256: $((Get-FileHash -LiteralPath $zipOutput -Algorithm SHA256).Hash)"
