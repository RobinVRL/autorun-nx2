# Builds the original Wine source for the separate NX2 deployment directory.
# Requires the signed ounce-devkit, MSYS2, and the two pinned vendor checkouts.
param([switch]$SkipWidl)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$bash = 'C:\devkitPro\msys2\usr\bin\bash.exe'
if (-not (Test-Path -LiteralPath $bash)) { throw "Missing MSYS2 bash: $bash" }
$msysRoot = ($root -replace '\\', '/') -replace '^C:', '/c'
$env:MSYSTEM = 'MSYS'
$env:DEVKITPRO = '/c/devkitPro'

if (-not $SkipWidl) {
    & $bash "$msysRoot/nx2/build-widl.sh"
    if ($LASTEXITCODE -ne 0) { throw "Wine IDL header build failed: $LASTEXITCODE" }
}

$env:NX2_BUILD_TARGET = 'wine-nx-runtime-nro'
& $bash "$msysRoot/nx2/configure-upstream-audit.sh"
if ($LASTEXITCODE -ne 0) { throw "NX2 Wine build failed: $LASTEXITCODE" }

$artifact = Join-Path $root 'build\upstream-nx2-audit\wine-nx-runtime.nro'
if (-not (Test-Path -LiteralPath $artifact)) { throw "Build produced no Wine NRO" }
$destination = Join-Path $root 'switch\autorun-nx2'
New-Item -ItemType Directory -Force -Path $destination | Out-Null
Copy-Item -LiteralPath $artifact -Destination (Join-Path $destination 'wine-nx-runtime.nro') -Force
$hash = Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $destination 'wine-nx-runtime.nro')
Write-Host "Staged NX2 Wine NRO: $($hash.Path)"
Write-Host "SHA256: $($hash.Hash)"
