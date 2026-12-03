$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$bash = 'C:\devkitPro\msys2\usr\bin\bash.exe'
if (-not (Test-Path -LiteralPath $bash)) {
    throw "Missing devkitPro MSYS2 shell: $bash"
}
$env:MSYSTEM = 'MSYS'
$env:DEVKITPRO = '/c/devkitPro'
$bashScript = ($root -replace '\\', '/')
$bashScript = $bashScript -replace '^C:', '/c'
& $bash "$bashScript/nx2/build.sh"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$destination = Join-Path $root 'switch\autorun-nx2'
New-Item -ItemType Directory -Force -Path $destination | Out-Null
foreach ($probe in @('autorun-nx2-probe.nro','autorun-nx2-vulkan-probe.nro')) {
    $source = Join-Path $root "build\nx2\$probe"
    if (-not (Test-Path -LiteralPath $source)) { throw "Missing built NX2 probe $source" }
    Copy-Item -LiteralPath $source -Destination (Join-Path $destination $probe) -Force
    Write-Host "Staged: $probe"
}
