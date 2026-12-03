# Package the NX2 2689 PE-heap candidate as a Wine-only *paired* update.
# Preserve all installed files, the 2688 release, kernel, RO and kaiHEN.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$build = Join-Path $root 'build'
$sourceNro = Join-Path $build 'upstream-nx2-audit/wine-nx-runtime.nro'
$sourceDll = Join-Path $build 'worker2-ntdll-arm64x-pe-v2/ntdll-stripped.dll'
$nroOut = Join-Path $build 'autorun-nx2-pe-heap-2689.nro'
$zipOut = Join-Path $build 'autorun-nx2-pe-heap-2689-paired-candidate.zip'
$marker = 'nx2-pe-heap-x18-2689'
$newSha = '11C7B65E3F8D16A07388AA8F588528AE817D003D577DB8DA3DD0005F13E2D165'
$oldSha = 'EA2B06B23ED2E0EC567462BB3D8B71DB3512A1DD36F0B7F93D8078A390210CA6'

foreach ($source in @($sourceNro, $sourceDll)) {
    if (!(Test-Path -LiteralPath $source -PathType Leaf)) { throw "Missing built Wine file: $source" }
}
foreach ($output in @($nroOut, $zipOut)) {
    if (Test-Path -LiteralPath $output) { throw "Preserving existing artifact, refusing overwrite: $output" }
}
$nro = [IO.File]::ReadAllBytes($sourceNro)
$dll = [IO.File]::ReadAllBytes($sourceDll)
if ($nro.Length -lt 20 -or [Text.Encoding]::ASCII.GetString($nro,16,4) -ne 'NRO0') {
    throw 'Wine runtime does not have an NRO0 header at offset 16'
}
$nroText = [Text.Encoding]::ASCII.GetString($nro)
if (!$nroText.Contains($marker)) { throw "Wine runtime missing build marker $marker" }
if (!$nroText.Contains($newSha.ToLowerInvariant()) -or
    !$nroText.Contains($oldSha.ToLowerInvariant())) {
    throw 'NRO has not linked both new PE-heap and 2688 rollback DLL protections'
}
if ($dll.Length -ne 2293760 -or (Get-FileHash -LiteralPath $sourceDll -Algorithm SHA256).Hash -ne $newSha) {
    throw 'PE ntdll is not the validated compact ARM64X v2 heap candidate'
}
foreach ($target in @('wine-horizon-real.dir', 'wine-virtual-real.dir')) {
    $flags = Join-Path $build "upstream-nx2-audit/CMakeFiles/$target/flags.make"
    if (!(Test-Path $flags) -or !(Select-String -LiteralPath $flags -Pattern '__SWITCH2__' -Quiet)) {
        throw "Cross-target not configured for NX2: $target"
    }
}

$nroPath = 'switch/autorun-nx2/wine-nx-runtime.nro'
$dllPath = 'switch/autorun-nx2/drive_c/windows/system32/ntdll.dll'
$readme = @"
Autorun NX2 2689 -- PE32 native heap *candidate*, Wine-only paired update
Build marker: $marker

Replace BOTH Wine files in this archive while Autorun is closed, after backing
up the existing versions. Keep the installed 2688 backup available for rollback.
No kernel, RO, kaiHEN, forwarder or dependencies are included or modified.
The strict ntdll DLL protection still accepts both original 2688 hashes and
the validated 2689 source-built full/compact hashes; the old repository DLL
remains incompatible and is deliberately rejected.

PE32: tests pass for combined heap reserve/commit and partial rollback, but
physical RtlCreateHeap return is still unverified. Check heap-call-return,
then real nx2-pe32-smoke.exe guest output.
PE64: A source-backed TEB/X18 continuation fallback is included for native
AMD64-context NtContinue calls. Its effect on the first FEX loader handoff and
actual PE loader entry remains UNVERIFIED on physical hardware.
Check the nx2-pe64-smoke.exe log and loader-entry markers.
Return both smoke logs and autorun_runtime.log from switch/autorun-nx2/logs.
This package is not evidence of Windows gameplay or successful graphics.
"@

Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$items = @(
    @{ Path=$nroPath; Bytes=$nro },
    @{ Path=$dllPath; Bytes=$dll },
    @{ Path='README.txt'; Bytes=[Text.Encoding]::UTF8.GetBytes($readme) }
)
Copy-Item -LiteralPath $sourceNro -Destination $nroOut
try {
    $zip = [IO.Compression.ZipFile]::Open($zipOut, [IO.Compression.ZipArchiveMode]::Create)
    try {
        foreach ($item in $items) {
            $entry = $zip.CreateEntry($item.Path, [IO.Compression.CompressionLevel]::Optimal)
            $stream = $entry.Open()
            try { $stream.Write($item.Bytes, 0, $item.Bytes.Length) }
            finally { $stream.Dispose() }
        }
    }
    finally { $zip.Dispose() }

    $zip = [IO.Compression.ZipFile]::OpenRead($zipOut)
    try {
        if ($zip.Entries.Count -ne 3) { throw 'Unexpected ZIP entry count' }
        foreach ($item in $items) {
            $entry = $zip.GetEntry($item.Path)
            if ($null -eq $entry -or $entry.Length -ne $item.Bytes.Length) {
                throw "ZIP payload missing or wrong size: $($item.Path)"
            }
            $stream = $entry.Open()
            try {
                $digest = [Security.Cryptography.SHA256]::Create()
                try { $actual = [BitConverter]::ToString($digest.ComputeHash($stream)).Replace('-','') }
                finally { $digest.Dispose() }
            }
            finally { $stream.Dispose() }
            $expected = [BitConverter]::ToString(([Security.Cryptography.SHA256]::Create()).ComputeHash($item.Bytes)).Replace('-','')
            if ($actual -ne $expected) { throw "Embedded file content mismatch: $($item.Path)" }
        }
    }
    finally { $zip.Dispose() }
    Write-Host "NRO=$nroOut"
    Write-Host "NRO_SHA256=$((Get-FileHash -LiteralPath $nroOut -Algorithm SHA256).Hash)"
    Write-Host "DLL_SHA256=$newSha"
    Write-Host "PAIRED_ZIP=$zipOut"
    Write-Host "ZIP_SHA256=$((Get-FileHash -LiteralPath $zipOut -Algorithm SHA256).Hash)"
    Write-Host 'PASS: NRO0, NX2 marker, old/new strict DLL guard, PE DLL hash and all ZIP contents'
}
catch {
    if (Test-Path $zipOut) { Remove-Item -LiteralPath $zipOut -Force }
    if (Test-Path $nroOut) { Remove-Item -LiteralPath $nroOut -Force }
    throw
}
