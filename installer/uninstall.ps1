#Requires -Version 5.1
<#
.SYNOPSIS
  Удаляет PrivacyGuard текущего пользователя. Ключи восстановления удаляются только с согласия.
#>
param(
    [string]$InstallDir = $PSScriptRoot,
    [switch]$RemoveData,
    [switch]$KeepData
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$data = Join-Path $env:LOCALAPPDATA 'PrivacyGuard'
$runtime = Join-Path $InstallDir 'runtime'
$python = Join-Path $runtime 'python.exe'

Write-Host 'Удаление PrivacyGuard' -ForegroundColor Cyan
$running = Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($InstallDir, [StringComparison]::OrdinalIgnoreCase) }
if ($running) {
    Write-Host 'Сначала закройте окно PrivacyGuard и подождите минуту.' -ForegroundColor Red
    exit 1
}
if (-not $RemoveData -and -not $KeepData -and (Test-Path $data)) {
    Write-Host 'Удалить также ключи восстановления и историю?'
    Write-Host 'Если удалить, метки в уже защищённых файлах нельзя будет заменить исходными данными.'
    $answer = Read-Host 'Введите Д, чтобы удалить, или нажмите Enter, чтобы сохранить'
    $RemoveData = $answer -match '^(д|Д|y|Y)$'
}
if (Test-Path $python) {
    & $python -I -c "import ctypes; ctypes.WinDLL('userenv').DeleteAppContainerProfile('PrivacyGuard.DocumentWorker')" 2>$null | Out-Null
}
foreach ($folder in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
    Remove-Item (Join-Path $folder 'PrivacyGuard.lnk') -Force -ErrorAction SilentlyContinue
}
Remove-Item 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\PrivacyGuard' -Recurse -Force -ErrorAction SilentlyContinue
if ($RemoveData) {
    Remove-Item $data -Recurse -Force -ErrorAction SilentlyContinue
    Write-Host 'Ключи восстановления и история удалены.'
} else {
    Write-Host "Ключи восстановления сохранены в $data"
}
Set-Location $env:TEMP
Remove-Item $InstallDir -Recurse -Force -ErrorAction SilentlyContinue
Write-Host 'PrivacyGuard удалён.' -ForegroundColor Green
