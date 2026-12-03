param(
    [string]$Endpoint=$env:AUTORUNNX2_FTP,
    [string]$Root=(Join-Path $PSScriptRoot '../switch/autorun-nx2'),
    [switch]$Preview,
    [switch]$Full,
    [switch]$IncludeDlls
)
$ErrorActionPreference='Stop'
if (!$Endpoint) { $Endpoint=Read-Host 'FTP endpoint (ftp://host:port)' }
$uri=[Uri]$Endpoint
if (!$uri.IsAbsoluteUri -or $uri.Scheme -ne 'ftp' -or $uri.AbsolutePath -ne '/' -or $uri.UserInfo -or $uri.Query -or $uri.Fragment) { throw 'Use ftp://host:port without credentials or a path' }
$Endpoint=$uri.GetLeftPart([UriPartial]::Authority)
$Root=(Resolve-Path -LiteralPath $Root).Path
$state=Join-Path $PSScriptRoot '.transfer-nx2-state.json'
$done=@{}
if (Test-Path -LiteralPath $state) {
    $old=Get-Content -LiteralPath $state -Raw | ConvertFrom-Json
    if ($old.endpoint -eq $Endpoint) { foreach ($p in $old.files.PSObject.Properties) { $done[$p.Name]=$p.Value } }
}
$paths=@()
if ($IncludeDlls) {
    foreach ($dir in @('drive_c/windows/system32','drive_c/windows/syswow64')) {
        $folder=Join-Path $Root $dir
        if (Test-Path -LiteralPath $folder) {
            $paths+=@(Get-ChildItem -LiteralPath $folder -File -Filter '*.dll' | Sort-Object Name | ForEach-Object { "$dir/$($_.Name)" })
        }
    }
    if (!$paths.Count) { throw 'No DLLs in selected release root; select an extracted paired release' }
}
$paths+= 'wine-nx-runtime.nro'
$items=@(foreach ($path in $paths) {
    $file=Join-Path $Root $path
    $hash=(Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash
    if ($Full -or $done[$path] -ne $hash) { [pscustomobject]@{Path=$path;File=$file;Hash=$hash} }
})
if (!$Preview -and $items.Count) {
    Write-Host 'Close Autorun and back up installed runtime files before deploying.'
    if ((Read-Host 'Type DEPLOY to continue') -cne 'DEPLOY') { throw 'Deployment cancelled' }
}
foreach ($item in $items) {
    Write-Host "$($item.Hash)  $($item.Path)"
    if ($Preview) { continue }
    if ((Get-FileHash -LiteralPath $item.File -Algorithm SHA256).Hash -ne $item.Hash) { throw 'Local file changed during deployment' }
    $encoded=($item.Path.Split('/') | ForEach-Object {[Uri]::EscapeDataString($_)}) -join '/'
    & curl.exe --fail --show-error --ftp-create-dirs --connect-timeout 10 -T $item.File "$Endpoint/switch/autorun-nx2/$encoded"
    if ($LASTEXITCODE) { throw 'Transfer failed; rerun to retry incomplete files' }
    $done[$item.Path]=$item.Hash
    @{endpoint=$Endpoint;files=$done} | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath "$state.tmp"
    Move-Item -LiteralPath "$state.tmp" -Destination $state -Force
}
Write-Host "$($items.Count) file(s) selected. Local transfer history is not remote verification; use -Full after manual SD changes."
