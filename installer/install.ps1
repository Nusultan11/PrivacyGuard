#Requires -Version 5.1
<#
.SYNOPSIS
  Installs PrivacyGuard for the current Windows user (no administrator rights) or, with
  -Scope Machine, for every user of the computer (administrators only; Intune, Configuration Manager).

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

.PARAMETER Scope
  User (default): %LOCALAPPDATA%\Programs\PrivacyGuard, no administrator rights.
  Machine: %ProgramFiles%\PrivacyGuard for every user; only administrators can change the program.

.PARAMETER PolicyFile
  Machine scope: install this organization policy (privacyguard.policy.v1) for every user.

.PARAMETER AllowDowngrade
  Replace a newer installed version (rollback to a kept release package). User data is kept.

.NOTES
  Exit codes: 0 installed; 1 failed (previous version kept); 1618 another PrivacyGuard setup is
  running; 1641 administrator rights required for -Scope Machine.
#>
param(
    [string]$InstallDir = '',
    [string]$WheelDir = '',
    [ValidateSet('User', 'Machine')][string]$Scope = 'User',
    [string]$PolicyFile = '',
    [ValidateSet('', 'ru', 'kk', 'en')][string]$Language = '',
    [switch]$AllowDowngrade,
    [switch]$NoExplorer,   # No Explorer menu or Send To entry.
    [switch]$NoShortcuts,  # No shortcuts, no "Apps & features" entry, no Explorer entries, no launch.
    [switch]$NoLaunch
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8

$Version = '1.23.0'
$Source = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'lifecycle.ps1')
Set-InstallScope $Scope
if (-not $InstallDir) { $InstallDir = $DefaultInstallDir }
if (-not $Language) {
    $Language = switch ((Get-UICulture).TwoLetterISOLanguageName) { 'kk' { 'kk' } 'en' { 'en' } default { 'ru' } }
}
$ShellLabels = @{
    ru = @{ Protect = 'PrivacyGuard: защитить'; Inspect = 'PrivacyGuard: проверить'; Restore = 'PrivacyGuard: восстановить'
            SendTo = 'PrivacyGuard: защитить' }
    kk = @{ Protect = 'PrivacyGuard: қорғау'; Inspect = 'PrivacyGuard: тексеру'; Restore = 'PrivacyGuard: қалпына келтіру'
            SendTo = 'PrivacyGuard: қорғау' }
    en = @{ Protect = 'PrivacyGuard: protect'; Inspect = 'PrivacyGuard: check'; Restore = 'PrivacyGuard: restore'
            SendTo = 'PrivacyGuard: protect' }
}[$Language]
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
$InstallDir = Resolve-InstallPath $InstallDir
$targetRoot = [IO.Path]::GetPathRoot($InstallDir).TrimEnd('\').TrimEnd(':')
$drive = Get-PSDrive -Name $targetRoot -ErrorAction SilentlyContinue
if (-not $drive) { $drive = (Get-Item $env:LOCALAPPDATA).PSDrive }
if ($drive.Free -lt 800MB) {
    Stop-Install 'На диске меньше 800 МБ свободного места.' 'Освободите место на диске и запустите установку ещё раз.'
}
if ($Scope -eq 'Machine' -and -not (Test-Elevated)) {
    Write-Host 'Установка для всех пользователей требует прав администратора.' -ForegroundColor Red
    exit 1641
}
if ($PolicyFile -and ($Scope -ne 'Machine' -or -not (Test-Path -LiteralPath $PolicyFile -PathType Leaf))) {
    Stop-Install 'Политику организации можно установить только вместе с установкой для всех пользователей.' 'Укажите -Scope Machine и существующий файл политики.'
}
try { $mutex = Enter-Lifecycle } catch { Write-Host 'Другая установка PrivacyGuard уже выполняется.' -ForegroundColor Red; exit 1618 }
try {
    if (-not $NoShortcuts -and (Get-RegisteredInstall) -and (Get-RegisteredInstall) -ne $InstallDir) {
        Stop-Install 'PrivacyGuard уже установлен в другой папке.' 'Выберите папку существующей установки.'
    }
    if (Test-PrivacyGuardRunning $InstallDir) {
        Stop-Install 'PrivacyGuard сейчас открыт.' 'Закройте окно PrivacyGuard, подождите минуту и запустите установку ещё раз.'
    }
    Repair-InstallTransaction $InstallDir
    $current = Get-InstalledVersion $InstallDir
    if ($current -gt [version]$Version -and -not $AllowDowngrade) {
        Stop-Install 'На компьютере уже установлена более новая версия.' 'Скачайте актуальный установщик PrivacyGuard.'
    }
    if (Test-Path -LiteralPath $InstallDir) {
        if (-not $current -and (Get-ChildItem -LiteralPath $InstallDir -Force | Select-Object -First 1)) {
            Stop-Install 'Папка уже занята.' 'Выберите пустую папку или папку установленного PrivacyGuard.'
        }
    }

    $transaction = "$InstallDir.setup"
    $work = Join-Path $transaction 'downloads'
    $stage = Join-Path $transaction 'stage'
    $previous = Join-Path $transaction 'previous'
    New-Item -ItemType Directory -Path (Split-Path -Parent $InstallDir) -Force | Out-Null
    New-Item -ItemType Directory -Path $transaction | Out-Null
    [IO.File]::WriteAllText((Join-Path $transaction 'privacyguard.transaction'), $InstallDir)
    $attempt = [guid]::NewGuid().ToString('N')
    try {
        New-Item -ItemType Directory -Path $work | Out-Null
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
        $arguments = @('--isolated', 'install', '--disable-pip-version-check', '--no-cache-dir', '--no-input', '--require-hashes',
            '--only-binary=:all:', '--no-deps', '--no-compile', '--target', $packages, '-r', $lock)
        if ($WheelDir) { $arguments += @('--no-index', '--find-links', $WheelDir) }
        $bootstrap = "import os, sys; os.environ['PIP_CONFIG_FILE'] = os.devnull; sys.path.insert(0, sys.argv.pop(1)); from pip._internal.cli.main import main; sys.exit(main(sys.argv[1:]))"
        # Windows PowerShell 5.1 turns redirected stderr into a terminating error under 'Stop', which
        # would replace the plain message below with pip's own text.
        $ErrorActionPreference = 'Continue'
        $pipOut = & $python -I -c $bootstrap $pip @arguments 2>&1
        $pipCode = $LASTEXITCODE
        $ErrorActionPreference = 'Stop'
        if ($pipCode -ne 0) {
            Write-Host (($pipOut | Select-Object -Last 10) -join "`n")
            Stop-Install 'Не удалось установить компоненты.' 'Проверьте подключение к интернету и запустите установку ещё раз.'
        }

        # 4. Program ----------------------------------------------------------------------
        Write-Step 'Копируем PrivacyGuard'
        Copy-Item (Join-Path $Source 'src\privacyguard') $packages -Recurse -Force
        Remove-Item (Join-Path $packages 'privacyguard\storage.py') -Force -ErrorAction SilentlyContinue
        Get-ChildItem $packages -Recurse -Directory -Filter '__pycache__' | Remove-Item -Recurse -Force
        Copy-Item (Join-Path $PSScriptRoot 'uninstall.ps1') $stage
        Copy-Item (Join-Path $PSScriptRoot 'lifecycle.ps1') $stage
        Copy-Item (Join-Path $PSScriptRoot 'privacyguard.ico') $stage

        # 5. Isolated environment ---------------------------------------------------------
        Write-Step 'Настраиваем изолированную среду для документов'
        $sid = (& $python -I -c "from privacyguard._win_sandbox import container_sid_string; print(container_sid_string())").Trim()
        if ($LASTEXITCODE -ne 0 -or $sid -notmatch '^S-1-15-2(-\d+){7}$') {
            Stop-Install 'Не удалось создать изолированную среду Windows.' 'Убедитесь, что используете Windows 10 или 11, и запустите установку ещё раз.'
        }
        # pip builds packages in this account's %TEMP% and moves them here with that folder's
        # permissions; for every user of the computer they must inherit the program folder's instead.
        & icacls.exe $stage /reset /T /C /Q | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Stop-Install 'Не удалось настроить права на папку программы.' 'Запустите установку ещё раз.'
        }
        & icacls.exe $stage /grant "*${sid}:(OI)(CI)RX" /T /Q | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Stop-Install 'Не удалось выдать права изолированной среде.' 'Установите программу в папку внутри вашего профиля (по умолчанию так и есть).'
        }
        $marker = @{ sandbox = 'appcontainer'; granted = $true; version = $Version; container = $sid; setup_id = $attempt
                     scope = $Scope } | ConvertTo-Json
        [IO.File]::WriteAllText((Join-Path $runtime 'privacyguard-runtime.json'), $marker, (New-Object Text.UTF8Encoding $false))

        # 6. Self-check -------------------------------------------------------------------
        Write-Step 'Проверяем работу'
        $ErrorActionPreference = 'Continue'
        $check = & $python -I -m privacyguard.doctor 2>&1
        $checkCode = $LASTEXITCODE
        $ErrorActionPreference = 'Stop'
        if ($checkCode -ne 0) {
            Write-Host ($check -join "`n")
            Stop-Install 'Самопроверка не прошла.' 'Перезагрузите компьютер и запустите установку ещё раз.'
        }

        # 7. Replace the previous version ------------------------------------------------
        if (Test-PrivacyGuardRunning $InstallDir) {
            Stop-Install 'PrivacyGuard сейчас открыт.' 'Закройте окно PrivacyGuard и повторите установку.'
        }
        [IO.File]::WriteAllText((Join-Path $transaction 'candidate'), $attempt)
        if ($current) {
            [IO.Directory]::Move($InstallDir, $previous)
        } elseif (Test-Path -LiteralPath $InstallDir) {
            [IO.Directory]::Delete($InstallDir)
        }
        [IO.Directory]::Move($stage, $InstallDir)
        $publishedPython = Join-Path $InstallDir 'runtime\python.exe'
        & $publishedPython -I -m privacyguard.doctor --quiet | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Stop-Install 'Самопроверка установленной копии не прошла.' 'Запустите установщик ещё раз.'
        }
        New-Item -ItemType File -Path (Join-Path $transaction 'committed') | Out-Null
    } finally {
        Repair-InstallTransaction $InstallDir
    }

    $runtime = Join-Path $InstallDir 'runtime'
    $launcher = Join-Path $runtime 'pythonw.exe'
    $icon = Join-Path $InstallDir 'privacyguard.ico'

    # 8. Organization policy (machine scope) ---------------------------------------------
    if ($PolicyFile) {
        Write-Step 'Устанавливаем политику организации'
        $ErrorActionPreference = 'Continue'
        & (Join-Path $InstallDir 'runtime\python.exe') -I -m privacyguard.admin install-policy --file $PolicyFile *> $null
        $policyCode = $LASTEXITCODE
        $ErrorActionPreference = 'Stop'
        if ($policyCode -eq 2) {
            Stop-Install 'Файл политики организации не прошёл проверку.' 'Проверьте файл командой privacyguard.admin validate и повторите установку.'
        } elseif ($policyCode -ne 0) {
            Stop-Install 'Не удалось сохранить политику организации в защищённой папке.' 'Запустите установку от имени администратора или SYSTEM и повторите.'
        }
    }

    # 9. Shortcuts, Explorer entries and uninstall entry ------------------------------
    if (-not $NoShortcuts) {
        Write-Step 'Создаём ярлыки на рабочем столе и в меню «Пуск»'
        $shell = New-Object -ComObject WScript.Shell
        foreach ($folder in (Get-ShortcutFolders $Scope)) {
            $link = $shell.CreateShortcut((Join-Path $folder 'PrivacyGuard.lnk'))
            $link.TargetPath = $launcher
            $link.Arguments = '-I -m privacyguard.app'
            $link.WorkingDirectory = $runtime
            $link.IconLocation = $icon
            $link.Description = 'Защита личных данных в документах'
            $link.Save()
        }
        if (-not $NoExplorer) {
            Write-Step 'Добавляем PrivacyGuard в меню Проводника и «Отправить»'
            Register-ShellIntegration $InstallDir $ShellLabels
            if ($Scope -eq 'User') {
                # Send To passes every selected file and folder to one launch.
                $link = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('SendTo')) 'PrivacyGuard.lnk'))
                $link.TargetPath = $launcher
                $link.Arguments = '-I -m privacyguard.app --intake protect'
                $link.WorkingDirectory = $runtime
                $link.IconLocation = $icon
                $link.Description = $ShellLabels.SendTo
                $link.Save()
            }
        }
    }
    if ($NoShortcuts) {
        Write-Host ''
        Write-Host "PrivacyGuard установлен в $InstallDir без ярлыков." -ForegroundColor Green
        exit 0
    }
    $key = $RegistrationKey
    New-Item -Path $key -Force | Out-Null
    $uninstallScript = (Join-Path $InstallDir 'uninstall.ps1').Replace("'", "''")
    $uninstallPolicy = 'if (-not (Get-ExecutionPolicy -List | Where-Object ExecutionPolicy -ne Undefined)) { Set-ExecutionPolicy -Scope Process AllSigned -Force }'
    $publisher = Get-AuthenticodeSignature -LiteralPath $PSCommandPath
    $uninstallCheck = ''
    if ($publisher.Status -eq 'Valid' -and $publisher.TimeStamperCertificate) {
        $helper = (Join-Path $InstallDir 'lifecycle.ps1').Replace("'", "''")
        $thumbprint = $publisher.SignerCertificate.Thumbprint
        $uninstallCheck = @"
    foreach (`$script in @('$uninstallScript', '$helper')) {
        `$signature = Get-AuthenticodeSignature -LiteralPath `$script
        if (`$signature.Status -ne 'Valid' -or -not `$signature.TimeStamperCertificate -or
            `$signature.SignerCertificate.Thumbprint -ne '$thumbprint') { exit 1 }
    }
"@
    }
    $uninstallCommand = "`$ErrorActionPreference = 'Stop'; $uninstallCheck`n$uninstallPolicy; & '$uninstallScript' -Scope $Scope; exit `$LASTEXITCODE"
    $uninstall = "`"$PSHOME\powershell.exe`" -NoProfile -EncodedCommand $([Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($uninstallCommand)))"
    # Unattended removal (Intune, Configuration Manager) keeps restoration keys and history.
    $quietCommand = $uninstallCommand.Replace("-Scope $Scope;", "-Scope $Scope -KeepData;")
    $quietUninstall = "`"$PSHOME\powershell.exe`" -NoProfile -NonInteractive -EncodedCommand $([Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($quietCommand)))"
    foreach ($pair in @(
        @('DisplayName', 'PrivacyGuard'), @('DisplayVersion', $Version), @('Publisher', 'PrivacyGuard'),
        @('InstallLocation', $InstallDir), @('DisplayIcon', $icon), @('UninstallString', $uninstall),
        @('QuietUninstallString', $quietUninstall))) {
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
} finally {
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}
