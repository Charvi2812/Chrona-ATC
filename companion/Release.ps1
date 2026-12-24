param(
    [Parameter(Mandatory)][ValidatePattern('^\d{1,4}\.\d{1,4}\.\d{1,4}$')][string]$Version,
    [string]$WebOrigin=$env:CHRONA_WEB_ORIGIN,
    [string]$ApiOrigin=$env:CHRONA_ASSISTANT_API,
    [string]$Repository=$env:CHRONA_RELEASE_REPOSITORY,
    [switch]$TestBuild
)
$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
$mode='production'
$suffix=''
if ($TestBuild) {
    $mode='test'
    $suffix=' Test'
    $WebOrigin=$ApiOrigin=$Repository=''
} else {
    foreach ($site in @($WebOrigin,$ApiOrigin)) {
        if ($site -cnotmatch '^https://(?:[a-z0-9-]+\.)+[a-z]{2,24}$' -or $site -match '\.(test|invalid|local|example)$') { throw 'Set public HTTPS origins, without paths or trailing slashes.' }
    }
    if ($Repository -notmatch '^[\w-]+/[\w.-]+$') { throw 'Set public release repository (owner/name)' }
}
$compiler=@("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe","${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") | Where-Object {Test-Path -LiteralPath $_} | Select-Object -First 1
if (!$compiler) { throw 'Install Inno Setup 6 first.' }
function Protect-ChronaBinary([string]$Path) {
    if (!$env:CHRONA_SIGN_THUMBPRINT) { return }
    $cert=Get-Item -LiteralPath "Cert:\CurrentUser\My\$env:CHRONA_SIGN_THUMBPRINT"
    $result=Set-AuthenticodeSignature -FilePath $Path -Certificate $cert -HashAlgorithm SHA256 -TimestampServer 'http://timestamp.digicert.com'
    if ($result.Status -ne 'Valid') { throw 'Authenticode signing failed' }
}
& .\Build.ps1 -Mode $mode -Version $Version -WebOrigin $WebOrigin -ApiOrigin $ApiOrigin -Repository $Repository
Protect-ChronaBinary '.\dist\ChronaAssistant\ChronaAssistant.exe'
& $compiler /Qp "/DMode=$mode" "/DSuffix=$suffix" "/DVersion=$Version" Installer.iss
if ($LASTEXITCODE) { throw 'Installer generation failed' }
$asset="dist\$mode\Chrona-ATC-Setup.exe"
Protect-ChronaBinary $asset
$hash=(Get-FileHash -Algorithm SHA256 -LiteralPath $asset).Hash.ToLowerInvariant()
"$hash  Chrona-ATC-Setup.exe" | Set-Content -Encoding ascii "$asset.sha256"
Write-Output "$asset $hash"
