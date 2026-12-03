$ErrorActionPreference = 'Stop'
$cache = Join-Path $PSScriptRoot 'component-cache'
New-Item -ItemType Directory -Force -Path $cache | Out-Null
$lockPath = Join-Path $cache 'distribution-lock.json'
if (!(Test-Path -LiteralPath $lockPath)) { Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'locks/distribution-lock.json') -Destination $lockPath }
# Rebuilds use the locked release, including when GitHub is unavailable.
if (Test-Path -LiteralPath $lockPath) {
    $lock = Get-Content -LiteralPath $lockPath -Raw | ConvertFrom-Json
} else {
    $meta = Invoke-RestMethod 'https://api.github.com/repos/autorunhq/autorun-horizon-dlls/releases/latest' -Headers @{'User-Agent'='Autorun-NX2-builder'}
    $assets = @($meta.assets | Where-Object name -EQ 'horizon-dlls.zip')
    if ($assets.Count -ne 1 -or $assets[0].digest -notmatch '^sha256:([a-fA-F0-9]{64})$') { throw 'Missing official DLL ZIP or published SHA256 digest' }
    $lock = [ordered]@{tag=$meta.tag_name; url=$assets[0].browser_download_url; sha256=$Matches[1].ToLowerInvariant()}
    $lock | ConvertTo-Json | Set-Content -LiteralPath $lockPath -Encoding UTF8
}
if ($lock.sha256 -notmatch '^[a-f0-9]{64}$') { throw 'Invalid DLL distribution cache lock' }
$zip = Join-Path $cache "$($lock.sha256).zip"
if (!(Test-Path -LiteralPath $zip) -or (Get-FileHash -LiteralPath $zip).Hash.ToLowerInvariant() -ne $lock.sha256) {
    $part = "$zip.part"
    Write-Host 'Downloading official DLL bundle'
    # Reuse incomplete downloads where the server supports byte ranges.
    & curl.exe --fail --location --retry 3 --continue-at - --output $part $lock.url
    if ($LASTEXITCODE -ne 0) {
        # Some redirected asset servers cannot resume. Retry this one named
        # temporary download from byte zero; verified archives are untouched.
        & curl.exe --fail --location --retry 3 --output $part $lock.url
    }
    if ($LASTEXITCODE -ne 0) { throw 'DLL archive download failed' }
    if ((Get-FileHash -LiteralPath $part).Hash.ToLowerInvariant() -ne $lock.sha256) { throw 'DLL archive SHA256 mismatch' }
    Move-Item -LiteralPath $part -Destination $zip -Force
}
$unpack = Join-Path $cache $lock.sha256
if (!(Test-Path -LiteralPath (Join-Path $unpack '.complete'))) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $safeRoot = [IO.Path]::GetFullPath($unpack).TrimEnd('\') + '\'
    $archive = [IO.Compression.ZipFile]::OpenRead($zip)
    try {
        foreach ($entry in $archive.Entries) {
            $target = [IO.Path]::GetFullPath((Join-Path $unpack $entry.FullName))
            if (!$target.StartsWith($safeRoot,[StringComparison]::OrdinalIgnoreCase)) { throw 'Unsafe archive entry' }
        }
    } finally { $archive.Dispose() }
    # No recursive deletion. An interrupted extraction is safely overwritten
    # inside the hash-named cache directory only.
    Expand-Archive -LiteralPath $zip -DestinationPath $unpack -Force
    $manifest = @(Get-ChildItem -LiteralPath $unpack -Recurse -File -Filter manifest.json | Where-Object { $_.Directory.Name -eq 'horizon-dlls' })
    if ($manifest.Count -ne 1) { throw 'Expected exactly one DLL manifest in bundle' }
    $manifest[0].Directory.Parent.FullName | Set-Content -LiteralPath (Join-Path $unpack '.root') -Encoding UTF8
    New-Item -ItemType File -Path (Join-Path $unpack '.complete') -Force | Out-Null
}
$source = (Get-Content -LiteralPath (Join-Path $unpack '.root') -Raw).Trim()
$safeRoot = [IO.Path]::GetFullPath($cache).TrimEnd('\') + '\'
if (![IO.Path]::GetFullPath($source).StartsWith($safeRoot,[StringComparison]::OrdinalIgnoreCase)) { throw 'Unsafe DLL cache root' }
$source | Set-Content -LiteralPath (Join-Path $cache 'stage-source.txt') -Encoding UTF8
Write-Host 'Verified archive ready; per-file verification and ABI checks follow before Release is updated.'
