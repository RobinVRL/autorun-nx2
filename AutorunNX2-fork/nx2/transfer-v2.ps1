param([switch]$Preview,[switch]$Full,[string]$Endpoint=$env:AUTORUNNX2_FTP)
$ErrorActionPreference='Stop'
if (!$Endpoint) { $Endpoint = Read-Host "FTP endpoint (ftp://host:port)" }; if ($Endpoint -notmatch "^ftp://") { throw "An FTP endpoint is required" }
$root=Join-Path $PSScriptRoot '..\ReleaseV2\switch\AutorunV2'
$m=Get-Content (Join-Path $root 'build-manifest.json') -Raw | ConvertFrom-Json
$state=Join-Path $PSScriptRoot '.transfer-v2-state.json'
$done=@{}
if(Test-Path $state){$old=Get-Content $state -Raw|ConvertFrom-Json;if($old.endpoint -eq $Endpoint){foreach($p in $old.files.PSObject.Properties){$done[$p.Name]=$p.Value}}}
$pending=@($m.files.PSObject.Properties|Where-Object {$Full -or $done[$_.Name] -ne $_.Value}|Sort-Object @{Expression={if($_.Name -eq 'AutorunV2.nro'){2}elseif($_.Name -eq 'horizon-dlls/manifest.json'){1}else{0}}},Name)
foreach($p in $pending){if($p.Name -match '(^/|\\|:|(^|/)\.\.?(/|$))'){throw 'Unsafe path'};$f=Join-Path $root $p.Name;if((Get-FileHash $f -Algorithm SHA256).Hash -ne $p.Value){throw "Hash mismatch: $f"}}
foreach($p in $pending){Write-Host $p.Name;if($Preview){continue};$encoded=($p.Name.Split('/')|ForEach-Object {[Uri]::EscapeDataString($_)}) -join '/'; & curl.exe --fail --show-error --ftp-create-dirs --connect-timeout 10 -T (Join-Path $root $p.Name) "$Endpoint/switch/AutorunV2/$encoded";if($LASTEXITCODE){throw 'Transfer failed; rerun to resume'};$done[$p.Name]=$p.Value;@{endpoint=$Endpoint;files=$done}|ConvertTo-Json -Depth 4|Set-Content "$state.tmp";Move-Item "$state.tmp" $state -Force}