#Requires -Version 5.1
<#
.SYNOPSIS
  Authenticode signing and independent signature verification for PrivacyGuard PowerShell scripts.

.DESCRIPTION
  Signs installer\install.ps1, installer\update.ps1, installer\uninstall.ps1, and installer\sign_release.ps1
  using an authorized code-signing certificate (thumbprint from Windows certificate store or PFX file)
  with optional RFC-3161 timestamping.

  With -VerifyOnly, independently verifies Authenticode signatures and rejects NotSigned, HashMismatch,
  or untrusted signers unless -AllowDevCertificate is explicitly passed for non-production test builds.
#>
param(
    [string]$TargetDir = (Split-Path -Parent $PSScriptRoot),
    [string]$Thumbprint = '',
    [string]$PfxPath = '',
    [SecureString]$PfxPassword = $null,
    [string]$TimestampServer = '',
    [switch]$DevSelfSigned,
    [switch]$VerifyOnly,
    [switch]$AllowDevCertificate,
    [string]$ExpectedThumbprint = ''
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
[Console]::OutputEncoding = [Text.Encoding]::UTF8

$Scripts = @(
    'installer\install.ps1',
    'installer\update.ps1',
    'installer\uninstall.ps1',
    'installer\sign_release.ps1'
) | ForEach-Object { Join-Path $TargetDir $_ } | Where-Object { Test-Path $_ }

if (-not $Scripts) {
    Write-Error 'No PowerShell installer scripts found under TargetDir.'
    exit 1
}

if ($VerifyOnly) {
    $results = @()
    $allOk = $true
    foreach ($file in $Scripts) {
        $sig = Get-AuthenticodeSignature -FilePath $file
        $status = $sig.Status.ToString()
        $subject = if ($sig.SignerCertificate) { $sig.SignerCertificate.Subject } else { '' }
        $thumb = if ($sig.SignerCertificate) { $sig.SignerCertificate.Thumbprint } else { '' }
        $isDev = $subject -like '*Development Test (NOT FOR PRODUCTION)*'
        $ok = ($status -eq 'Valid') -and (-not $isDev -or $AllowDevCertificate)
        if ($AllowDevCertificate -and $status -eq 'UnknownError' -and $sig.SignerCertificate -and $isDev) {
            # Self-signed dev cert not installed into Trusted Root: verify hash integrity separately
            $ok = ($sig.StatusMessage -notlike '*hash*' -and $sig.StatusMessage -notlike '*modified*')
        }
        if ($ExpectedThumbprint -and ($thumb -ne $ExpectedThumbprint)) {
            $ok = $false
        }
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
    exit 0
}

$cert = $null
if ($Thumbprint) {
    $cert = Get-ChildItem Cert:\CurrentUser\My\$Thumbprint -ErrorAction SilentlyContinue
    if (-not $cert) { $cert = Get-ChildItem Cert:\LocalMachine\My\$Thumbprint -ErrorAction SilentlyContinue }
    if (-not $cert) { Write-Error "Code-signing certificate $Thumbprint not found."; exit 1 }
} elseif ($PfxPath) {
    if (-not (Test-Path $PfxPath)) { Write-Error "PFX file not found: $PfxPath"; exit 1 }
    $cert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2
    $cert.Import($PfxPath, $PfxPassword, [System.Security.Cryptography.X509Certificates.X509KeyStorageFlags]::Exportable)
} elseif ($DevSelfSigned) {
    $cert = New-SelfSignedCertificate `
        -Type CodeSigningCert `
        -Subject 'CN=PrivacyGuard Development Test (NOT FOR PRODUCTION)' `
        -CertStoreLocation 'Cert:\CurrentUser\My' `
        -NotAfter (Get-Date).AddDays(7)
} else {
    Write-Error 'Provide -Thumbprint, -PfxPath, -DevSelfSigned (test only), or -VerifyOnly.'
    exit 1
}

$signed = @()
foreach ($file in $Scripts) {
    $params = @{
        FilePath = $file
        Certificate = $cert
        HashAlgorithm = 'SHA256'
    }
    if ($TimestampServer) { $params['TimestampServer'] = $TimestampServer }
    $res = Set-AuthenticodeSignature @params
    $signed += [pscustomobject]@{
        file = (Split-Path -Leaf $file)
        status = $res.Status.ToString()
        thumbprint = $cert.Thumbprint
        subject = $cert.Subject
    }
}
$signed | ConvertTo-Json -Depth 4
exit 0
