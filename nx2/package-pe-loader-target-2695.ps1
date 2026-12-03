# Package the NX2 2695 NX2 PE loader target consistency candidate as a Wine-only
# paired update. Preserve installed files, 2688-2690 releases, kernel, RO and kaiHEN.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$build = Join-Path $root 'build'
$sourceNro = Join-Path $build 'upstream-nx2-audit/wine-nx-runtime.nro'
$sourceDll = Join-Path $build 'worker-prime-ntdll-arm64x-pe-2690/ntdll-stripped.dll'
$nroOut = Join-Path $build 'autorun-nx2-pe-loader-target-2695.nro'
$zipOut = Join-Path $build 'autorun-nx2-pe-loader-target-2695-paired-candidate.zip'
$marker = 'nx2-pe-loader-target-2695'
$newSha = 'FB35ABB7D6D88B2B568D549862E5FB2EE0DF0444022BC79EAA5CDB632B0E4566'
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
    throw 'NRO has not linked the matched 2695/2690 PE and 2688 rollback DLL protections'
}
if ($dll.Length -ne 2293760 -or (Get-FileHash -LiteralPath $sourceDll -Algorithm SHA256).Hash -ne $newSha) {
    throw 'PE ntdll is not the validated compact ARM64X v2 relocation candidate'
}
foreach ($target in @('wine-horizon-real.dir', 'wine-virtual-real.dir', 'wine-ntdll-loader-real.dir')) {
    $flags = Join-Path $build "upstream-nx2-audit/CMakeFiles/$target/flags.make"
    if (!(Test-Path $flags) -or !(Select-String -LiteralPath $flags -Pattern '__SWITCH2__' -Quiet)) {
        throw "Cross-target not configured for NX2: $target"
    }
}

$nroPath = 'switch/autorun-nx2/wine-nx-runtime.nro'
$dllPath = 'switch/autorun-nx2/drive_c/windows/system32/ntdll.dll'
$readme = @"
Autorun NX2 2695 -- NX2 PE loader target consistency *candidate*, Wine-only paired update
Build marker: $marker

Replace BOTH Wine files in this archive while Autorun is closed, after backing
up the existing versions. Keep the installed 2688 backup available for rollback.
No kernel, RO, kaiHEN, forwarder or dependencies are included or modified.
The strict ntdll DLL protection still accepts both original 2688 hashes and
the validated 2689 and 2690 source-built full/compact hashes; the old repository DLL
remains incompatible and is deliberately rejected.
Native Winsock getaddrinfo now returns WSAEFAULT for missing size or output
pointers instead of dereferencing them. The host regression passed under
ASan/UBSan. Network behavior on hardware remains unverified.
The setup resume queue now retains complete entries up to 64 KiB and does
not remove a path that exceeds the launch buffer. Source-derived host tests
passed under ASan/UBSan; on-device resume remains unverified.
The stall watcher now logs whether its thread starts; both PE startup paths
report the kernel's code, stack and TEB mapping states before entering PE
code. These are common handoff diagnostics, not a demonstrated startup fix.
The standalone PE loader target now uses the same NX2 platform definition as
the Unix ntdll objects. This restores the PE32 handoff report omitted by the
mixed-target build; it is not evidence that the heap call succeeds.

PE32: Existing relocation and native bootstrap tests pass; the physical
2693 run still stopped at heap-call-enter. A successful heap return remains
UNVERIFIED. Check heap-call-return,
then real nx2-pe32-smoke.exe guest output.
PE64: The FEX preloader stage-3 store now precedes restoration of guest
X2/X3 registers rather than corrupting them before the exception-return SVC.
Earlier TEB/X18 correction remains. Loader entry is physically UNVERIFIED.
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
