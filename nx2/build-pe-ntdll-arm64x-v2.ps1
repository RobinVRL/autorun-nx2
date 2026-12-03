# Build an authentic ARM64X Wine ntdll PE with the v2 loader-index binder.
# Everything the script creates is isolated to build/ and an independent WSL
# filesystem workspace. It does not install DLLs or modify Wine source files.
param(
    [int]$Jobs = 6,
    [string]$Distribution = 'Ubuntu',
    [switch]$SkipSourceSync,
    [string]$OutputSubdir = 'worker2-ntdll-arm64x-pe-v2'
)

$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$source = Join-Path $project 'upstream'
$build = Join-Path $project 'build'
$archive = Join-Path $build 'llvm-mingw-20261117-ucrt-ubuntu-22.04-x86_64.tar.xz'
if ($OutputSubdir -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]*$' -or
    $OutputSubdir -eq '.' -or $OutputSubdir -eq '..') {
    throw 'OutputSubdir must be one safe directory name beneath build/'
}
$output = Join-Path $build $OutputSubdir
$wslRoot = '/home/phoebe/autorun-worker2'
$toolBin = "$wslRoot/toolchain/llvm-mingw-20261117-ucrt-ubuntu-22.04-x86_64/bin"
$nativePath = "${wslRoot}/packages/extracted/usr/bin:${toolBin}:/usr/bin:/bin"
$wslSource = '/mnt/c/' + ($source.Substring(3) -replace '\\','/')
$wslArchive = '/mnt/c/' + ($archive.Substring(3) -replace '\\','/')
$wslOutput = '/mnt/c/' + ($output.Substring(3) -replace '\\','/')

function Invoke-WslSh([string]$script) {
    & wsl.exe -d $Distribution -- bash -c $script
    if ($LASTEXITCODE -ne 0) { throw "WSL command failed, exit code $LASTEXITCODE" }
}

if ($Jobs -lt 1) { throw 'Jobs must be positive.' }
New-Item -ItemType Directory -Force $output | Out-Null
# A prior, source-pinned WSL toolchain is sufficient for a reproducible
# incremental rebuild; require the archive only when extraction is needed.
if (!(Test-Path $archive)) {
    Invoke-WslSh "test -x '$toolBin/aarch64-w64-mingw32-clang'"
}

Invoke-WslSh "mkdir -p '$wslRoot/source' '$wslRoot/build-pe-arm64x' '$wslRoot/toolchain'"
if (!$SkipSourceSync) {
    Invoke-WslSh "rsync -a --exclude .git --exclude horizon-dlls --exclude game-fixes --exclude vendor --exclude toolchains '$wslSource/' '$wslRoot/source/'"
}
Invoke-WslSh "if [ ! -x '$toolBin/aarch64-w64-mingw32-clang' ]; then tar -xJf '$wslArchive' -C '$wslRoot/toolchain'; fi"

$tools = "$wslRoot/packages/extracted/usr/bin"
Invoke-WslSh "test -x '$tools/flex' && test -x '$tools/bison' && test -x '$tools/m4'"
$environment = "PATH='$nativePath' M4='$tools/m4' BISON_PKGDATADIR='$wslRoot/packages/extracted/usr/share/bison'"
$configure = "--enable-archs=aarch64,arm64ec --disable-tests --without-x --without-freetype --without-alsa --without-pulse --without-dbus --without-fontconfig --without-udev --without-usb --without-gstreamer --without-vulkan"
Invoke-WslSh "cd '$wslRoot/build-pe-arm64x' && $environment ../source/configure $configure > configure.stdout.log 2>&1 || { tail -80 configure.stdout.log; exit 1; }"
Invoke-WslSh "cd '$wslRoot/build-pe-arm64x' && $environment make -j $Jobs dlls/ntdll/aarch64-windows/ntdll.dll > build-ntdll.stdout.log 2>&1 || { tail -90 build-ntdll.stdout.log; exit 1; }"
Invoke-WslSh "mkdir -p '$wslOutput' && cp '$wslRoot/build-pe-arm64x/dlls/ntdll/aarch64-windows/ntdll.dll' '$wslOutput/ntdll.dll'"

# Keep the full Wine build artifact for symbols/debugging and produce a second,
# deployable-size PE by removing only non-runtime debug sections. llvm-objcopy
# does not synthesize exports or alter the native/ARM64EC loader contract.
$windowsToolBin = Join-Path $build 'llvm-mingw-20261117-ucrt\llvm-mingw-20261117-ucrt-x86_64\bin'
$objcopy = Join-Path $windowsToolBin 'llvm-objcopy.exe'
$unstripped = Join-Path $output 'ntdll.dll'
$stripped = Join-Path $output 'ntdll-stripped.dll'
if (Test-Path $objcopy) {
    & $objcopy --strip-debug $unstripped $stripped
    if ($LASTEXITCODE -ne 0) { throw "LLVM objcopy --strip-debug failed, exit code $LASTEXITCODE" }
}
else {
    # The same pinned llvm-mingw build already installed in WSL supplies
    # objcopy even when the Windows-host archive has not been retained.
    Invoke-WslSh "'$toolBin/llvm-objcopy' --strip-debug '$wslOutput/ntdll.dll' '$wslOutput/ntdll-stripped.dll'"
}

$python = 'python'
$pinnedPeDeps = Join-Path $build 'pe-validation-pydeps'
$legacyPeDeps = Join-Path $build 'worker2-ntdll-arm64-pe-v2\pydeps'
if (Test-Path $pinnedPeDeps) { $env:PYTHONPATH = $pinnedPeDeps }
elseif (Test-Path $legacyPeDeps) { $env:PYTHONPATH = $legacyPeDeps }
# Otherwise a globally installed pefile is still supported by the validator.
foreach ($candidate in @($unstripped, $stripped)) {
    & $python (Join-Path $PSScriptRoot 'check-pe-ntdll-v2.py') $candidate
    if ($LASTEXITCODE -ne 0) { throw "ARM64X v2 PE validator failed for $candidate" }
}
