$ErrorActionPreference = 'Stop'
# LLVM-MinGW supplies a native Windows WIDL. Cache the exact first selected
# archive, with GitHub's published digest, for repeatable/offline rebuilds.
$cache = Join-Path $PSScriptRoot 'host-tools'
New-Item -ItemType Directory -Force -Path $cache | Out-Null
$lockPath = Join-Path $cache 'llvm-mingw-lock.json'
if (!(Test-Path -LiteralPath $lockPath)) { Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'locks/llvm-mingw-lock.json') -Destination $lockPath }
if (Test-Path -LiteralPath $lockPath) {
    $lock = Get-Content -LiteralPath $lockPath -Raw | ConvertFrom-Json
} else {
    $release = Invoke-RestMethod 'https://api.github.com/repos/mstorsjo/llvm-mingw/releases/latest' -Headers @{'User-Agent'='Autorun-NX2-builder'}
    $assets = @($release.assets | Where-Object name -Match '^llvm-mingw-.*-ucrt-x86_64.zip$')
    if ($assets.Count -ne 1 -or $assets[0].digest -notmatch '^sha256:([a-fA-F0-9]{64})$') {
        throw 'Expected one official LLVM-MinGW Windows archive with a published SHA256 digest'
    }
    $lock = [ordered]@{ tag=$release.tag_name; url=$assets[0].browser_download_url; sha256=$Matches[1].ToLowerInvariant() }
    $lock | ConvertTo-Json | Set-Content -LiteralPath $lockPath -Encoding UTF8
}
if ($lock.sha256 -notmatch '^[a-f0-9]{64}$') { throw 'Invalid LLVM-MinGW cache lock' }
$zip = Join-Path $cache "$($lock.sha256).zip"
if (!(Test-Path -LiteralPath $zip) -or (Get-FileHash -LiteralPath $zip).Hash.ToLowerInvariant() -ne $lock.sha256) {
    & curl.exe --fail --location --retry 3 --output "$zip.part" $lock.url
    if ($LASTEXITCODE -ne 0) { throw 'LLVM-MinGW download failed' }
    if ((Get-FileHash -LiteralPath "$zip.part").Hash.ToLowerInvariant() -ne $lock.sha256) { throw 'LLVM-MinGW digest mismatch' }
    Move-Item -LiteralPath "$zip.part" -Destination $zip -Force
}
$destination = Join-Path $cache $lock.sha256
if (!(Test-Path -LiteralPath (Join-Path $destination '.complete'))) {
    # Only this named cache directory is replaced. Resolve and check before
    # recursive deletion; never operate on a path taken directly from metadata.
    $safeRoot = [IO.Path]::GetFullPath($cache).TrimEnd('\') + '\'
    $resolved = [IO.Path]::GetFullPath($destination)
    if (!$resolved.StartsWith($safeRoot,[StringComparison]::OrdinalIgnoreCase)) { throw 'Unsafe host cache path' }
    if (Test-Path -LiteralPath $destination) { Remove-Item -LiteralPath $destination -Recurse -Force }
    Expand-Archive -LiteralPath $zip -DestinationPath $destination
    New-Item -ItemType File -Path (Join-Path $destination '.complete') | Out-Null
}
$widl = @(Get-ChildItem -LiteralPath $destination -Recurse -File -Filter 'x86_64-w64-mingw32-widl.exe')
if ($widl.Count -ne 1) { throw 'Official LLVM-MinGW archive did not contain one x86_64 WIDL' }
$widl[0].FullName | Set-Content -LiteralPath (Join-Path $cache 'widl-path.txt') -Encoding ASCII
Write-Host "Host WIDL cached: $($lock.tag)"
