# Run authentic PE32 and PE32+ kernel32 imports on native Windows as a
# preflight for the smoke binaries, NOT as evidence of NX2/Wine execution.
# All output stays under build/host-pe-smoke. The Switch's C:\\ test paths and
# already-versioned NRO/ZIP releases remain untouched.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$clang = 'C:\Program Files\LLVM\bin\clang.exe'
$linker = 'C:\Program Files\LLVM\bin\lld-link.exe'
$sdk = 'C:\Program Files (x86)\Windows Kits\10\Lib\10.0.26100.0\um'
$source = Join-Path $root 'nx2\pe-smoke.c'
$out = Join-Path $root 'build\host-pe-smoke'
if (!(Test-Path -LiteralPath $clang) -or !(Test-Path -LiteralPath $linker)) {
    throw 'Windows LLVM toolchain is unavailable'
}

foreach ($arch in @(@{triple='i686-pc-windows-msvc';machine='x86';suffix='pe32';needle='PE32 x86'},
                  @{triple='x86_64-pc-windows-msvc';machine='x64';suffix='pe64';needle='PE32+ x64'})) {
    $dir = Join-Path $out $arch.suffix
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $obj = Join-Path $dir 'smoke.obj'
    $exe = Join-Path $dir 'smoke.exe'
    $expected = Join-Path $dir "autorun-nx2-$($arch.suffix)-host.log"
    $importlib = Join-Path $sdk "$($arch.machine)\kernel32.lib"
    if (!(Test-Path -LiteralPath $importlib)) { throw "Missing SDK import library: $importlib" }
    & $clang "--target=$($arch.triple)" -DNX2_SMOKE_HOST_TEST -c -O2 -ffreestanding -fno-stack-protector -fno-builtin -o $obj $source
    if ($LASTEXITCODE -ne 0) { throw "$($arch.suffix) host smoke compiler exit $LASTEXITCODE" }
    & $linker /nologo /Brepro "/machine:$($arch.machine)" /subsystem:console /entry:Nx2Main /nodefaultlib "/out:$exe" $obj $importlib
    if ($LASTEXITCODE -ne 0) { throw "$($arch.suffix) host smoke linker exit $LASTEXITCODE" }
    $started = Get-Date
    Push-Location $dir
    try {
        & $exe
        $status = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    if ($status -ne 0) { throw "$($arch.suffix) actual Windows CreateFile/WriteFile/CloseHandle/ExitProcess exit=$status" }
    if (!(Test-Path -LiteralPath $expected)) { throw "Missing actual Windows API output: $expected" }
    $file = Get-Item -LiteralPath $expected
    if ($file.LastWriteTime -lt $started.AddSeconds(-2)) { throw "Stale Windows API output: $expected" }
    $text = [IO.File]::ReadAllText($expected)
    if (!$text.Contains($arch.needle) -or !$text.Contains('executed kernel32 CreateFile/WriteFile/CloseHandle')) {
        throw "Unexpected Windows API file output: $expected"
    }
    Write-Host "HOST WINDOWS $($arch.suffix): native kernel32 API calls, expected file, and ExitProcess(0) PASS"
}
Write-Host 'Native Windows host preflight only. No evidence of Wine NX2 guest execution is asserted.'
