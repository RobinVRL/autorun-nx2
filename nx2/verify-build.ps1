# Static regression checks for the actual NX2 build and offline test payload.
# This deliberately never executes PE binaries or substitutes for hardware.
# The current source pairs the 2688 NRO with the 2685 compact PE ntdll. Pass
# -PeNtdllV2:$false only when auditing a deliberately older pinned stage.
param([switch]$PeNtdllV2 = $true)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$nro = Join-Path $root 'switch\autorun-nx2\wine-nx-runtime.nro'
$elf = Join-Path $root 'build\upstream-nx2-audit\wine-nx-runtime.elf'
$stage = Join-Path $root $(if ($PeNtdllV2) { 'build\nx2-offline-2688-v2\switch\autorun-nx2' }
                            else { 'build\nx2-offline\switch\autorun-nx2' })
$auditFile = Join-Path $stage 'nx2-payload-audit.json'
$readelf = 'C:\devkitPro\devkitA64\bin\aarch64-none-elf-readelf.exe'
$readobj = 'C:\Program Files\LLVM\bin\llvm-readobj.exe'
$buildDir = Join-Path $root 'build\upstream-nx2-audit'
# The imported FEX contract checker invokes llvm-readobj by executable name.
# Keep its subprocess environment consistent with the explicit tool above.
if (Test-Path -LiteralPath $readobj -PathType Leaf) {
    $env:Path = "$(Split-Path -Parent $readobj);$env:Path"
}

function Assert-True([bool]$condition, [string]$message) {
    if (-not $condition) { throw "NX2 verification FAILED: $message" }
}

foreach ($path in @($nro, $elf, $auditFile, $readelf, $readobj)) {
    Assert-True (Test-Path -LiteralPath $path -PathType Leaf) "Missing file $path"
}
$binary = [IO.File]::ReadAllBytes($nro)
Assert-True ($binary.Length -ge 0x20) 'NRO too small'
Assert-True ([Text.Encoding]::ASCII.GetString($binary,0x10,4) -ceq 'NRO0') 'Invalid NRO header'
$elfHeader = & $readelf -h $elf
Assert-True ($LASTEXITCODE -eq 0) 'readelf failed'
Assert-True (($elfHeader -join "`n") -match 'Machine:\s+AArch64') 'Wine ELF is not AArch64'
Assert-True (($elfHeader -join "`n") -match 'Type:\s+DYN') 'Wine ELF is not position-independent'

# A physical NX2 run exposed a mixed-target build: runtime.c had __SWITCH2__,
# but separate ntdll object libraries silently used the Switch 1 VM branch.
# Check the ACTUAL generated compiler flags and the final linked NRO, so that
# future successful builds cannot omit the NX2 memory backend unnoticed.
foreach ($target in @('wine-horizon-real', 'wine-virtual-real', 'wine-ntdll-loader-real')) {
    $flagsPath = Join-Path $buildDir "CMakeFiles\$target.dir\flags.make"
    Assert-True (Test-Path -LiteralPath $flagsPath -PathType Leaf) "Missing compiler flags for $target"
    $flags = Get-Content -LiteralPath $flagsPath -Raw
    Assert-True ($flags -match '(?m)^C_DEFINES\s*=\s*[^\r\n]*-D__SWITCH2__(?:\s|$)') "$target was not built with __SWITCH2__"
}
$nroText = [Text.Encoding]::ASCII.GetString($binary)
foreach ($marker in @('[NX2 VM] virtual_init pthread setup complete',
                     '[NX2 VM] native heap page tables allocating',
                     '[NX2 VM] native heap page tables allocated',
                     '[NX2 SERVER] worker context key initialized',
                     '[FAIL] NX2 KUSER_SHARED_DATA fixed map')) {
    Assert-True ($nroText.Contains($marker)) "Missing linked NX2 ntdll diagnostic marker: $marker"
}
$runtimeSource = Get-Content -LiteralPath (Join-Path $root 'upstream\horizon-wine\source\runtime.c') -Raw
$buildId = [regex]::Match($runtimeSource, '#define WINE_NX_RUNTIME_BUILD "([^"]+)"')
Assert-True ($buildId.Success -and $nroText.Contains($buildId.Groups[1].Value)) 'NX2 NRO does not contain its current source build ID'

$audit = Get-Content -LiteralPath $auditFile -Raw | ConvertFrom-Json
$hash = (Get-FileHash -LiteralPath $nro -Algorithm SHA256).Hash.ToLowerInvariant()
Assert-True ($audit.runtime_nro_sha256 -ceq $hash) 'Runtime NRO differs from the verified offline payload'
Assert-True ($audit.dll_files_verified_and_staged -eq 1611) 'Offline DLL payload count differs from pinned manifest'
Assert-True ($audit.dll_files_with_unmet_runtime_features -eq 0) 'Missing Wine/DLL interface features'
$stagedRuntime = Join-Path $stage 'wine-nx-runtime.nro'
Assert-True (((Get-FileHash $stagedRuntime -Algorithm SHA256).Hash.ToLowerInvariant()) -ceq $hash) 'Staged runtime differs'
foreach ($probe in @(@{name='autorun-nx2-probe.nro';field='platform_probe_nro_sha256'},
                     @{name='autorun-nx2-vulkan-probe.nro';field='ouncevk_probe_nro_sha256'})) {
    $file = Join-Path $stage $probe.name
    Assert-True (Test-Path -LiteralPath $file -PathType Leaf) "Missing native probe $($probe.name)"
    $bytes = [IO.File]::ReadAllBytes($file)
    Assert-True ($bytes.Length -ge 0x20) "Native probe too small: $($probe.name)"
    Assert-True ([Text.Encoding]::ASCII.GetString($bytes,0x10,4) -ceq 'NRO0') "Invalid native probe NRO: $($probe.name)"
    $digest = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant()
    Assert-True ($audit.($probe.field) -ceq $digest) "Probe hash differs from audit: $($probe.name)"
}

foreach ($sample in @(@{name='nx2-pe32-smoke.exe'; machine='IMAGE_FILE_MACHINE_I386'},
                      @{name='nx2-pe64-smoke.exe'; machine='IMAGE_FILE_MACHINE_AMD64'})) {
    $file = Join-Path $stage "drive_c\$($sample.name)"
    Assert-True (Test-Path -LiteralPath $file -PathType Leaf) "Missing $($sample.name)"
    $headers = & $readobj --file-headers --coff-imports $file
    Assert-True ($LASTEXITCODE -eq 0) "Invalid PE header: $($sample.name)"
    $content = $headers -join "`n"
    Assert-True ($content.Contains($sample.machine)) "Wrong PE machine: $($sample.name)"
    Assert-True ($content.Contains('KERNEL32.dll')) "No original kernel32 import: $($sample.name)"
    foreach ($function in @('CreateFileA','WriteFile','CloseHandle','ExitProcess')) {
        Assert-True ($content.Contains($function)) "Missing real $function import: $($sample.name)"
    }
    if ($sample.name -eq 'nx2-pe64-smoke.exe') {
        $relocations = (& $readobj --coff-basereloc $file) -join "`n"
        Assert-True ($LASTEXITCODE -eq 0 -and $relocations.Contains('Type: DIR64')) 'PE64 sample cannot relocate into supported guest range'
    }
    $sampleHash = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant()
    Assert-True ($audit.genuine_pe_smoke_artifact_hashes.($sample.name) -ceq $sampleHash) "PE smoke digest mismatch: $($sample.name)"
}
if ($PeNtdllV2) {
    foreach ($architecture in @('pe32', 'pe64')) {
        foreach ($family in @('thread', 'frame', 'vulkan', 'd3d11')) {
            $name = "nx2-$architecture-$family-smoke.exe"
            $file = Join-Path $stage "drive_c\$name"
            Assert-True (Test-Path -LiteralPath $file -PathType Leaf) "Missing $name"
            $headers = (& $readobj --file-headers --coff-basereloc $file) -join "`n"
            Assert-True ($LASTEXITCODE -eq 0) "Invalid PE image: $name"
            $machine = if ($architecture -eq 'pe32') { 'IMAGE_FILE_MACHINE_I386' } else { 'IMAGE_FILE_MACHINE_AMD64' }
            $reloc = if ($architecture -eq 'pe32') { 'Type: HIGHLOW' } else { 'Type: DIR64' }
            Assert-True ($headers.Contains($machine) -and $headers.Contains($reloc)) "Wrong machine or relocation: $name"
            $sampleHash = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant()
            Assert-True ($audit.genuine_pe_smoke_artifact_hashes.($name) -ceq $sampleHash) "PE smoke digest mismatch: $name"
        }
    }
}

$system32 = Join-Path $stage 'drive_c\windows\system32'
$fexArgs = @((Join-Path $system32 'libarm64ecfex.dll'),
             (Join-Path $system32 'libwow64fex.dll'),
             (Join-Path $system32 'ntdll.dll'),
             (Join-Path $system32 'wow64.dll'))
if ($PeNtdllV2) {
    $peNtdll = Join-Path $system32 'ntdll.dll'
    $expectedV2Ntdll = 'ea2b06b23ed2e0ec567462bb3d8b71db3512a1dd36f0b7f93d8078a390210ca6'
    Assert-True ($audit.pe_ntdll_v2_sha256 -ceq
                 (Get-FileHash -LiteralPath $peNtdll -Algorithm SHA256).Hash.ToLowerInvariant()) `
                 'Source-built v2 ntdll digest differs from audit'
    Assert-True ($audit.pe_ntdll_v2_sha256 -ceq $expectedV2Ntdll) `
                 'ARM64X PE ntdll differs from the source-matched 2685 heap build'
    & py -3 (Join-Path $root 'nx2\check-pe-ntdll-v2.py') $peNtdll
    Assert-True ($LASTEXITCODE -eq 0) 'Staged ARM64X ntdll lacks v2 PE contract'
    & py -3 (Join-Path $root 'nx2\check-pe-ntdll-binder-disasm.py') $peNtdll
    Assert-True ($LASTEXITCODE -eq 0) 'Staged ARM64X ntdll binder differs from native source ABI'
    & py -3 (Join-Path $root 'nx2\check-pe-ntdll-imports.py') $system32 --readobj $readobj
    Assert-True ($LASTEXITCODE -eq 0) 'Packaged ARM64/ARM64EC DLLs import missing ntdll symbols'
    $fexArgs += @('--loader-index-abi', 'v2')
}
& py -3 (Join-Path $root 'upstream\horizon-wine\tests\check_fex_contract.py') @fexArgs
Assert-True ($LASTEXITCODE -eq 0) 'Packaged FEX modules do not match Wine imports, exports or syscall IDs'

$switch1 = Join-Path $root 'switch\wine\wine-nx-runtime.nro'
Assert-True (Test-Path -LiteralPath $switch1) 'Existing Switch 1 package missing'
Assert-True (((Get-FileHash -LiteralPath $switch1 -Algorithm SHA256).Hash) -eq
    'ECFCA4E323D249559299212A1680AFA509EAD5563873E4FE84E777FDB0ECFFB5') 'Switch 1 package was modified'
Write-Host "PASS: AArch64 PIE + valid NRO0 ($($binary.Length) bytes)"
Write-Host 'PASS: both Wine VM object targets compiled with NX2 flags and linked NX2 diagnostics'
Write-Host 'PASS: 1,611 pinned DLL hashes/features and staged runtime digest'
Write-Host 'PASS: native kaiHEN and OunceVK probe NROs with verified hashes'
Write-Host 'PASS: genuine PE32/PE32+ KERNEL32 import tables and smoke hashes'
Write-Host 'PASS: packaged FEX CPU module imports, exports and syscall IDs'
if ($PeNtdllV2) { Write-Host 'PASS: source-built ARM64X PE ntdll v2 ABI and binder match the NX2 NRO' }
if ($PeNtdllV2) { Write-Host 'PASS: ten genuine PE32/PE64 smoke files with matching hashes and relocations' }
Write-Host 'PASS: original Switch 1 runtime unchanged'
Write-Host 'UNVERIFIED: all device execution, Wine startup and GPU presentation'
