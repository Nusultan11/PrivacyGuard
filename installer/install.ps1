#Requires -Version 5.1
<#
.SYNOPSIS
  Installs PrivacyGuard for the current Windows user without administrator rights.

.DESCRIPTION
  1. Downloads the official Python 3.12 embeddable package and verifies its SHA-256.
  2. Installs the dependencies of requirements.lock only with matching SHA-256 values.
  3. Copies PrivacyGuard into a separate program folder.
  4. Grants the AppContainer isolated environment read access to that folder only.
  5. Runs the self-check and creates shortcuts and the "Apps & features" entry.
  User data (restore keys and history) is stored separately and is kept on update.

.PARAMETER WheelDir
  Folder for installation without internet: python-3.12.10-embed-amd64.zip, pip-26.3-py3-none-any.whl
  and every package of requirements.lock.
#>
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'Programs\PrivacyGuard'),
    [string]$WheelDir = '',
    [switch]$NoShortcuts,  # No shortcuts, no "Apps & features" entry, no launch.
    [switch]$NoLaunch
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8

$Version = '1.6.1'
$Source = Split-Path -Parent $PSScriptRoot
$PythonFile = 'python-3.12.10-embed-amd64.zip'
$PythonUrl = "https://www.python.org/ftp/python/3.12.10/$PythonFile"
$PythonSha = '4ACBED6DD1C744B0376E3B1CF57CE906F9DC9E95E68824584C8099A63025A3C3'
$PipFile = 'pip-26.3-py3-none-any.whl'
$PipUrl = "https://files.pythonhosted.org/packages/07/25/ee8c38ae72d66b844ce8eb9711ba905dba21ca1a8a0c960057c41cd23337/$PipFile"
$PipSha = 'F3B60B20FFAADD4415ED7957212A38AC63FA4C5FA375BD0F4A797777940FAD13'

function Write-Step([string]$Text) { Write-Host "  $Text" }

function Stop-Install([string]$Text, [string]$Fix) {
    Write-Host ''
    Write-Host "Установка не завершена. $Text" -ForegroundColor Red
    Write-Host "Что сделать: $Fix"
    exit 1
}

function Get-Verified([string]$Url, [string]$Name, [string]$Sha, [string]$Folder) {
    $target = Join-Path $Folder $Name
    if ($WheelDir) {
        $local = Join-Path $WheelDir $Name
        if (-not (Test-Path $local)) { Stop-Install "В папке $WheelDir нет файла $Name." 'Скопируйте полный комплект для установки без интернета.' }
        Copy-Item $local $target
    } else {
        try {
            Invoke-WebRequest -Uri $Url -OutFile $target -UseBasicParsing
        } catch {
            Stop-Install 'Не удалось скачать компоненты.' 'Проверьте подключение к интернету и запустите установку ещё раз.'
        }
    }
    if ((Get-FileHash $target -Algorithm SHA256).Hash -ne $Sha) {
        Stop-Install "Файл $Name не прошёл проверку подлинности." 'Запустите установку ещё раз. Если ошибка повторится, не продолжайте и сообщите о ней.'
    }
    return $target
}

Write-Host ''
Write-Host "Установка PrivacyGuard $Version" -ForegroundColor Cyan
Write-Host ''

# 1. Computer check ---------------------------------------------------------------
Write-Step 'Проверяем компьютер'
if ($env:OS -ne 'Windows_NT' -or $env:PROCESSOR_ARCHITECTURE -ne 'AMD64') {
    Stop-Install 'Нужна 64-разрядная Windows 10 или 11.' 'Установите PrivacyGuard на компьютер с 64-разрядной Windows 10 или 11.'
}
if ([Environment]::OSVersion.Version.Major -lt 10) {
    Stop-Install 'Нужна Windows 10 или 11.' 'Обновите Windows.'
}
if (-not (Test-Path (Join-Path $Source 'src\privacyguard\__init__.py'))) {
    Stop-Install 'Не найдены файлы программы рядом с установщиком.' 'Распакуйте архив PrivacyGuard полностью и запустите «Установить PrivacyGuard» из распакованной папки.'
}
$drive = (Get-Item $env:LOCALAPPDATA).PSDrive
if ($drive.Free -lt 800MB) {
    Stop-Install 'На диске меньше 800 МБ свободного места.' 'Освободите место на диске и запустите установку ещё раз.'
}
$InstallDir = [IO.Path]::GetFullPath($InstallDir).TrimEnd('\')
$parent = Split-Path -Parent $InstallDir
if (-not $parent -or $InstallDir -eq [IO.Path]::GetPathRoot($InstallDir).TrimEnd('\')) {
    Stop-Install 'Выбрана папка диска.' 'Выберите отдельную папку для PrivacyGuard.'
}
if (Test-Path -LiteralPath $InstallDir) {
    $existing = Get-Item -LiteralPath $InstallDir -Force
    $markerPath = Join-Path $InstallDir 'runtime\privacyguard-runtime.json'
    if (-not $existing.PSIsContainer -or ($existing.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        ((Get-ChildItem -LiteralPath $InstallDir -Force | Select-Object -First 1) -and
            -not (Test-Path -LiteralPath $markerPath -PathType Leaf))) {
        Stop-Install 'Папка уже занята.' 'Выберите пустую папку или папку установленного PrivacyGuard.'
    }
}
$running = Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($InstallDir, [StringComparison]::OrdinalIgnoreCase) }
if ($running) {
    Stop-Install 'PrivacyGuard сейчас открыт.' 'Закройте окно PrivacyGuard, подождите минуту и запустите установку ещё раз.'
}

$work = Join-Path $env:TEMP ("PrivacyGuardSetup-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $work | Out-Null
$attempt = [guid]::NewGuid().ToString('N')
$stage = "$InstallDir.new-$attempt"
$previous = "$InstallDir.old-$attempt"
try {
    $runtime = Join-Path $stage 'runtime'
    $packages = Join-Path $runtime 'Lib\site-packages'
    New-Item -ItemType Directory -Path $packages -Force | Out-Null

    # 2. Python ------------------------------------------------------------------
    Write-Step 'Загружаем среду выполнения Python 3.12 (11 МБ)'
    $zip = Get-Verified $PythonUrl $PythonFile $PythonSha $work
    Expand-Archive -Path $zip -DestinationPath $runtime -Force
    Set-Content -Path (Join-Path $runtime 'python312._pth') -Value "python312.zip`r`n.`r`nLib\site-packages`r`n" -Encoding ASCII -NoNewline
    $python = Join-Path $runtime 'python.exe'

    # 3. Packages ---------------------------------------------------------------------
    Write-Step 'Устанавливаем компоненты распознавания (около 95 МБ, несколько минут)'
    $pip = Get-Verified $PipUrl $PipFile $PipSha $work
    $lock = Join-Path $PSScriptRoot 'requirements.lock'
    $arguments = @('install', '--disable-pip-version-check', '--no-cache-dir', '--no-input', '--require-hashes',
        '--only-binary=:all:', '--no-deps', '--no-compile', '--target', $packages, '-r', $lock)
    if ($WheelDir) { $arguments += @('--no-index', '--find-links', $WheelDir) }
    $bootstrap = "import sys; sys.path.insert(0, sys.argv.pop(1)); from pip._internal.cli.main import main; sys.exit(main(sys.argv[1:]))"
    & $python -I -c $bootstrap $pip @arguments | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Stop-Install 'Не удалось установить компоненты.' 'Проверьте подключение к интернету и запустите установку ещё раз.'
    }

    # 4. Program ----------------------------------------------------------------------
    Write-Step 'Копируем PrivacyGuard'
    Copy-Item (Join-Path $Source 'src\privacyguard') $packages -Recurse -Force
    Get-ChildItem $packages -Recurse -Directory -Filter '__pycache__' | Remove-Item -Recurse -Force
    Copy-Item (Join-Path $PSScriptRoot 'uninstall.ps1') $stage
    Copy-Item (Join-Path $PSScriptRoot 'privacyguard.ico') $stage

    # 5. Isolated environment ---------------------------------------------------------
    Write-Step 'Настраиваем изолированную среду для документов'
    $sid = (& $python -I -c "from privacyguard._win_sandbox import container_sid_string; print(container_sid_string())").Trim()
    if ($LASTEXITCODE -ne 0 -or $sid -notmatch '^S-1-15-2(-\d+){7}$') {
        Stop-Install 'Не удалось создать изолированную среду Windows.' 'Убедитесь, что используете Windows 10 или 11, и запустите установку ещё раз.'
    }
    & icacls.exe $stage /grant "*${sid}:(OI)(CI)RX" /T /Q | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Stop-Install 'Не удалось выдать права изолированной среде.' 'Установите программу в папку внутри вашего профиля (по умолчанию так и есть).'
    }
    $marker = @{ sandbox = 'appcontainer'; granted = $true; version = $Version; container = $sid } | ConvertTo-Json
    [IO.File]::WriteAllText((Join-Path $runtime 'privacyguard-runtime.json'), $marker, (New-Object Text.UTF8Encoding $false))

    # 6. Self-check -------------------------------------------------------------------
    Write-Step 'Проверяем работу'
    $check = & $python -I -m privacyguard.doctor 2>&1
    if ($LASTEXITCODE -ne 0) {
        Write-Host ($check -join "`n")
        Stop-Install 'Самопроверка не прошла.' 'Перезагрузите компьютер и запустите установку ещё раз.'
    }

    # 7. Replace the previous version ------------------------------------------------
    if (Test-Path -LiteralPath $InstallDir) { [IO.Directory]::Move($InstallDir, $previous) }
    try {
        [IO.Directory]::Move($stage, $InstallDir)
    } catch {
        if (Test-Path -LiteralPath $previous) { [IO.Directory]::Move($previous, $InstallDir) }
        throw
    }
    if (Test-Path -LiteralPath $previous) { Remove-Item -LiteralPath $previous -Recurse -Force }
} finally {
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue }
}

$runtime = Join-Path $InstallDir 'runtime'
$launcher = Join-Path $runtime 'pythonw.exe'
$icon = Join-Path $InstallDir 'privacyguard.ico'

# 8. Shortcuts and uninstall entry -----------------------------------------------
if (-not $NoShortcuts) {
    Write-Step 'Создаём ярлыки на рабочем столе и в меню «Пуск»'
    $shell = New-Object -ComObject WScript.Shell
    foreach ($folder in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
        $link = $shell.CreateShortcut((Join-Path $folder 'PrivacyGuard.lnk'))
        $link.TargetPath = $launcher
        $link.Arguments = '-I -m privacyguard.app'
        $link.WorkingDirectory = $runtime
        $link.IconLocation = $icon
        $link.Description = 'Защита личных данных в документах'
        $link.Save()
    }
}
if ($NoShortcuts) {
    Write-Host ''
    Write-Host "PrivacyGuard установлен в $InstallDir без ярлыков." -ForegroundColor Green
    exit 0
}
$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\PrivacyGuard'
New-Item -Path $key -Force | Out-Null
$uninstall = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $InstallDir 'uninstall.ps1')`""
foreach ($pair in @(
    @('DisplayName', 'PrivacyGuard'), @('DisplayVersion', $Version), @('Publisher', 'PrivacyGuard'),
    @('InstallLocation', $InstallDir), @('DisplayIcon', $icon), @('UninstallString', $uninstall))) {
    Set-ItemProperty -Path $key -Name $pair[0] -Value $pair[1]
}
Set-ItemProperty -Path $key -Name 'NoModify' -Value 1 -Type DWord
Set-ItemProperty -Path $key -Name 'NoRepair' -Value 1 -Type DWord

Write-Host ''
Write-Host 'PrivacyGuard установлен.' -ForegroundColor Green
Write-Host 'Запускайте его ярлыком «PrivacyGuard» на рабочем столе или в меню «Пуск».'
if (-not $NoLaunch) {
    Start-Process -FilePath $launcher -ArgumentList '-I', '-m', 'privacyguard.app' -WorkingDirectory $runtime
}
exit 0
