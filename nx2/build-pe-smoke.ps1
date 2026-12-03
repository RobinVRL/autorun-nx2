# Compile genuine Windows PE32 and PE32+ loader tests with LLVM and Windows SDK.
# The test programs import kernel32.dll and use no C runtime or game assets.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$clang = 'C:\Program Files\LLVM\bin\clang.exe'
$linker = 'C:\Program Files\LLVM\bin\lld-link.exe'
$readobj = 'C:\Program Files\LLVM\bin\llvm-readobj.exe'
$sdk = 'C:\Program Files (x86)\Windows Kits\10\Lib\10.0.26100.0\um'
$source = Join-Path $root 'nx2\pe-smoke.c'
$output = Join-Path $root 'switch\autorun-nx2\drive_c'
$objects = Join-Path $root 'build\pe-smoke'
New-Item -ItemType Directory -Force $output,$objects | Out-Null

foreach ($arch in @(@{triple='i686-pc-windows-msvc';machine='x86';suffix='pe32'},
                     @{triple='x86_64-pc-windows-msvc';machine='x64';suffix='pe64'})) {
    $obj = Join-Path $objects "nx2-$($arch.suffix).obj"
    $exe = Join-Path $output "nx2-$($arch.suffix)-smoke.exe"
    $kernel32 = Join-Path $sdk "$($arch.machine)\kernel32.lib"
    if (-not (Test-Path -LiteralPath $kernel32)) { throw "Missing Windows SDK import lib: $kernel32" }
    & $clang "--target=$($arch.triple)" -c -O2 -ffreestanding -fno-stack-protector -fno-builtin -o $obj $source
    if ($LASTEXITCODE -ne 0) { throw "$($arch.triple) PE compiler failed" }
    & $linker /nologo /Brepro "/machine:$($arch.machine)" /subsystem:console /entry:Nx2Main /nodefaultlib "/out:$exe" $obj $kernel32
    if ($LASTEXITCODE -ne 0) { throw "$($arch.triple) PE linker failed" }
    if ($arch.suffix -eq 'pe64') {
        $relocations = (& $readobj --coff-basereloc $exe) -join "`n"
        if ($LASTEXITCODE -ne 0 -or -not $relocations.Contains('Type: DIR64')) {
            throw 'PE64 smoke must contain a real DIR64 base relocation for low-map loading'
        }
    }
    $hash = Get-FileHash -LiteralPath $exe -Algorithm SHA256
    Write-Host "PE smoke $($arch.machine): $exe SHA256=$($hash.Hash)"
}
