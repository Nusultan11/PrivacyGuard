#Requires -Version 5.1
<#
.SYNOPSIS
  Cryptographically verified PrivacyGuard updater with atomic swap and automatic rollback (SR-13, ROADMAP 5).

.DESCRIPTION
  1. Verifies the detached Ed25519 signature (`release-manifest.sig`) against a pinned trusted public key.
  2. Verifies SHA-256 of the release archive and every contained file against `release-manifest.json`.
  3. Optionally verifies Windows Authenticode signature on the extracted installer scripts.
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

function Compare-SemVer([string]$A, [string]$B) {
    $va = [version]($A -replace '-.*$', '')
    $vb = [version]($B -replace '-.*$', '')
    return $va.CompareTo($vb)
}

if (-not (Test-Path $PackageDir)) { Stop-Update 'PACKAGE_MISSING' 'Папка с пакетом обновления не найдена.' }
if (-not (Test-Path $TrustedPublicKey)) { Stop-Update 'KEY_MISSING' 'Файл доверенного открытого ключа не найден.' }

$running = Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($InstallDir, [StringComparison]::OrdinalIgnoreCase) }
if ($running) {
    Stop-Update 'APP_RUNNING' 'Закройте PrivacyGuard перед обновлением.'
}

# Locate verifier Python (installed runtime preferred; explicit override for fresh/CI tests)
$python = $VerifierPython
if (-not $python) {
    $candidate = Join-Path $InstallDir 'runtime\python.exe'
    if (Test-Path $candidate) { $python = $candidate }
}
if (-not $python -or -not (Test-Path $python)) {
    Stop-Update 'RUNTIME_MISSING' 'Не найдена среда выполнения для проверки подписи обновления.'
}

# Anti-downgrade check against currently installed version (if present)
$manifestPath = Join-Path $PackageDir 'release-manifest.json'
if (-not (Test-Path $manifestPath)) { Stop-Update 'MANIFEST_MISSING' 'Отсутствует манифест обновления.' }
$manifest = Get-Content $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
$newVersion = [string]$manifest.version
$runtimeMeta = Join-Path $InstallDir 'runtime\privacyguard-runtime.json'
if ((Test-Path $runtimeMeta) -and (-not $AllowSameOrDowngrade)) {
    $currentVersion = [string](Get-Content $runtimeMeta -Raw -Encoding UTF8 | ConvertFrom-Json).version
    if ($currentVersion -and (Compare-SemVer $newVersion $currentVersion) -le 0) {
        Stop-Update 'DOWNGRADE_REJECTED' "Версия $newVersion не новее установленной $currentVersion."
    }
}

$work = Join-Path $env:TEMP ('PrivacyGuardUpdate-' + [guid]::NewGuid().ToString('N'))
$extractDir = Join-Path $work 'extracted'
$backupDir = "$InstallDir.prev"
New-Item -ItemType Directory -Path $extractDir -Force | Out-Null

try {
    # 1. Fail-closed Ed25519 + SHA-256 manifest + safe extraction verification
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

    # 2. Optional Windows Authenticode verification on extracted PowerShell scripts
    if ($RequireAuthenticode -or $TrustedThumbprint) {
        $signScript = Join-Path $PSScriptRoot 'sign_release.ps1'
        $sigArgs = @{ TargetDir = $extractDir; VerifyOnly = $true }
        if ($AllowDevCertificate) { $sigArgs['AllowDevCertificate'] = $true }
        if ($TrustedThumbprint) { $sigArgs['ExpectedThumbprint'] = $TrustedThumbprint }
        & $signScript @sigArgs | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Stop-Update 'AUTHENTICODE_INVALID' 'Подпись Authenticode скриптов установщика недействительна или не доверена.'
        }
    }

    # 3. Backup current installation before swap (user data in %LOCALAPPDATA%\PrivacyGuard\data stays untouched)
    $hadExisting = Test-Path $InstallDir
    if ($hadExisting) {
        if (Test-Path $backupDir) { Remove-Item $backupDir -Recurse -Force }
        Copy-Item $InstallDir $backupDir -Recurse -Force
    }

    # 4. Run verified extracted installer
    $extractedInstaller = Join-Path $extractDir 'installer\install.ps1'
    $instParams = @{ InstallDir = $InstallDir; NoLaunch = $true }
    if ($WheelDir) { $instParams['WheelDir'] = $WheelDir }
    if ($NoShortcuts) { $instParams['NoShortcuts'] = $true }
    try {
        & $extractedInstaller @instParams
        if ($LASTEXITCODE -ne 0) { throw 'INSTALL_FAILED' }
        $newPython = Join-Path $InstallDir 'runtime\python.exe'
        & $newPython -I -m privacyguard.doctor --quiet
        if ($LASTEXITCODE -ne 0) { throw 'DOCTOR_FAILED' }
    } catch {
        # Automatic rollback on failure
        if ($hadExisting -and (Test-Path $backupDir)) {
            if (Test-Path $InstallDir) { Remove-Item $InstallDir -Recurse -Force -ErrorAction SilentlyContinue }
            Move-Item $backupDir $InstallDir -Force
        }
        Stop-Update 'ROLLBACK_EXECUTED' 'Обновление не прошло проверку; восстановлена предыдущая версия.'
    }

    if (Test-Path $backupDir) { Remove-Item $backupDir -Recurse -Force }
    Write-Host "PrivacyGuard успешно обновлён до версии $newVersion." -ForegroundColor Green
    if (-not $NoLaunch -and -not $NoShortcuts) {
        $launcher = Join-Path $InstallDir 'runtime\pythonw.exe'
        Start-Process -FilePath $launcher -ArgumentList '-I', '-m', 'privacyguard.app' -WorkingDirectory (Join-Path $InstallDir 'runtime')
    }
    exit 0
} finally {
    Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue
}
