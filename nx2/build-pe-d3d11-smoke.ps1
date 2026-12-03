# Compile Windows D3D11/DXGI guest probes for both Wine translator paths.
# These real PE binaries remain separate from Wine-only NRO ZIP artifacts.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$clang = 'C:\Program Files\LLVM\bin\clang.exe'
$linker = 'C:\Program Files\LLVM\bin\lld-link.exe'
$readobj = 'C:\Program Files\LLVM\bin\llvm-readobj.exe'
$sdk = 'C:\Program Files (x86)\Windows Kits\10\Lib\10.0.26100.0\um'
$source = Join-Path $root 'nx2\pe-d3d11-smoke.c'
$objects = Join-Path $root 'build\pe-d3d11-smoke'
$output = Join-Path $root 'switch\autorun-nx2\drive_c'
New-Item -ItemType Directory -Force $objects,$output | Out-Null

foreach ($arch in @(@{triple='i686-pc-windows-msvc';machine='x86';suffix='pe32'},
                     @{triple='x86_64-pc-windows-msvc';machine='x64';suffix='pe64'})) {
    $obj = Join-Path $objects "nx2-$($arch.suffix)-d3d11.obj"
    $exe = Join-Path $output "nx2-$($arch.suffix)-d3d11-smoke.exe"
    $libs = @('kernel32','user32','d3d11') | ForEach-Object { Join-Path $sdk "$($arch.machine)\$_.lib" }
    & $clang "--target=$($arch.triple)" -std=gnu11 -c -O2 -Wall -Wextra -Werror -Wno-unused-parameter -ffreestanding -fno-stack-protector -fno-builtin -o $obj $source
    if ($LASTEXITCODE -ne 0) { throw "$($arch.triple) D3D11 smoke compile failed" }
    & $linker /nologo /Brepro "/machine:$($arch.machine)" /subsystem:windows /entry:Nx2Main /nodefaultlib "/out:$exe" $obj $libs
    if ($LASTEXITCODE -ne 0) { throw "$($arch.triple) D3D11 smoke link failed" }

    # Validate the actual linked guest machine, loader imports and relocations;
    # these are PE files, not host-only static test objects or NRO payloads.
    $inspection = (& $readobj --file-headers --coff-imports --coff-basereloc $exe) -join "`n"
    if ($LASTEXITCODE -ne 0) { throw "$($arch.suffix) llvm-readobj inspection failed" }
    $format = if ($arch.suffix -eq 'pe32') { 'COFF-i386' } else { 'COFF-x86-64' }
    $machine = if ($arch.suffix -eq 'pe32') { 'IMAGE_FILE_MACHINE_I386' } else { 'IMAGE_FILE_MACHINE_AMD64' }
    $magic = if ($arch.suffix -eq 'pe32') { '0x10B' } else { '0x20B' }
    $relocation = if ($arch.suffix -eq 'pe32') { 'HIGHLOW' } else { 'DIR64' }
    if (!$inspection.Contains("Format: $format") -or !$inspection.Contains("Machine: $machine") -or
        !$inspection.Contains("Magic: $magic")) {
        throw "$($arch.suffix) invalid PE machine or optional-header format"
    }
    if (!$inspection.Contains("Type: $relocation")) {
        throw "$($arch.suffix) missing $relocation base relocations"
    }
    $imports = @([regex]::Matches($inspection, '(?m)^\s*Name: ([^\s]+\.dll)\s*$') |
                 ForEach-Object { $_.Groups[1].Value.ToUpperInvariant() })
    if (@($imports | Sort-Object -Unique).Count -ne 3 -or
        $imports -notcontains 'KERNEL32.DLL' -or $imports -notcontains 'USER32.DLL' -or
        $imports -notcontains 'D3D11.DLL') {
        throw "$($arch.suffix) unexpected DLL imports: $($imports -join ', ')"
    }
    foreach ($symbol in @('D3D11CreateDeviceAndSwapChain','CreateWindowExA','GetClientRect',
                          'SetWindowPos','GetLastError','WriteFile','ExitProcess')) {
        if (!$inspection.Contains("Symbol: $symbol ")) {
            throw "$($arch.suffix) expected imported API $symbol is missing"
        }
    }
    Write-Host "$($arch.machine) D3D11/DXGI PE: correct machine, imports, $relocation relocations: $exe"
    Write-Host "SHA256=$((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash)"
}
