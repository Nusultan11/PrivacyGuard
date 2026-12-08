#Requires -Version 5.1
<#
.SYNOPSIS
  Cryptographically verified PrivacyGuard updater with atomic swap and automatic rollback (SR-13, ROADMAP 5).

.DESCRIPTION
  1. Verifies the detached Ed25519 signature (`release-manifest.sig`) against a pinned trusted public key.
  2. Verifies SHA-256 of the release archive and every contained file against `release-manifest.json`.
  3. Requires timestamped Authenticode signatures from the authorized publisher for production.
  4. Rejects unsigned, tampered, corrupted, untrusted, or downgraded packages before changing the installation.
  5. Preserves `%LOCALAPPDATA%\PrivacyGuard\data` (Vault, keys, history) and rolls back automatically on failure.
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$PackageDir,
    [Parameter(Mandatory = $true)]
    [string]$TrustedPublicKey,
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'Programs\PrivacyGuard'),
    [string]$WheelDir = '',
    [string]$TrustedThumbprint = '',
    [switch]$RequireAuthenticode,
    [switch]$AllowDevCertificate,
    [switch]$AllowSameOrDowngrade,
    [switch]$NoShortcuts,
    [switch]$NoLaunch,
    [string]$VerifierPython = ''
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8

function Stop-Update([string]$Code, [string]$Text) {
    Write-Host "UPDATE_FAILED:$Code - $Text" -ForegroundColor Red
    exit 1
}

if (-not (Test-Path $PackageDir)) { Stop-Update 'PACKAGE_MISSING' 'Папка с пакетом обновления не найдена.' }
if (-not (Test-Path $TrustedPublicKey)) { Stop-Update 'KEY_MISSING' 'Файл доверенного открытого ключа не найден.' }

. (Join-Path $PSScriptRoot 'lifecycle.ps1')
$InstallDir = Resolve-InstallPath $InstallDir

# Locate verifier Python (installed runtime preferred; explicit override for fresh/CI tests)
$python = $VerifierPython
if (-not $python) {
    $candidate = Join-Path $InstallDir 'runtime\python.exe'
    if (Test-Path $candidate) { $python = $candidate }
}
if (-not $python -or -not (Test-Path $python)) {
    Stop-Update 'RUNTIME_MISSING' 'Не найдена среда выполнения для проверки подписи обновления.'
}

$work = Join-Path $env:TEMP ('PrivacyGuardUpdate-' + [guid]::NewGuid().ToString('N'))
$extractDir = Join-Path $work 'extracted'
New-Item -ItemType Directory -Path $extractDir -Force | Out-Null

try {
    # 1. Fail-closed Ed25519 + SHA-256 manifest + safe extraction verification BEFORE trusting manifest fields
    $verifierScript = Join-Path $PSScriptRoot 'build_release.py'
    if (-not (Test-Path $verifierScript)) {
        Stop-Update 'VERIFIER_MISSING' 'Скрипт проверки пакета не найден.'
    }
    $verifyArgs = @($verifierScript, 'verify', '--package', $PackageDir, '--public-key', $TrustedPublicKey, '--extract-to', $extractDir)
    if ($AllowDevCertificate) { $verifyArgs += '--allow-dev' }
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $verifyOut = & $python -I @verifyArgs 2>&1
    $verifyCode = $LASTEXITCODE
    $ErrorActionPreference = $prevEap
    if ($verifyCode -ne 0) {
        Stop-Update 'PACKAGE_VERIFICATION_FAILED' "Пакет обновления отклонён проверкой подписи или целостности: $verifyOut"
    }

    # 2. Anti-downgrade check against cryptographically verified manifest version
    $verifiedInfo = ($verifyOut | Out-String) | ConvertFrom-Json
    $newVersion = [string]$verifiedInfo.version
    $development = $verifiedInfo.kind -eq 'development'
    if (-not $development -and ($TrustedThumbprint -notmatch '^[0-9a-fA-F]{40}$' -or $AllowSameOrDowngrade -or $AllowDevCertificate)) {
        Stop-Update 'PRODUCTION_POLICY_REQUIRED' 'Для обновления нужен доверенный издатель и действительная подпись Windows.'
    }

    # 3. Mandatory Windows Authenticode verification for production.
    if (-not $development -or $RequireAuthenticode -or $TrustedThumbprint) {
        $signScript = Join-Path $PSScriptRoot 'sign_release.ps1'
        $sigArgs = @{ TargetDir = $extractDir; VerifyOnly = $true }
        if ($development) { $sigArgs['AllowDevCertificate'] = $true }
        if ($TrustedThumbprint) { $sigArgs['ExpectedThumbprint'] = $TrustedThumbprint }
        & $signScript @sigArgs | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Stop-Update 'AUTHENTICODE_INVALID' 'Подпись Authenticode скриптов установщика недействительна или не доверена.'
        }
    }

    $mutex = Enter-Lifecycle
    try {
        if (Test-PrivacyGuardRunning $InstallDir) { Stop-Update 'APP_RUNNING' 'Закройте PrivacyGuard перед обновлением.' }
        Repair-InstallTransaction $InstallDir
        $currentVersion = Get-InstalledVersion $InstallDir
        if ($currentVersion -and -not $AllowSameOrDowngrade -and [version]$newVersion -le $currentVersion) {
            Stop-Update 'DOWNGRADE_REJECTED' "Версия $newVersion не новее установленной $currentVersion."
        }
        $extractedInstaller = Join-Path $extractDir 'installer\install.ps1'
        $installed = Get-InstalledMetadata $InstallDir
        $scope = if ($installed -and $installed.PSObject.Properties['scope']) { $installed.scope } else { 'User' }
        $instParams = @{ InstallDir = $InstallDir; NoLaunch = $true; Scope = $scope }
        if ($AllowSameOrDowngrade) { $instParams['AllowDowngrade'] = $true }
        if ($WheelDir) { $instParams['WheelDir'] = $WheelDir }
        if ($NoShortcuts) { $instParams['NoShortcuts'] = $true }
        try {
            $LASTEXITCODE = 0
            & $extractedInstaller @instParams
            if ($LASTEXITCODE -ne 0 -or (Get-InstalledVersion $InstallDir) -ne [version]$newVersion) { throw 'INSTALL_FAILED' }
        } catch {
            Stop-Update 'INSTALL_FAILED' 'Не удалось завершить обновление. Запустите установщик ещё раз.'
        }
    } finally {
        $mutex.ReleaseMutex()
        $mutex.Dispose()
    }
    Write-Host "PrivacyGuard успешно обновлён до версии $newVersion." -ForegroundColor Green
    if (-not $NoLaunch -and -not $NoShortcuts) {
        $launcher = Join-Path $InstallDir 'runtime\pythonw.exe'
        Start-Process -FilePath $launcher -ArgumentList '-I', '-m', 'privacyguard.app' -WorkingDirectory (Join-Path $InstallDir 'runtime')
    }
    exit 0
} finally {
    Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue
}
