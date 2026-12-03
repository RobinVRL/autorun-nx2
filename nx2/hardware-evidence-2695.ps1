# Prepare and collect physical 2695 PE32/PE64 evidence without rebuilding Wine.
# Dry-run by default. Only edits files in the explicitly supplied SD root on -Apply.
param(
    [Parameter(Mandatory = $true)] [string]$SdRoot,
    [ValidateSet('Prepare','SelectPE64','SelectPE32','Collect')] [string]$Action = 'Prepare',
    [switch]$Apply
)

$ErrorActionPreference = 'Stop'
$project = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$nro = Join-Path $project 'build\autorun-nx2-pe-loader-target-2695-paired-candidate\switch\autorun-nx2\wine-nx-runtime.nro'
$dll = Join-Path $project 'build\worker-prime-ntdll-arm64x-pe-2690\ntdll-stripped.dll'
$zip = Join-Path $project 'build\autorun-nx2-pe-loader-target-2695-paired-candidate.zip'
$nroHash = 'DF0BBB62256AB21580D78BEBA79B922559EE314FE472FEC5E2872D6E0B21BF7A'
$dllHash = 'FB35ABB7D6D88B2B568D549862E5FB2EE0DF0444022BC79EAA5CDB632B0E4566'
$zipHash = '3CC7B5CE5C1416BC262BCAFBBD4AE073D5557FEBADFE993B65844BFEE1C96C40'

function Hash-Of([string]$path) {
    if (!(Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing file: $path" }
    return (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash
}
function Require-Hash([string]$path, [string]$expected) {
    $actual = Hash-Of $path
    if ($actual -ne $expected) { throw "Unexpected SHA256: $path`nExpected: $expected`nActual:   $actual" }
}

Require-Hash $nro $nroHash
Require-Hash $dll $dllHash
Require-Hash $zip $zipHash

if (!(Test-Path -LiteralPath $SdRoot -PathType Container)) { throw "SD root not found: $SdRoot" }
$sd = (Resolve-Path -LiteralPath $SdRoot).Path
$runtime = Join-Path $sd 'switch\autorun-nx2'
$installedNro = Join-Path $runtime 'wine-nx-runtime.nro'
$installedDll = Join-Path $runtime 'drive_c\windows\system32\ntdll.dll'
if (!(Test-Path -LiteralPath $installedNro -PathType Leaf) -or
    !(Test-Path -LiteralPath $installedDll -PathType Leaf)) {
    throw "Not an existing Autorun NX2 SD layout: $runtime (both installed Wine files required)"
}
if ($sd.TrimEnd('\') -eq $project.TrimEnd('\')) { throw 'Refusing to use the project directory as an SD root' }

Write-Host "SD root: $sd"
Write-Host "Action: $Action; Apply=$Apply"

if ($Action -eq 'Prepare') {
    $oldNroHash = Hash-Of $installedNro
    $oldDllHash = Hash-Of $installedDll
    Write-Host "Wine NRO: $oldNroHash -> $nroHash"
    Write-Host "Wine PE ntdll: $oldDllHash -> $dllHash"
    if ($oldNroHash -eq $nroHash -and $oldDllHash -eq $dllHash) {
        Write-Host 'Matched 2695 pair already installed; no files replaced.'
        return
    }
    if (!$Apply) {
        Write-Host 'DRY RUN: close Autorun, confirm the SD drive, then re-run Prepare -Apply.'
        return
    }
    $backup = Join-Path $runtime ("backups\pre-2695-evidence-" + (Get-Date -Format 'yyyyMMdd-HHmmss-fffffff'))
    if (Test-Path -LiteralPath $backup) { throw "Backup already exists: $backup" }
    New-Item -ItemType Directory -Path $backup | Out-Null
    $backupNro = Join-Path $backup 'wine-nx-runtime.nro'
    $backupDll = Join-Path $backup 'ntdll.dll'
    Copy-Item -LiteralPath $installedNro -Destination $backupNro
    Copy-Item -LiteralPath $installedDll -Destination $backupDll
    Require-Hash $backupNro $oldNroHash
    Require-Hash $backupDll $oldDllHash
    $tmpNro = "$installedNro.2695.new"
    $tmpDll = "$installedDll.2695.new"
    if ((Test-Path -LiteralPath $tmpNro) -or (Test-Path -LiteralPath $tmpDll)) {
        throw 'Stale 2695 staging file exists; backups were kept, but no installed file changed.'
    }
    try {
        Copy-Item -LiteralPath $nro -Destination $tmpNro
        Copy-Item -LiteralPath $dll -Destination $tmpDll
        Require-Hash $tmpNro $nroHash
        Require-Hash $tmpDll $dllHash
        Copy-Item -LiteralPath $tmpNro -Destination $installedNro -Force
        Require-Hash $installedNro $nroHash
        Copy-Item -LiteralPath $tmpDll -Destination $installedDll -Force
        Require-Hash $installedDll $dllHash
    }
    catch {
        $failure = $_
        Copy-Item -LiteralPath $backupNro -Destination $installedNro -Force
        Copy-Item -LiteralPath $backupDll -Destination $installedDll -Force
        Require-Hash $installedNro $oldNroHash
        Require-Hash $installedDll $oldDllHash
        throw "Installation failed; both original files restored. $failure"
    }
    finally {
        if (Test-Path -LiteralPath $tmpNro) { Remove-Item -LiteralPath $tmpNro -Force }
        if (Test-Path -LiteralPath $tmpDll) { Remove-Item -LiteralPath $tmpDll -Force }
    }
    @(
        'Autorun NX2 2695 physical evidence deployment'
        "old_nro_sha256=$oldNroHash"
        "old_ntdll_sha256=$oldDllHash"
        "new_nro_sha256=$nroHash"
        "new_ntdll_sha256=$dllHash"
        "paired_zip_sha256=$zipHash"
        'kernel_ro_kaihen_forwarder_dependencies_unchanged=true'
    ) | Set-Content -LiteralPath (Join-Path $backup 'deployment-manifest.txt') -Encoding ASCII
    Write-Host "PASS: 2695 installed, both hashes verified, originals saved at $backup"
    return
}

if ($Action -eq 'SelectPE64' -or $Action -eq 'SelectPE32') {
    Require-Hash $installedNro $nroHash
    Require-Hash $installedDll $dllHash
    $exe = if ($Action -eq 'SelectPE64') { 'nx2-pe64-smoke.exe' } else { 'nx2-pe32-smoke.exe' }
    $testExe = Join-Path $runtime "drive_c\$exe"
    if (!(Test-Path -LiteralPath $testExe -PathType Leaf)) { throw "Missing original PE smoke executable: $testExe" }
    $marker = Join-Path $runtime 'headless-test.txt'
    $value = "sdmc:/switch/autorun-nx2/drive_c/$exe"
    Write-Host "Will select $value using $marker"
    if (!$Apply) { Write-Host 'DRY RUN: save the previous test log before choosing the next smoke test.'; return }
    if (Test-Path -LiteralPath $marker) {
        $backupMarker = Join-Path $runtime ("backups\headless-before-2695-" + (Get-Date -Format 'yyyyMMdd-HHmmss-fffffff') + '.txt')
        $backupDir = Split-Path -Parent $backupMarker
        if (!(Test-Path -LiteralPath $backupDir)) { New-Item -ItemType Directory -Path $backupDir -Force | Out-Null }
        Copy-Item -LiteralPath $marker -Destination $backupMarker
        Write-Host "Prior headless selection backed up: $backupMarker"
    }
    [IO.File]::WriteAllText($marker, "$value`n", [Text.Encoding]::ASCII)
    if ([IO.File]::ReadAllText($marker).Trim() -ne $value) { throw 'Headless marker verification failed' }
    Write-Host "PASS: $exe selected. Launch Wine NRO from hbmenu with no program arguments."
    return
}

# Collect immediately after PE64, BEFORE switching to PE32; runtime log is reopened by each launch.
$logs = Join-Path $runtime 'logs'
$output = Join-Path $project ("build\hardware-evidence-2695\" + (Get-Date -Format 'yyyyMMdd-HHmmss-fffffff'))
Write-Host "Capture destination: $output"
if (!$Apply) { Write-Host 'DRY RUN: re-run Collect -Apply after the on-device test.'; return }
New-Item -ItemType Directory -Path $output | Out-Null
$count = 0
foreach ($name in @('autorun_runtime.log','nx2-pe64-smoke.log','nx2-pe32-smoke.log')) {
    $src = Join-Path $logs $name
    if (Test-Path -LiteralPath $src -PathType Leaf) {
        Copy-Item -LiteralPath $src -Destination (Join-Path $output $name)
        $count++
        Write-Host "Copied $name"
    }
    else { Write-Warning "Not present: $src" }
}
foreach ($name in @('autorun-nx2-pe64.log','autorun-nx2-pe32.log')) {
    $src = Join-Path (Join-Path $runtime 'drive_c') $name
    if (Test-Path -LiteralPath $src -PathType Leaf) {
        Copy-Item -LiteralPath $src -Destination (Join-Path $output $name)
        $count++
    }
}
if (!$count) { Write-Warning 'No available logs. Inspect the on-screen result and any platform crash report.' }
$programLog = Join-Path $output 'autorun_runtime.log'
if (Test-Path -LiteralPath $programLog) {
    if (!(Select-String -LiteralPath $programLog -Pattern 'nx2-pe-loader-target-2695' -SimpleMatch -Quiet)) {
        Write-Warning 'Current autorun_runtime.log has no 2695 marker; this run may not use the intended NRO.'
    }
}
if ($count) { Write-Host "PASS: captured $count files without altering the SD logs at $output" }
else { Write-Host "CAPTURE INCOMPLETE: 0 files found; empty evidence folder at $output" }
