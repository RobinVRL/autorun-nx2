# Package ONLY the already-cross-built Wine NX2 runtime. Does not touch
# the forwarder, RO, kaiHEN, installed kernel interface or dependency payloads.
param(
    [Parameter(Mandatory=$true)][string]$Version,
    [Parameter(Mandatory=$true)][string]$BuildMarker
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$build = Join-Path $root 'build'
$source = Join-Path $build 'upstream-nx2-audit/wine-nx-runtime.nro'
$staged = Join-Path $root 'switch/autorun-nx2/wine-nx-runtime.nro'
$stem = "autorun-nx2-$Version"
$nro = Join-Path $build "$stem.nro"
$zip = Join-Path $build "$stem-nro-only.zip"
$readmePath = 'README.txt'
$nroPath = 'switch/autorun-nx2/wine-nx-runtime.nro'

if (!(Test-Path -LiteralPath $source)) { throw "Missing cross-built NRO: $source" }
if (Test-Path -LiteralPath $nro) { throw "Release already exists: $nro" }
if (Test-Path -LiteralPath $zip) { throw "Release already exists: $zip" }

$bytes = [IO.File]::ReadAllBytes($source)
if ($bytes.Length -lt 20 -or [Text.Encoding]::ASCII.GetString($bytes,16,4) -ne 'NRO0') {
    throw "Invalid NRO0 header at byte offset 16"
}
if (-not [Text.Encoding]::ASCII.GetString($bytes).Contains($BuildMarker)) {
    throw "Build marker '$BuildMarker' is missing from NRO"
}
foreach ($target in @('wine-horizon-real.dir','wine-virtual-real.dir')) {
    $flags = Join-Path $build "upstream-nx2-audit/CMakeFiles/$target/flags.make"
    if (!(Test-Path -LiteralPath $flags) -or
        !(Select-String -LiteralPath $flags -Pattern '__SWITCH2__' -Quiet)) {
        throw "Missing __SWITCH2__ cross-target definition: $flags"
    }
}
if (!(Test-Path -LiteralPath $staged) -or
    (Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash -ne
    (Get-FileHash -LiteralPath $staged -Algorithm SHA256).Hash) {
    throw 'Staged Wine runtime differs from cross-built NRO'
}

$readme = @"
Autorun NX2 Wine-only runtime $Version
Build marker: $BuildMarker

Only replace sdmc:/switch/autorun-nx2/wine-nx-runtime.nro with the NRO in
this archive. Close and relaunch Autorun NX2; no Switch restart is required.
No kaiHEN, RO, kernel, forwarder or dependency files are included or changed.

Run the genuine nx2-pe64-smoke.exe first, followed by nx2-pe32-smoke.exe.
Return the three logs in sdmc:/switch/autorun-nx2/logs:
nx2-pe64-smoke.log, nx2-pe32-smoke.log and autorun_runtime.log.
If reached, collect drive_c/autorun-nx2-pe64.log and
drive_c/autorun-nx2-pe32.log for actual guest execution proof.

Hardware Windows execution, Vulkan presentation, input and gameplay must
be demonstrated on a physical Switch 2; build success does not prove them.
"@

# Create an archive with two explicitly named POSIX-style paths, including on
# Windows PowerShell 5.1 (ZipFile.CreateFromDirectory emits backslashes there).
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
Copy-Item -LiteralPath $source -Destination $nro
try {
    $archive = [IO.Compression.ZipFile]::Open($zip,[IO.Compression.ZipArchiveMode]::Create)
    try {
        foreach ($item in @(@{Path=$nroPath;Bytes=$bytes},
                           @{Path=$readmePath;Bytes=[Text.Encoding]::UTF8.GetBytes($readme)})) {
            $entry = $archive.CreateEntry($item.Path,[IO.Compression.CompressionLevel]::Optimal)
            $output = $entry.Open()
            try { $output.Write($item.Bytes,0,$item.Bytes.Length) } finally { $output.Dispose() }
        }
    } finally { $archive.Dispose() }

    $archive = [IO.Compression.ZipFile]::OpenRead($zip)
    try {
        $entries = @($archive.Entries | ForEach-Object { $_.FullName })
        if ($entries.Count -ne 2 -or
            !($entries -contains $nroPath) -or !($entries -contains $readmePath)) {
            throw "Archive has unexpected contents: $entries"
        }
        $entry = $archive.GetEntry($nroPath)
        if ($entry.Length -ne $bytes.Length) { throw 'ZIP payload size mismatch' }
        $stream = $entry.Open()
        try {
            $sha = [Security.Cryptography.SHA256]::Create()
            try {
                $embeddedHash = [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-','')
            } finally { $sha.Dispose() }
        } finally { $stream.Dispose() }
    } finally { $archive.Dispose() }
    $nroHash = (Get-FileHash -LiteralPath $nro -Algorithm SHA256).Hash
    if ($embeddedHash -ne $nroHash) { throw 'Embedded NRO SHA-256 differs' }
    Write-Host "NRO=$nro"
    Write-Host "NRO_BYTES=$($bytes.Length)"
    Write-Host "NRO_SHA256=$nroHash"
    Write-Host "ZIP=$zip"
    Write-Host "ZIP_SHA256=$((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash)"
    Write-Host "NRO0 and $BuildMarker confirmed; __SWITCH2__ confirmed; ZIP has only README and matched Wine NRO."
} catch {
    if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip }
    if (Test-Path -LiteralPath $nro) { Remove-Item -LiteralPath $nro }
    throw
}
