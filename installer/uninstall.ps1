#Requires -Version 5.1
<#
.SYNOPSIS
  Removes PrivacyGuard. Restore keys are deleted only with consent (or -RemoveData).
  -Scope Machine removes an installation for every user and needs administrator rights;
  each user's own data folder is left untouched there.
#>
param(
    [string]$InstallDir = $PSScriptRoot,
    [ValidateSet('', 'User', 'Machine')][string]$Scope = '',
    [switch]$RemoveData,
    [switch]$KeepData
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
. (Join-Path $PSScriptRoot 'lifecycle.ps1')

Write-Host 'Удаление PrivacyGuard' -ForegroundColor Cyan
$InstallDir = Resolve-InstallPath $InstallDir
if ($KeepData -and $RemoveData) { throw 'CONFLICTING_DATA_OPTIONS' }
if (-not $Scope) {
    $marker = Get-InstalledMetadata $InstallDir
    $Scope = if ($marker -and $marker.PSObject.Properties['scope']) { $marker.scope } else { 'User' }
}
Set-InstallScope $Scope
if ($Scope -eq 'Machine') {
    if (-not (Test-Elevated)) { Write-Host 'Нужны права администратора.' -ForegroundColor Red; exit 1641 }
    if ($RemoveData) { throw 'MACHINE_DATA_PER_USER' }
    $KeepData = $true
}
$mutex = Enter-Lifecycle
try {
    if (Test-PrivacyGuardRunning $InstallDir) {
        Write-Host 'Сначала закройте окно PrivacyGuard и подождите минуту.' -ForegroundColor Red
        exit 1
    }
    Repair-InstallTransaction $InstallDir
    if (-not (Get-InstalledVersion $InstallDir)) { throw 'INSTALL_NOT_FOUND' }
    $registered = Get-RegisteredInstall
    $ownsProfile = $Scope -eq 'User' -and ($registered -eq $InstallDir -or (-not $registered -and $InstallDir -eq $DefaultInstallDir))
    if ($RemoveData -and -not $ownsProfile) { throw 'SHARED_DATA_NOT_OWNED' }
    if ($ownsProfile) {
        Assert-LocalPath $PrivateDataDir
        if (-not $RemoveData -and -not $KeepData -and (Test-Path -LiteralPath $PrivateDataDir)) {
            Write-Host 'Удалить также ключи восстановления и историю?'
            Write-Host 'Если удалить, метки в уже защищённых файлах нельзя будет заменить исходными данными.'
            $answer = Read-Host 'Введите Д, чтобы удалить, или нажмите Enter, чтобы сохранить'
            $RemoveData = $answer -match '^(д|Д|y|Y)$'
        }
        # The isolated-environment profile is shared by every PrivacyGuard of this Windows account:
        # it is removed only with the last one (PG-QA-17).
        if (-not (Test-OtherRuntime $InstallDir)) {
            $python = Join-Path $InstallDir 'runtime\python.exe'
            & $python -I -c "import ctypes; hr = ctypes.WinDLL('userenv').DeleteAppContainerProfile('PrivacyGuard.DocumentWorker'); raise SystemExit(0 if hr & 0xffffffff in (0, 0x80070002, 0x80070490) else 1)"
            if ($LASTEXITCODE -ne 0) { throw 'APPCONTAINER_REMOVAL_FAILED' }
        } else {
            Write-Host 'Другая установка PrivacyGuard продолжает использовать изолированную среду: она сохранена.'
        }
    }

    Set-Location -LiteralPath (Split-Path -Parent $InstallDir)
    Remove-Item -LiteralPath $InstallDir -Recurse -Force
    if ($registered -eq $InstallDir) {
        foreach ($folder in (Get-ShortcutFolders $Scope)) {
            $link = Join-Path $folder 'PrivacyGuard.lnk'
            if (Test-Path -LiteralPath $link) { Remove-Item -LiteralPath $link -Force }
        }
        Unregister-ShellIntegration
        Remove-Item -LiteralPath $RegistrationKey -Recurse -Force
    }
    if ($RemoveData) {
        if (Test-Path -LiteralPath $PrivateDataDir) { Remove-Item -LiteralPath $PrivateDataDir -Recurse -Force }
        Write-Host 'Ключи восстановления и история удалены.'
    } else {
        Write-Host 'Ключи восстановления и история сохранены.'
    }
    Write-Host 'PrivacyGuard удалён.' -ForegroundColor Green
} finally {
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}
