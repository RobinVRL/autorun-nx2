# Genuine Windows Vulkan-1 loader + Win32 surface + swapchain + presentation.
# Build test EXEs separately from any NRO-only release payload.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$clang = 'C:\Program Files\LLVM\bin\clang.exe'
$linker = 'C:\Program Files\LLVM\bin\lld-link.exe'
$readobj = 'C:\Program Files\LLVM\bin\llvm-readobj.exe'
$sdk = 'C:\Program Files (x86)\Windows Kits\10\Lib\10.0.26100.0\um'
$source = Join-Path $root 'nx2\pe-vulkan-smoke.c'
$objects = Join-Path $root 'build\pe-vulkan-smoke'
$output = Join-Path $root 'switch\autorun-nx2\drive_c'
New-Item -ItemType Directory -Force $objects,$output | Out-Null

foreach ($arch in @(@{triple='i686-pc-windows-msvc';machine='x86';suffix='pe32'},
                     @{triple='x86_64-pc-windows-msvc';machine='x64';suffix='pe64'})) {
    $obj = Join-Path $objects "nx2-$($arch.suffix)-vulkan.obj"
    $exe = Join-Path $output "nx2-$($arch.suffix)-vulkan-smoke.exe"
    $libs = @('kernel32','user32') | ForEach-Object { Join-Path $sdk "$($arch.machine)\$_.lib" }
    & $clang "--target=$($arch.triple)" -std=gnu11 -c -O2 -Wall -Wextra -Werror -Wno-unused-parameter -ffreestanding -fno-stack-protector -fno-builtin -o $obj $source
    if ($LASTEXITCODE -ne 0) { throw "$($arch.triple) Vulkan smoke compile failed" }
    & $linker /nologo /Brepro "/machine:$($arch.machine)" /subsystem:windows /entry:Nx2Main /nodefaultlib "/out:$exe" $obj $libs
    if ($LASTEXITCODE -ne 0) { throw "$($arch.triple) Vulkan smoke link failed" }

    # Validate the actual linked PE, including imports and base relocations.
    # The Vulkan DLL is intentionally loaded by LoadLibraryA at run time.
    $inspection = (& $readobj --file-headers --coff-imports --coff-basereloc $exe) -join "`n"
    if ($LASTEXITCODE -ne 0) { throw "$($arch.suffix) llvm-readobj inspection failed" }
    $format = if ($arch.suffix -eq 'pe32') { 'COFF-i386' } else { 'COFF-x86-64' }
    $magic = if ($arch.suffix -eq 'pe32') { '0x10B' } else { '0x20B' }
    $relocation = if ($arch.suffix -eq 'pe32') { 'HIGHLOW' } else { 'DIR64' }
    if (!$inspection.Contains("Format: $format") -or !$inspection.Contains("Magic: $magic")) {
        throw "$($arch.suffix) PE machine or optional-header format mismatch"
    }
    if (!$inspection.Contains("Type: $relocation")) {
        throw "$($arch.suffix) linked PE lacks $relocation base relocations"
    }
    $imports = @([regex]::Matches($inspection, '(?m)^\s*Name: ([^\s]+\.dll)\s*$') |
                 ForEach-Object { $_.Groups[1].Value.ToUpperInvariant() })
    if (@($imports | Sort-Object -Unique).Count -ne 2 -or
        $imports -notcontains 'KERNEL32.DLL' -or $imports -notcontains 'USER32.DLL') {
        throw "$($arch.suffix) unexpected PE DLL imports: $($imports -join ', ')"
    }
    foreach ($entry in @('LoadLibraryA','GetProcAddress','WriteFile','CreateWindowExA',
                         'GetClientRect','UpdateWindow','SetWindowPos')) {
        if (!$inspection.Contains("Symbol: $entry ")) {
            throw "$($arch.suffix) missing imported Windows API $entry"
        }
    }
    Write-Host "$($arch.machine) PE Vulkan probe: native imports and $relocation relocations verified: $exe"
    Write-Host "SHA256=$((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash)"
}
