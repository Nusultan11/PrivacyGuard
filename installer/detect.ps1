#Requires -Version 5.1
<#
.SYNOPSIS
  Detection rule for Microsoft Intune and Configuration Manager: reports PrivacyGuard installed when
  the registered version is at least -MinimumVersion and the program passes its own marker check.
  Exit 0 with output = installed; exit 1 without output = not installed.
#>
param(
    [string]$MinimumVersion = '1.16.0',
    [ValidateSet('User', 'Machine')][string]$Scope = 'Machine'
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'lifecycle.ps1')
try {
    Set-InstallScope $Scope
    $location = Get-RegisteredInstall
    if (-not $location) { exit 1 }
    $installed = Get-InstalledVersion $location
    if ($installed -and $installed -ge [version]$MinimumVersion) {
        Write-Output "PrivacyGuard $installed ($Scope)"
        exit 0
    }
} catch {
    exit 1
}
exit 1
