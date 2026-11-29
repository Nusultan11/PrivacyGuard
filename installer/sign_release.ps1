#Requires -Version 5.1
<#
.SYNOPSIS
  Authenticode signing and independent signature verification for PrivacyGuard PowerShell scripts.

.DESCRIPTION
  Signs PowerShell scripts with a code-signing certificate in the Windows certificate store.
  Optionally signs or verifies the downloadable Setup executable using Windows SDK SignTool.

  With -VerifyOnly, independently verifies Authenticode signatures and rejects NotSigned, HashMismatch,
  or untrusted signers. Production requires the authorized certificate and a trusted timestamp.
#>
param(
    [string]$TargetDir = (Split-Path -Parent $PSScriptRoot),
    [string]$Thumbprint = '',
    [string]$TimestampServer = '',
    [string]$SetupPath = '',
    [string]$SignTool = '',
    [switch]$DevSelfSigned,
    [switch]$VerifyOnly,
    [switch]$AllowDevCertificate,
    [switch]$RequireTimestamp,
    [string]$ExpectedThumbprint = ''
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
[Console]::OutputEncoding = [Text.Encoding]::UTF8

$Scripts = @(
    'installer\install.ps1',
    'installer\lifecycle.ps1',
    'installer\update.ps1',
    'installer\uninstall.ps1',
    'installer\sign_release.ps1'
) | ForEach-Object { Join-Path $TargetDir $_ }
if ($SetupPath) {
    if (-not $SignTool -or $DevSelfSigned -or $AllowDevCertificate) { throw 'Setup requires production SignTool verification.' }
    $Scripts = @($SetupPath)
}
if ($VerifyOnly -and -not $AllowDevCertificate) {
    if ($ExpectedThumbprint -notmatch '^[0-9a-fA-F]{40}$') { throw 'Provide the independently authorized signer thumbprint.' }
    $RequireTimestamp = $true
}

foreach ($file in $Scripts) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
        Write-Error "Required PowerShell installer script is missing: $(Split-Path -Leaf $file)"
        exit 1
    }
}

if ($VerifyOnly) {
    $results = @()
    $allOk = $true
    foreach ($file in $Scripts) {
        $sig = Get-AuthenticodeSignature -LiteralPath $file
        $status = $sig.Status.ToString()
        $subject = if ($sig.SignerCertificate) { $sig.SignerCertificate.Subject } else { '' }
        $thumb = if ($sig.SignerCertificate) { $sig.SignerCertificate.Thumbprint } else { '' }
        $isDev = $subject -like '*Development Test (NOT FOR PRODUCTION)*'
        $ok = ($status -eq 'Valid') -and (-not $isDev -or $AllowDevCertificate)
        if ($ExpectedThumbprint -and ($thumb -ne $ExpectedThumbprint)) {
            $ok = $false
        }
        if ($RequireTimestamp -and ($null -eq $sig.TimeStamperCertificate)) {
            $ok = $false
        }
        if ($sig.SignerCertificate -and -not $AllowDevCertificate -and
            $sig.SignerCertificate.Subject -eq $sig.SignerCertificate.Issuer) { $ok = $false }
        if (-not $ok) { $allOk = $false }
        $results += [pscustomobject]@{
            file = (Split-Path -Leaf $file)
            status = $status
            subject = $subject
            thumbprint = $thumb
            development_cert = $isDev
            timestamped = ($null -ne $sig.TimeStamperCertificate)
            ok = $ok
        }
    }
    $results | ConvertTo-Json -Depth 4
    if (-not $allOk) { exit 1 }
    if ($SetupPath) {
        & $SignTool verify /pa /all /tw /v $SetupPath | Out-Host
        if ($LASTEXITCODE -ne 0) { exit 1 }
    }
    exit 0
}

if (-not $DevSelfSigned -and ($Thumbprint -notmatch '^[0-9a-fA-F]{40}$' -or -not $TimestampServer)) {
    throw 'Production signing requires a store thumbprint and a timestamp service.'
}
if ($RequireTimestamp -and -not $TimestampServer) {
    Write-Error 'Provide -TimestampServer when signing with -RequireTimestamp.'
    exit 1
}

$cert = $null
if ($DevSelfSigned -and $Thumbprint) { throw 'Choose either a store identity or a development certificate.' }
if ($Thumbprint) {
    $cert = Get-ChildItem Cert:\CurrentUser\My\$Thumbprint -ErrorAction SilentlyContinue
    if (-not $cert) { $cert = Get-ChildItem Cert:\LocalMachine\My\$Thumbprint -ErrorAction SilentlyContinue }
    if (-not $cert) { Write-Error "Code-signing certificate $Thumbprint not found."; exit 1 }
} elseif ($DevSelfSigned) {
    $cert = New-SelfSignedCertificate `
        -Type CodeSigningCert `
        -Subject 'CN=PrivacyGuard Development Test (NOT FOR PRODUCTION)' `
        -CertStoreLocation 'Cert:\CurrentUser\My' `
        -NotAfter (Get-Date).AddDays(7)
} else {
    Write-Error 'Provide -Thumbprint, -DevSelfSigned (test only), or -VerifyOnly.'
    exit 1
}
if (-not $DevSelfSigned -and (-not $cert.HasPrivateKey -or $cert.Subject -eq $cert.Issuer -or
    $cert.Subject -like '*Development Test (NOT FOR PRODUCTION)*')) { throw 'Production requires an authorized code-signing identity.' }
if ($SetupPath) {
    $store = if (Test-Path "Cert:\CurrentUser\My\$Thumbprint") { @() } else { @('/sm') }
    & $SignTool sign /fd SHA256 /tr $TimestampServer /td SHA256 /sha1 $Thumbprint @store $SetupPath
    if ($LASTEXITCODE -ne 0) { exit 1 }
    & $PSCommandPath -VerifyOnly -SetupPath $SetupPath -SignTool $SignTool -ExpectedThumbprint $Thumbprint
    exit $LASTEXITCODE
}

$signed = @()
foreach ($file in $Scripts) {
    $params = @{
        LiteralPath = $file
        Certificate = $cert
        HashAlgorithm = 'SHA256'
    }
    if ($TimestampServer) { $params['TimestampServer'] = $TimestampServer }
    $res = Set-AuthenticodeSignature @params
    if ((-not $DevSelfSigned -and $res.Status -ne 'Valid') -or
        ((-not $DevSelfSigned -or $RequireTimestamp) -and $null -eq $res.TimeStamperCertificate)) {
        Write-Error "Signing failed for $(Split-Path -Leaf $file): $($res.Status)"
        exit 1
    }
    $signed += [pscustomobject]@{
        file = (Split-Path -Leaf $file)
        status = $res.Status.ToString()
        thumbprint = $cert.Thumbprint
        subject = $cert.Subject
    }
}
$signed | ConvertTo-Json -Depth 4
exit 0
