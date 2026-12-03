# Deploy only the source-validated 2684 Wine NRO and matching ARM64X PE ntdll.
# Requires an explicitly selected mounted SD root and -Apply for any writes.
# Does not touch a console kernel, kaiHEN, RO, dependencies or forwarder.
param(
    [Parameter(Mandatory = $true)]
    [string]$SdRoot,
    [switch]$Apply
)

$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$nro = Join-Path $project 'build\autorun-nx2-attach-recovery-2684.nro'
$dll = Join-Path $project 'build\worker2-ntdll-arm64x-pe-v2\ntdll-stripped-2684.dll'
$expectedNro = '93D3C28E10112103CDF8272863B2B394572D6F338E2D242941E4BFB3BE4D6577'
$expectedDll = 'DC024B9E3F13BE5B9DE338C4EE6E223C27B7351F28089FA62CB7BDE6BECC4749'

function Require-Hash([string]$path, [string]$expected) {
    if (!(Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing file: $path" }
    $actual = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash
    if ($actual -ne $expected) { throw "SHA256 mismatch $path expected=$expected actual=$actual" }
}

Require-Hash $nro $expectedNro
Require-Hash $dll $expectedDll

$check = Join-Path $PSScriptRoot 'check-pe-ntdll-v2.py'
& py -3 $check $dll
if ($LASTEXITCODE -ne 0) { throw 'Source-built ARM64X PE DLL failed ABI validation.' }

if (!(Test-Path -LiteralPath $SdRoot -PathType Container)) { throw "SD root missing: $SdRoot" }
$sd = (Resolve-Path -LiteralPath $SdRoot).Path
$runtime = Join-Path $sd 'switch\autorun-nx2'
$installedNro = Join-Path $runtime 'wine-nx-runtime.nro'
$installedDll = Join-Path $runtime 'drive_c\windows\system32\ntdll.dll'
if (!(Test-Path -LiteralPath $installedNro -PathType Leaf)) {
    throw "Expected existing Wine NRO not found at $installedNro; check SD root"
}
if (!(Test-Path -LiteralPath $installedDll -PathType Leaf)) {
    throw "Expected existing Wine PE ntdll not found at $installedDll; check SD root"
}

$currentNroHash = (Get-FileHash -LiteralPath $installedNro -Algorithm SHA256).Hash
$currentDllHash = (Get-FileHash -LiteralPath $installedDll -Algorithm SHA256).Hash
Write-Host "SD root: $sd"
Write-Host "Wine runtime NRO $currentNroHash -> $expectedNro"
Write-Host "Wine ARM64X PE ntdll $currentDllHash -> $expectedDll"
if (!$Apply) {
    Write-Host 'DRY RUN. Re-run with -Apply after closing Autorun to create backups and install the two Wine-only files.'
    exit 0
}

$backupsRoot = Join-Path $runtime 'backups'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$backup = Join-Path $backupsRoot "pre-2684-pe-v2-$stamp"
if (Test-Path -LiteralPath $backup) { throw "Backup already exists: $backup" }
New-Item -ItemType Directory -Path $backup -Force | Out-Null
$backupNro = Join-Path $backup 'wine-nx-runtime.nro'
$backupDll = Join-Path $backup 'ntdll.dll'
Copy-Item -LiteralPath $installedNro -Destination $backupNro
Copy-Item -LiteralPath $installedDll -Destination $backupDll
Require-Hash $backupNro $currentNroHash
Require-Hash $backupDll $currentDllHash

$nroTemp = "$installedNro.2684.new"
$dllTemp = "$installedDll.2684.new"
if ((Test-Path -LiteralPath $nroTemp) -or (Test-Path -LiteralPath $dllTemp)) {
    throw 'Stale deployment temp file exists. Check it before any replacement.'
}
try {
    Copy-Item -LiteralPath $nro -Destination $nroTemp
    Copy-Item -LiteralPath $dll -Destination $dllTemp
    Require-Hash $nroTemp $expectedNro
    Require-Hash $dllTemp $expectedDll
    # FAT/exFAT cannot guarantee ReplaceFile's atomic NTFS semantics. Retain
    # verified backups and make post-copy verification mandatory on SD media.
    Copy-Item -LiteralPath $nroTemp -Destination $installedNro -Force
    Require-Hash $installedNro $expectedNro
    Copy-Item -LiteralPath $dllTemp -Destination $installedDll -Force
    Require-Hash $installedDll $expectedDll
}
catch {
    $deploymentError = $_
    # Restore both original Wine files, even if only the first copy changed.
    Copy-Item -LiteralPath $backupNro -Destination $installedNro -Force
    Copy-Item -LiteralPath $backupDll -Destination $installedDll -Force
    Require-Hash $installedNro $currentNroHash
    Require-Hash $installedDll $currentDllHash
    throw "Deployment failed and original Wine files restored: $deploymentError"
}
finally {
    if (Test-Path -LiteralPath $nroTemp) { Remove-Item -LiteralPath $nroTemp -Force }
    if (Test-Path -LiteralPath $dllTemp) { Remove-Item -LiteralPath $dllTemp -Force }
}

@(
    'Autorun NX2 source-matched Wine deploy 2684 PE loader v2'
    "old_nro_sha256=$currentNroHash"
    "new_nro_sha256=$expectedNro"
    "old_ntdll_sha256=$currentDllHash"
    "new_ntdll_sha256=$expectedDll"
    'kernel_ro_kaihen_dependencies_unchanged=true'
) | Set-Content -LiteralPath (Join-Path $backup 'deployment-manifest.txt') -Encoding ASCII
Write-Host "Both Wine-only replacements verified; original files backed up at $backup"
Write-Host 'Exit complete. Relaunch Autorun without a Switch restart; run PE64 smoke FIRST, PE32 smoke SECOND.'
