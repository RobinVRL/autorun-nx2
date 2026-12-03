# Build genuine Win32 and Win64 CreateThread/TLS/heap/synchronization probes.
# Separate PE test artifacts; never modify Wine-only NRO release ZIPs.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$clang = 'C:\Program Files\LLVM\bin\clang.exe'
$linker = 'C:\Program Files\LLVM\bin\lld-link.exe'
$readobj = 'C:\Program Files\LLVM\bin\llvm-readobj.exe'
$sdk = 'C:\Program Files (x86)\Windows Kits\10\Lib\10.0.26100.0\um'
$source = Join-Path $root 'nx2\pe-thread-smoke.c'
$objects = Join-Path $root 'build\pe-thread-smoke'
$output = Join-Path $root 'switch\autorun-nx2\drive_c'
New-Item -ItemType Directory -Force $objects,$output | Out-Null

foreach ($arch in @(@{triple='i686-pc-windows-msvc';machine='x86';suffix='pe32'},
                     @{triple='x86_64-pc-windows-msvc';machine='x64';suffix='pe64'})) {
    $obj = Join-Path $objects "nx2-$($arch.suffix)-thread.obj"
    $exe = Join-Path $output "nx2-$($arch.suffix)-thread-smoke.exe"
    $kernel32 = Join-Path $sdk "$($arch.machine)\kernel32.lib"
    & $clang "--target=$($arch.triple)" -std=gnu11 -c -O2 -ffreestanding -fno-stack-protector -fno-builtin -o $obj $source
    if ($LASTEXITCODE -ne 0) { throw "$($arch.triple) thread probe compiler failed" }
    & $linker /nologo /Brepro "/machine:$($arch.machine)" /subsystem:console /entry:Nx2Main /nodefaultlib "/out:$exe" $obj $kernel32
    if ($LASTEXITCODE -ne 0) { throw "$($arch.triple) thread probe linker failed" }
    if ($arch.suffix -eq 'pe64') {
        $relocations = (& $readobj --coff-basereloc $exe) -join "`n"
        if ($LASTEXITCODE -ne 0 -or !$relocations.Contains('Type: DIR64')) { throw 'PE64 thread probe lacks DIR64 relocation' }
    }
    Write-Host "$($arch.machine) genuine Windows thread/TLS/heap test: $exe"
    Write-Host "SHA256=$((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash)"
}
