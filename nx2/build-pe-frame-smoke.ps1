# Build real Windows GDI and XInput integration probes for both Wine guests.
# Separate test payloads, never inserted into the NRO-only release ZIP.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$clang = 'C:\Program Files\LLVM\bin\clang.exe'
$linker = 'C:\Program Files\LLVM\bin\lld-link.exe'
$readobj = 'C:\Program Files\LLVM\bin\llvm-readobj.exe'
$sdk = 'C:\Program Files (x86)\Windows Kits\10\Lib\10.0.26100.0\um'
$source = Join-Path $root 'nx2\pe-frame-smoke.c'
$objects = Join-Path $root 'build\pe-frame-smoke'
$output = Join-Path $root 'switch\autorun-nx2\drive_c'
New-Item -ItemType Directory -Force $objects,$output | Out-Null

foreach ($arch in @(@{triple='i686-pc-windows-msvc';machine='x86';suffix='pe32'},
                     @{triple='x86_64-pc-windows-msvc';machine='x64';suffix='pe64'})) {
    $obj = Join-Path $objects "nx2-$($arch.suffix)-frame.obj"
    $exe = Join-Path $output "nx2-$($arch.suffix)-frame-smoke.exe"
    $libs = @('kernel32','user32','gdi32') | ForEach-Object { Join-Path $sdk "$($arch.machine)\$_.lib" }
    foreach ($lib in $libs) { if (!(Test-Path -LiteralPath $lib)) { throw "Missing Windows import lib $lib" } }
    & $clang "--target=$($arch.triple)" -std=gnu11 -c -O2 -ffreestanding -fno-stack-protector -fno-builtin -o $obj $source
    if ($LASTEXITCODE -ne 0) { throw "$($arch.triple) frame probe compile failed" }
    & $linker /nologo /Brepro "/machine:$($arch.machine)" /subsystem:windows /entry:Nx2Main /nodefaultlib "/out:$exe" $obj $libs
    if ($LASTEXITCODE -ne 0) { throw "$($arch.triple) frame probe link failed" }
    if ($arch.suffix -eq 'pe64') {
        $relocations = (& $readobj --coff-basereloc $exe) -join "`n"
        if ($LASTEXITCODE -ne 0 -or !$relocations.Contains('Type: DIR64')) { throw 'PE64 frame probe lacks DIR64 relocation' }
    }
    Write-Host "$($arch.machine) real Windows GDI/XInput probe: $exe"
    Write-Host "SHA256=$((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash)"
}
