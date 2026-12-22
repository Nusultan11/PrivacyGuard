#Requires -Version 5.1
<#
.SYNOPSIS
  Installed-lifecycle and enterprise deployment qualification on a disposable, elevated Windows host
  (the hosted runner of .github/workflows/qualify.yml). Never run it on a workstation: it installs and
  removes PrivacyGuard for the current account and for the machine, creates a standard Windows account
  and changes firewall rules.

.DESCRIPTION
  User part (ROADMAP 5): clean offline install of the previous release with representative fictional
  data, interrupted upgrade, concurrent setup, upgrade, failed update, repair, verified archive updates
  and their refusals, rollback and forward update, shortcuts, Explorer verbs, Send To and single-instance
  hand-over, offline operation, the folder command on a disk that fills up (ROADMAP 10), removal keeping
  and removing data.
  Machine part (ROADMAP 9): machine-scope install with a managed policy, upgrade, detection rule, ACLs,
  a standard employee account, policy replacement (command and UAC helper), untrusted policy locations,
  content-free diagnostics, rollback, Setup argument refusals and the quiet uninstall string.
  Each step is recorded in -Receipt (names, exit codes and durations only).
#>
param(
    [Parameter(Mandatory = $true)][string]$Candidate,
    [Parameter(Mandatory = $true)][string]$Previous,
    [Parameter(Mandatory = $true)][string]$CandidatePackage,
    [Parameter(Mandatory = $true)][string]$PreviousPackage,
    [Parameter(Mandatory = $true)][string]$PublicKey,
    [Parameter(Mandatory = $true)][string]$ForeignKey,
    [Parameter(Mandatory = $true)][string]$Wheels,
    [Parameter(Mandatory = $true)][string]$Setup,
    [Parameter(Mandatory = $true)][string]$Verifier,
    [Parameter(Mandatory = $true)][string]$Work,
    [Parameter(Mandatory = $true)][string]$Receipt,
    [ValidateSet('All', 'User', 'Machine')][string]$Part = 'All'
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8

$Scenario = Join-Path $PSScriptRoot 'scenario.py'
$PowerShell = "$PSHOME\powershell.exe"
$UserDir = Join-Path $env:LOCALAPPDATA 'Programs\PrivacyGuard'
$UserData = Join-Path $env:LOCALAPPDATA 'PrivacyGuard\data'
$UserKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\PrivacyGuard'
$MachineDir = Join-Path $env:ProgramFiles 'PrivacyGuard'
$MachineKey = 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\PrivacyGuard'
$ManagedPolicy = Join-Path $env:ProgramData 'PrivacyGuard\policy.json'
$CandidateVersion = (Get-Content -LiteralPath (Join-Path $Candidate 'src\privacyguard\__init__.py') -Raw) -replace '(?s).*__version__ = "([^"]+)".*', '$1'
$PreviousVersion = (Get-Content -LiteralPath (Join-Path $Previous 'src\privacyguard\__init__.py') -Raw) -replace '(?s).*__version__ = "([^"]+)".*', '$1'
$Results = New-Object System.Collections.ArrayList
New-Item -ItemType Directory -Path $Work -Force | Out-Null
$Logs = Join-Path $Work 'logs'
New-Item -ItemType Directory -Path $Logs -Force | Out-Null

function Assert-That([bool]$Condition, [string]$Name) {
    if (-not $Condition) { throw "CHECK_FAILED:$Name" }
}

function Invoke-Step([string]$Name, [scriptblock]$Body) {
    Write-Host "== $Name" -ForegroundColor Cyan
    $clock = [Diagnostics.Stopwatch]::StartNew()
    try {
        $detail = & $Body
        [void]$Results.Add([ordered]@{ step = $Name; ok = $true; seconds = [math]::Round($clock.Elapsed.TotalSeconds, 1)
                                       detail = if ($null -eq $detail) { '' } else { [string]($detail -join ' ') } })
    } catch {
        [void]$Results.Add([ordered]@{ step = $Name; ok = $false; seconds = [math]::Round($clock.Elapsed.TotalSeconds, 1)
                                       detail = [string]$_.Exception.Message })
        Save-Receipt
        throw
    }
}

function Save-Receipt {
    $document = [ordered]@{ candidate = $CandidateVersion; previous = $PreviousVersion; part = $Part
                            windows = [Environment]::OSVersion.VersionString; steps = $Results }
    [IO.File]::WriteAllText($Receipt, ($document | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding $false))
}

function Invoke-Native([scriptblock]$Block) {
    # Windows PowerShell 5.1 turns a native command's stderr into a terminating error under 'Stop'.
    $ErrorActionPreference = 'Continue'
    $null = & $Block
    return $LASTEXITCODE
}

function Invoke-Install([string]$Source, [hashtable]$Options, [string]$Log, [string]$WheelDir = $Wheels) {
    $arguments = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $Source 'installer\install.ps1'),
                   '-WheelDir', $WheelDir, '-NoLaunch')
    foreach ($key in $Options.Keys) {
        if ($Options[$key] -is [bool]) { $arguments += "-$key" } else { $arguments += @("-$key", $Options[$key]) }
    }
    return Invoke-Native { & $PowerShell @arguments *> (Join-Path $Logs $Log) }
}

function Start-Install([string]$Source, [string]$Log) {
    $arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $Source 'installer\install.ps1')`" -WheelDir `"$Wheels`" -NoLaunch"
    $process = Start-Process -FilePath $PowerShell -ArgumentList $arguments -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $Logs "$Log.out") -RedirectStandardError (Join-Path $Logs "$Log.err")
    $null = $process.Handle  # Keeps the exit code readable after the process ends.
    return $process
}

function Get-Version([string]$Dir) {
    $marker = Join-Path $Dir 'runtime\privacyguard-runtime.json'
    if (-not (Test-Path -LiteralPath $marker)) { return '' }
    return [string](Get-Content -LiteralPath $marker -Raw | ConvertFrom-Json).version
}

function Invoke-Scenario([string]$Dir, [string[]]$Arguments) {
    $ErrorActionPreference = 'Continue'
    $output = & (Join-Path $Dir 'runtime\python.exe') -I $Scenario @Arguments 2>&1
    $code = $LASTEXITCODE
    $line = [string]($output | Select-Object -Last 1)
    Write-Host $line
    return @{ code = $code; receipt = ($line | ConvertFrom-Json -ErrorAction SilentlyContinue) }
}

function Test-Doctor([string]$Dir) {
    return (Invoke-Native { & (Join-Path $Dir 'runtime\python.exe') -I -m privacyguard.doctor --quiet *> $null }) -eq 0
}

function Stop-Tree([int]$Id) {
    foreach ($child in @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$Id")) { Stop-Tree $child.ProcessId }
    Stop-Process -Id $Id -Force -ErrorAction SilentlyContinue
}

function Stop-PrivacyGuard([string]$Dir) {
    $paths = @('python.exe', 'pythonw.exe') | ForEach-Object { Join-Path $Dir "runtime\$_" }
    Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
        Where-Object { $_.ExecutablePath -in $paths } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Get-CimInstance Win32_Process -Filter "Name='msedge.exe'" |
        Where-Object { $_.CommandLine -like '*PrivacyGuard\window*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 2
    Remove-Item -LiteralPath (Join-Path $UserData 'instance.json') -Force -ErrorAction SilentlyContinue
}

function Get-DataDigest {
    $files = Get-ChildItem -LiteralPath $UserData -Recurse -File | Sort-Object FullName
    return ($files | ForEach-Object { "$($_.FullName.Substring($UserData.Length))=$((Get-FileHash -LiteralPath $_.FullName).Hash)" }) -join ';'
}

function Invoke-Api([string]$Method, [string]$Path) {
    $instance = Get-Content -LiteralPath (Join-Path $UserData 'instance.json') -Raw | ConvertFrom-Json
    return Invoke-RestMethod -Method $Method -Uri "http://127.0.0.1:$($instance.port)/api/$Path" `
        -Headers @{ 'X-PrivacyGuard-Token' = $instance.token }
}

function Wait-Until([scriptblock]$Condition, [int]$Seconds, [string]$Name) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        if (& $Condition) { return }
        Start-Sleep -Milliseconds 500
    }
    throw "TIMEOUT:$Name"
}

function Invoke-Update([string]$Package, [string]$Key = $PublicKey) {
    $ErrorActionPreference = 'Continue'
    $arguments = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $Candidate 'installer\update.ps1'),
                   '-PackageDir', $Package, '-TrustedPublicKey', $Key, '-VerifierPython', $Verifier,
                   '-WheelDir', $Wheels, '-AllowDevCertificate', '-NoLaunch')
    $output = & $PowerShell @arguments 2>&1 | Out-String
    return @{ code = $LASTEXITCODE; output = $output }
}

# ------------------------------------------------------------------------------------------------
# User part (ROADMAP 5): per-user scope without administrator involvement
# ------------------------------------------------------------------------------------------------
function Invoke-UserPart {
    $data = Join-Path $Work 'user-data'
    Invoke-Step "clean offline install of $PreviousVersion with shortcuts and Explorer entries" {
        Assert-That (-not (Test-Path -LiteralPath $UserDir) -and -not (Test-Path -LiteralPath $UserData)) 'host_clean'
        $code = Invoke-Install $Previous @{} 'install-previous.log'
        Assert-That ($code -eq 0 -and (Get-Version $UserDir) -eq $PreviousVersion) 'previous_installed'
        Assert-That ((Get-ItemPropertyValue -LiteralPath $UserKey -Name DisplayVersion) -eq $PreviousVersion) 'previous_registered'
        "exit $code"
    }
    Invoke-Step "representative data with $PreviousVersion (records, files, revoked, personal policy, settings)" {
        $result = Invoke-Scenario $UserDir @('create', '--dir', $data, '--policy')
        Assert-That ($result.code -eq 0) 'previous_data_created'
    }
    Invoke-Step 'interrupted upgrade keeps the previous version working' {
        $process = Start-Install $Candidate 'install-interrupted'
        $stage = Join-Path "$UserDir.setup" 'stage\runtime\Lib\site-packages'
        Wait-Until { (Test-Path -LiteralPath $stage) -and (Get-ChildItem -LiteralPath $stage | Select-Object -First 1) } 300 'stage'
        Start-Sleep -Seconds 3
        Stop-Tree $process.Id
        Start-Sleep -Seconds 2
        Assert-That (Test-Path -LiteralPath "$UserDir.setup") 'transaction_left'
        Assert-That ((Get-Version $UserDir) -eq $PreviousVersion -and (Test-Doctor $UserDir)) 'previous_still_ready'
        'killed during package installation'
    }
    Invoke-Step 'concurrent setup is refused (1618) while the upgrade recovers and completes' {
        $first = Start-Install $Candidate 'install-upgrade'
        # The leftover transaction is recovered under the setup mutex before the download step starts.
        Wait-Until { (Get-Content -LiteralPath (Join-Path $Logs 'install-upgrade.out') -Raw -ErrorAction SilentlyContinue) -match 'Python 3\.12' } 120 'upgrade_started'
        $second = Invoke-Install $Candidate @{} 'install-concurrent.log'
        $first.WaitForExit()
        Assert-That ($second -eq 1618) "concurrent_exit_$second"
        Assert-That ($first.ExitCode -eq 0 -and (Get-Version $UserDir) -eq $CandidateVersion) "upgrade_exit_$($first.ExitCode)"
        Assert-That (-not (Test-Path -LiteralPath "$UserDir.setup")) 'transaction_cleared'
        Assert-That ((Get-ItemPropertyValue -LiteralPath $UserKey -Name DisplayVersion) -eq $CandidateVersion) 'candidate_registered'
        "concurrent $second, upgrade $($first.ExitCode)"
    }
    Invoke-Step "history, Vault records, restoration, settings and personal policy kept by $CandidateVersion" {
        $result = Invoke-Scenario $UserDir @('verify', '--dir', $data, '--version', $CandidateVersion)
        Assert-That ($result.code -eq 0) 'upgrade_data_verified'
        "unconfirmed legacy text: $($result.receipt.unconfirmed_text)"
    }
    Invoke-Step 'failed update (incomplete offline packages) keeps the installed version' {
        $broken = Join-Path $Work 'wheels-broken'
        Copy-Item -LiteralPath $Wheels -Destination $broken -Recurse
        Get-ChildItem -LiteralPath $broken -Filter 'onnxruntime-*.whl' | Remove-Item -Force
        $before = Get-DataDigest
        $code = Invoke-Install $Candidate @{} 'install-failed.log' $broken
        Assert-That ($code -eq 1) "failed_update_exit_$code"
        $log = Get-Content -LiteralPath (Join-Path $Logs 'install-failed.log') -Raw
        Assert-That ($log -match 'Не удалось установить компоненты') 'failed_update_plain_message'
        Assert-That ((Get-Version $UserDir) -eq $CandidateVersion -and (Test-Doctor $UserDir)) 'installed_still_ready'
        Assert-That (-not (Test-Path -LiteralPath "$UserDir.setup") -and (Get-DataDigest) -eq $before) 'nothing_left_or_changed'
        "exit $code"
    }
    Invoke-Step 'repeated installation of the same version repairs in place' {
        $code = Invoke-Install $Candidate @{} 'install-repair.log'
        Assert-That ($code -eq 0 -and (Test-Doctor $UserDir)) "repair_exit_$code"
        $result = Invoke-Scenario $UserDir @('verify', '--dir', $data, '--version', $CandidateVersion)
        Assert-That ($result.code -eq 0) 'repair_data_verified'
    }
    Invoke-Step 'verified archive updater refuses tampered, untrusted, same-version and older packages' {
        $tampered = Join-Path $Work 'package-tampered'
        Copy-Item -LiteralPath $CandidatePackage -Destination $tampered -Recurse
        $archive = Get-ChildItem -LiteralPath $tampered -Filter 'PrivacyGuard-*-win64.zip' | Select-Object -First 1
        $bytes = [IO.File]::ReadAllBytes($archive.FullName)
        $bytes[[int]($bytes.Length / 2)] = $bytes[[int]($bytes.Length / 2)] -bxor 0xFF
        [IO.File]::WriteAllBytes($archive.FullName, $bytes)
        $cases = @(
            @($tampered, $PublicKey, 'PACKAGE_VERIFICATION_FAILED', 'tampered'),
            @($CandidatePackage, $ForeignKey, 'PACKAGE_VERIFICATION_FAILED', 'untrusted_key'),
            @($CandidatePackage, $PublicKey, 'DOWNGRADE_REJECTED', 'same_version'),
            @($PreviousPackage, $PublicKey, 'DOWNGRADE_REJECTED', 'older_version')
        )
        $before = Get-DataDigest
        foreach ($case in $cases) {
            $result = Invoke-Update $case[0] $case[1]
            Assert-That ($result.code -ne 0 -and $result.output -match $case[2]) "updater_$($case[3])"
        }
        Assert-That ((Get-Version $UserDir) -eq $CandidateVersion -and (Test-Doctor $UserDir)) 'updater_left_install_intact'
        Assert-That ((Get-DataDigest) -eq $before) 'updater_left_data_intact'
        'tampered, untrusted key, equal and older versions refused'
    }
    Invoke-Step "rollback to $PreviousVersion with -AllowDowngrade" {
        $code = Invoke-Install $Previous @{ AllowDowngrade = $true } 'install-rollback.log'
        Assert-That ($code -eq 0 -and (Get-Version $UserDir) -eq $PreviousVersion) "rollback_exit_$code"
        $result = Invoke-Scenario $UserDir @('verify', '--dir', $data, '--version', $PreviousVersion, '--previous')
        # Known limit of releases up to 1.22.0: their Vault check refuses records of a later detection
        # policy, so after the newer version protected a document the rolled-back one cannot open the Vault.
        Assert-That ($result.code -ne 0 -and $result.receipt.code -eq 'VAULT_INTEGRITY') 'rollback_old_vault_limit'
        "older release refuses the Vault: $($result.receipt.code)"
    }
    Invoke-Step 'forward update through the verified archive updater restores every record' {
        $result = Invoke-Update $CandidatePackage
        Assert-That ($result.code -eq 0 -and (Get-Version $UserDir) -eq $CandidateVersion) "update_exit_$($result.code)"
        $check = Invoke-Scenario $UserDir @('verify', '--dir', $data, '--version', $CandidateVersion)
        Assert-That ($check.code -eq 0) 'forward_data_verified'
        Assert-That ((Get-ItemPropertyValue -LiteralPath $UserKey -Name DisplayVersion) -eq $CandidateVersion) 'forward_registered'
    }
    Invoke-Step 'shortcuts, uninstall entry, Explorer verbs and Send To point at the installed program' {
        $launcher = Join-Path $UserDir 'runtime\pythonw.exe'
        $shell = New-Object -ComObject WScript.Shell
        foreach ($folder in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
            $link = $shell.CreateShortcut((Join-Path $folder 'PrivacyGuard.lnk'))
            Assert-That ($link.TargetPath -eq $launcher -and $link.Arguments -eq '-I -m privacyguard.app') "shortcut_$folder"
        }
        $sendTo = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('SendTo')) 'PrivacyGuard.lnk'))
        Assert-That ($sendTo.TargetPath -eq $launcher -and $sendTo.Arguments -eq '-I -m privacyguard.app --intake protect') 'send_to'
        $verbs = 0
        foreach ($extension in @('.pdf', '.docx', '.xlsx', '.pptx', '.csv', '.txt')) {
            foreach ($verb in @('Protect', 'Inspect', 'Restore')) {
                $key = "HKCU:\Software\Classes\SystemFileAssociations\$extension\shell\PrivacyGuard.$verb\command"
                if ($verb -eq 'Restore' -and $extension -eq '.pdf') { Assert-That (-not (Test-Path $key)) 'no_pdf_restore'; continue }
                $command = Get-ItemPropertyValue -LiteralPath $key -Name '(default)'
                Assert-That ($command -eq "`"$launcher`" -I -m privacyguard.app --intake $($verb.ToLower()) `"%1`"") "verb_$extension$verb"
                $verbs++
            }
        }
        foreach ($verb in @('Protect', 'Inspect')) {
            Assert-That (Test-Path "HKCU:\Software\Classes\Directory\shell\PrivacyGuard.$verb\command") "folder_$verb"
        }
        $quiet = Get-ItemPropertyValue -LiteralPath $UserKey -Name QuietUninstallString
        Assert-That ((Get-ItemPropertyValue -LiteralPath $UserKey -Name InstallLocation) -eq $UserDir -and $quiet) 'uninstall_entry'
        "$verbs file verbs, 2 folder verbs"
    }
    Invoke-Step 'first launch by the desktop shortcut opens the Edge app window on the loopback server' {
        $shell = New-Object -ComObject WScript.Shell
        $link = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'PrivacyGuard.lnk'))
        Start-Process -FilePath $link.TargetPath -ArgumentList $link.Arguments -WorkingDirectory $link.WorkingDirectory
        Wait-Until { Test-Path -LiteralPath (Join-Path $UserData 'instance.json') } 120 'window_started'
        $port = (Get-Content -LiteralPath (Join-Path $UserData 'instance.json') -Raw | ConvertFrom-Json).port
        Wait-Until { @(Get-CimInstance Win32_Process -Filter "Name='msedge.exe'" |
            Where-Object { $_.CommandLine -like "*--app=http://127.0.0.1:$port/*" }).Count -ge 1 } 60 'edge_app_window'
        $status = Invoke-Api GET 'status'
        Assert-That ($null -ne $status) 'window_status'
        Stop-PrivacyGuard $UserDir
        "Edge --app window on port $port"
    }
    Invoke-Step 'Explorer verb, Send To and a second launch hand files to the one running program' {
        $files = Join-Path $Work 'intake'
        New-Item -ItemType Directory -Path $files -Force | Out-Null
        foreach ($name in @('first.txt', 'second.csv', 'third.txt')) {
            [IO.File]::WriteAllText((Join-Path $files $name), "Менеджер: Айгерим Сапарова`r`n", (New-Object Text.UTF8Encoding $false))
        }
        # A window that does not open the handed files itself, so the queue stays observable.
        $launcher = Join-Path $UserDir 'runtime\pythonw.exe'
        $owner = Start-Process -PassThru -FilePath $launcher -ArgumentList '-I -m privacyguard.app --no-window' -WorkingDirectory (Join-Path $UserDir 'runtime')
        Wait-Until { Test-Path -LiteralPath (Join-Path $UserData 'instance.json') } 120 'server_started'
        # Explorer runs the registered command once per file.
        $command = Get-ItemPropertyValue -LiteralPath 'HKCU:\Software\Classes\SystemFileAssociations\.txt\shell\PrivacyGuard.Protect\command' -Name '(default)'
        $executable, $rest = $command -split '" ', 2
        Start-Process -FilePath $executable.TrimStart('"') -ArgumentList $rest.Replace('%1', (Join-Path $files 'first.txt')) -Wait
        # Send To passes every selected file to one launch of its shortcut.
        $sendTo = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('SendTo')) 'PrivacyGuard.lnk'))
        Start-Process -FilePath $sendTo.TargetPath -WorkingDirectory $sendTo.WorkingDirectory -Wait `
            -ArgumentList "$($sendTo.Arguments) `"$(Join-Path $files 'second.csv')`" `"$(Join-Path $files 'third.txt')`""
        $expected = 2
        $invoked = 'not available in this session'
        try {
            (New-Object -ComObject Shell.Application).Namespace($files).ParseName('third.txt').InvokeVerb('PrivacyGuard.Inspect')
            $expected = 3
            $invoked = 'invoked'
        } catch { }
        Wait-Until { @((Invoke-Api GET 'intake').entries).Count -ge $expected } 60 'intake_entries'
        # InvokeVerb returns asynchronously. The sender can still be unwinding after the POST.
        # Require convergence to the original PID, then check the exact queue after all senders exit.
        Wait-Until {
            $servers = @(Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
                Where-Object { $_.ExecutablePath -eq $launcher -and $_.CommandLine -like '*privacyguard.app*' })
            $servers.Count -eq 1 -and $servers[0].ProcessId -eq $owner.Id
        } 30 'single_instance'
        $instance = Get-Content -LiteralPath (Join-Path $UserData 'instance.json') -Raw | ConvertFrom-Json
        Assert-That ($instance.pid -eq $owner.Id -and -not $owner.HasExited) 'original_server'
        $entries = @((Invoke-Api GET 'intake').entries)
        Assert-That ($entries.Count -eq $expected) 'exact_intake_count'
        Assert-That (@($entries | Where-Object { $_.mode -eq 'inspect' }).Count -eq ($expected - 2)) 'inspect_count'
        Assert-That ((@($entries | Where-Object { $_.kind -eq 'batch' }).Count -ge 1) -and
                     (@($entries | Where-Object { $_.kind -eq 'single' }).Count -ge 1)) 'intake_kinds'
        Stop-PrivacyGuard $UserDir
        "intake entries $($entries.Count), Shell.Application InvokeVerb: $invoked"
    }
    Invoke-Step 'offline operation: outbound traffic of the program blocked by Windows Firewall' {
        $profiles = Get-NetFirewallProfile | Select-Object Name, Enabled
        Set-NetFirewallProfile -All -Enabled True
        $rules = foreach ($exe in @('python.exe', 'pythonw.exe')) {
            New-NetFirewallRule -DisplayName "PrivacyGuard qualification offline $exe" -Direction Outbound -Action Block `
                -Program (Join-Path $UserDir "runtime\$exe")
        }
        try {
            $result = Invoke-Scenario $UserDir @('smoke', '--dir', (Join-Path $Work 'offline'))
            Assert-That ($result.code -eq 0) 'offline_smoke'
        } finally {
            $rules | Remove-NetFirewallRule
            foreach ($item in $profiles) { Set-NetFirewallProfile -Name $item.Name -Enabled $item.Enabled }
        }
        "self-check and TXT, CSV, DOCX round trips with outbound blocked"
    }
    Invoke-Step 'folder command on a disk that fills up: finished copies stay, the repeated command completes' {
        $disk = Join-Path $Work 'folder.vhdx'
        $script = Join-Path $Work 'diskpart.txt'
        $letter = [char[]]'RSTUVWXY' | Where-Object { -not (Test-Path -LiteralPath "${_}:\") } | Select-Object -First 1
        [IO.File]::WriteAllLines($script, @("create vdisk file=`"$disk`" maximum=900 type=expandable", "select vdisk file=`"$disk`"",
            'attach vdisk', 'create partition primary', 'format fs=ntfs quick label=PGQA', "assign letter=$letter"))
        $code = Invoke-Native { & diskpart.exe /s $script *> (Join-Path $Logs 'diskpart.log') }
        Assert-That ($code -eq 0) "volume_$code"
        try {
            $result = Invoke-Scenario $UserDir @('folder-storage', '--dir', "${letter}:\lab")
            Assert-That ($result.code -eq 0) 'folder_storage'
            $result.receipt | ConvertTo-Json -Depth 5 -Compress
        } finally {
            [IO.File]::WriteAllLines($script, @("select vdisk file=`"$disk`"", 'detach vdisk'))
            $null = Invoke-Native { & diskpart.exe /s $script *> (Join-Path $Logs 'diskpart-detach.log') }
        }
    }
    Invoke-Step 'quiet uninstall keeps data; reinstall restores it; uninstall -RemoveData deletes it' {
        $marker = Get-Content -LiteralPath (Join-Path $UserDir 'runtime\privacyguard-runtime.json') -Raw | ConvertFrom-Json
        $profileKey = "HKCU:\Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppContainer\Mappings\$($marker.container)"
        Assert-That (Test-Path -LiteralPath $profileKey) 'appcontainer_profile'
        $before = Get-DataDigest
        $quiet = Get-ItemPropertyValue -LiteralPath $UserKey -Name QuietUninstallString
        Assert-That ($quiet -match '^"([^"]+)" (.+)$') 'quiet_string'
        $exe, $rest = $Matches[1], ($Matches[2] -split ' ')
        $code = Invoke-Native { & $exe $rest *> (Join-Path $Logs 'uninstall-keep.log') }
        Assert-That ($code -eq 0) "keep_exit_$code"
        $links = @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('SendTo')) |
            ForEach-Object { Join-Path $_ 'PrivacyGuard.lnk' }
        Assert-That (-not (Test-Path -LiteralPath $UserDir) -and -not (Test-Path -LiteralPath $UserKey)) 'program_removed'
        Assert-That (-not ($links | Where-Object { Test-Path -LiteralPath $_ })) 'links_removed'
        Assert-That (-not (Test-Path 'HKCU:\Software\Classes\SystemFileAssociations\.txt\shell\PrivacyGuard.Protect')) 'verbs_removed'
        Assert-That (-not (Test-Path -LiteralPath $profileKey)) 'appcontainer_removed'
        Assert-That ((Get-DataDigest) -eq $before) 'data_kept_byte_for_byte'
        $code = Invoke-Install $Candidate @{} 'install-reinstall.log'
        Assert-That ($code -eq 0) "reinstall_exit_$code"
        $result = Invoke-Scenario $UserDir @('verify', '--dir', $data, '--version', $CandidateVersion)
        Assert-That ($result.code -eq 0) 'reinstall_data_verified'
        $code = Invoke-Native { & $PowerShell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $UserDir 'uninstall.ps1') -RemoveData *> (Join-Path $Logs 'uninstall-remove.log') }
        Assert-That ($code -eq 0) "remove_exit_$code"
        Assert-That (-not (Test-Path -LiteralPath (Split-Path -Parent $UserData)) -and -not (Test-Path -LiteralPath $UserDir)) 'data_removed'
        Assert-That (-not (Test-Path -LiteralPath $UserKey) -and -not (Test-Path -LiteralPath $profileKey)) 'registration_removed'
        'kept, reinstalled and verified, removed'
    }
}

# ------------------------------------------------------------------------------------------------
# Machine part (ROADMAP 9): administrator deployment and a standard employee account
# ------------------------------------------------------------------------------------------------
$Shared = Join-Path $env:SystemDrive 'PGQA'
$Employee = 'pgqa-employee'

function New-Employee {
    $alphabet = [char[]]'abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'
    $random = New-Object byte[] 24
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($random)
    $secret = 'Qa1!' + (-join ($random | ForEach-Object { $alphabet[$_ % $alphabet.Length] }))
    $secure = ConvertTo-SecureString $secret -AsPlainText -Force
    New-LocalUser -Name $Employee -Password $secure -PasswordNeverExpires -AccountNeverExpires | Out-Null
    try { Add-LocalGroupMember -SID 'S-1-5-32-545' -Member $Employee } catch { }  # Usually a member already.
    $script:EmployeeCredential = New-Object Management.Automation.PSCredential ($Employee, $secure)
    $sid = (Get-LocalUser -Name $Employee).SID.Value
    # An employee signs in interactively; the server image grants that right to administrators only.
    $inf = Join-Path $Work 'rights.inf'
    $null = Invoke-Native { secedit /export /cfg $inf /areas USER_RIGHTS }
    $lines = @(Get-Content -LiteralPath $inf)
    if ($lines -match '^SeInteractiveLogonRight') {
        $lines = $lines | ForEach-Object { if ($_ -match '^SeInteractiveLogonRight\s*=') { "$_,*$sid" } else { $_ } }
    } else {
        $lines = $lines -replace '^\[Privilege Rights\]$', "[Privilege Rights]`r`nSeInteractiveLogonRight = *$sid"
    }
    Set-Content -LiteralPath $inf -Value $lines -Encoding Unicode
    $code = Invoke-Native { secedit /configure /db (Join-Path $Work 'rights.sdb') /cfg $inf /areas USER_RIGHTS }
    Assert-That ($code -eq 0) "interactive_logon_right_$code"
    New-Item -ItemType Directory -Path $Shared -Force | Out-Null
    Copy-Item -LiteralPath $Scenario -Destination $Shared -Force
    $null = Invoke-Native { & icacls.exe $Shared /grant "*${sid}:(OI)(CI)M" /Q }
    return $sid
}

function Invoke-AsEmployee([string]$Expect, [string]$Name) {
    # A secondary logon with the employee's profile in this desktop session, as when the employee
    # starts PrivacyGuard after signing in.
    $out = Join-Path $Shared $Name
    $runner = Join-Path $Shared "$Name.cmd"
    Copy-Item -LiteralPath $Expect -Destination (Join-Path $Shared "$Name.json") -Force
    [IO.File]::WriteAllText($runner, "@`"$MachineDir\runtime\python.exe`" -I `"$Shared\scenario.py`" employee --dir `"$out`" --expect `"$Shared\$Name.json`" > `"$Shared\$Name.log`" 2>&1`r`n@exit /b %ERRORLEVEL%`r`n")
    $process = Start-Process -FilePath "$env:SystemRoot\System32\cmd.exe" -ArgumentList "/c `"$runner`"" `
        -Credential $script:EmployeeCredential -LoadUserProfile -WorkingDirectory $Shared -WindowStyle Hidden -PassThru
    $null = $process.Handle
    Assert-That ($process.WaitForExit(900000)) "employee_${Name}_timeout"
    $code = $process.ExitCode
    $log = Join-Path $Shared "$Name.log"
    if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log | Select-Object -Last 3 | Write-Host }
    $receipt = Join-Path $out 'receipt-employee.json'
    Assert-That ((Test-Path -LiteralPath $receipt) -and $code -eq 0) "employee_${Name}_exit_$code"
    return (Get-Content -LiteralPath $receipt -Raw | ConvertFrom-Json)
}

function Test-ProtectedAcl([string]$Path) {
    # No standard-user principal may write, delete or change permissions.
    $weak = 'Write|Modify|FullControl|Delete|ChangePermissions|TakeOwnership|CreateFiles|AppendData'
    $users = @('S-1-5-32-545', 'S-1-5-11', 'S-1-1-0', 'S-1-5-4')
    foreach ($rule in (Get-Acl -LiteralPath $Path).Access) {
        $sid = try { $rule.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value } catch { '' }
        if ($rule.AccessControlType -eq 'Allow' -and $sid -in $users -and [string]$rule.FileSystemRights -match $weak) { return $false }
    }
    return $true
}

function Invoke-MachinePart {
    $policies = Join-Path $Work 'policies'
    Invoke-Step 'fictional organization policies (dictionary digests only)' {
        # Written by the older release: a policy is valid for the version that wrote it and later ones.
        $env:PYTHONPATH = Join-Path $Previous 'src'
        $code = Invoke-Native { & $Verifier $Scenario policies --dir $policies }
        Remove-Item Env:PYTHONPATH
        Assert-That ($code -eq 0) 'policies_written'
        Assert-That (-not (Select-String -LiteralPath (Join-Path $policies 'policy-v1.json') -Pattern 'Северный' -SimpleMatch -Quiet)) 'no_plain_terms'
    }
    # Releases before 1.22.1 cannot install a managed policy (icacls refused their combined /grant and
    # /setowner call), so the previous release is deployed for the machine without one.
    Invoke-Step "machine-scope install of $PreviousVersion" {
        $code = Invoke-Install $Previous @{ Scope = 'Machine' } 'machine-previous.log'
        Assert-That ($code -eq 0 -and (Get-Version $MachineDir) -eq $PreviousVersion) "machine_previous_exit_$code"
        Assert-That ((Get-ItemPropertyValue -LiteralPath $MachineKey -Name DisplayVersion) -eq $PreviousVersion) 'machine_registered'
    }
    Invoke-Step "machine-scope upgrade to $CandidateVersion with the managed policy; detection rule" {
        $code = Invoke-Install $Candidate @{ Scope = 'Machine'; PolicyFile = (Join-Path $policies 'policy-v1.json') } 'machine-upgrade.log'
        if ($code -ne 0 -and (Test-Path -LiteralPath $ManagedPolicy)) {
            # Content-free evidence: owners and write rights along the managed policy path.
            $env:PYTHONPATH = Join-Path $Candidate 'src'
            $null = Invoke-Native { & $Verifier $Scenario trust --dir (Join-Path $Work 'trust') --expect $ManagedPolicy *> (Join-Path $Logs 'policy-trust.log') }
            Remove-Item Env:PYTHONPATH
        }
        Assert-That ($code -eq 0 -and (Get-Version $MachineDir) -eq $CandidateVersion) "machine_upgrade_exit_$code"
        $detect = Join-Path $Candidate 'installer\detect.ps1'
        $line = & $PowerShell -NoProfile -ExecutionPolicy Bypass -File $detect -Scope Machine -MinimumVersion $CandidateVersion
        Assert-That ($LASTEXITCODE -eq 0 -and $line -eq "PrivacyGuard $CandidateVersion (Machine)") 'detect_installed'
        & $PowerShell -NoProfile -ExecutionPolicy Bypass -File $detect -Scope Machine -MinimumVersion '99.0.0' | Out-Null
        Assert-That ($LASTEXITCODE -eq 1) 'detect_newer_required'
        & $PowerShell -NoProfile -ExecutionPolicy Bypass -File $detect -Scope User | Out-Null
        Assert-That ($LASTEXITCODE -eq 1) 'detect_user_scope_absent'
        foreach ($folder in @([Environment]::GetFolderPath('CommonDesktopDirectory'), [Environment]::GetFolderPath('CommonPrograms'))) {
            Assert-That (Test-Path -LiteralPath (Join-Path $folder 'PrivacyGuard.lnk')) "common_shortcut_$folder"
        }
        Assert-That (Test-Path 'HKLM:\Software\Classes\SystemFileAssociations\.docx\shell\PrivacyGuard.Protect\command') 'machine_verbs'
        $quiet = Get-ItemPropertyValue -LiteralPath $MachineKey -Name QuietUninstallString
        Assert-That ($quiet -match '-EncodedCommand (\S+)$') 'quiet_encoded'
        $command = [Text.Encoding]::Unicode.GetString([Convert]::FromBase64String($Matches[1]))
        Assert-That ($command -match '-Scope Machine -KeepData;') 'quiet_keeps_data'
        $line
    }
    Invoke-Step 'program folder and managed policy are changeable by administrators only' {
        foreach ($path in @($MachineDir, (Join-Path $MachineDir 'runtime\Lib\site-packages\privacyguard'),
                            (Split-Path -Parent $ManagedPolicy), $ManagedPolicy)) {
            Assert-That (Test-ProtectedAcl $path) "acl_$path"
        }
        $owner = (Get-Acl -LiteralPath (Split-Path -Parent $ManagedPolicy)).Owner
        Assert-That ($owner -match 'Administrators') "policy_owner_$owner"
        $code = Invoke-Native { & (Join-Path $MachineDir 'runtime\python.exe') -I -m privacyguard.admin show-policy *> (Join-Path $Logs 'show-policy.log') }
        Assert-That ($code -eq 0) 'show_policy'
    }
    Invoke-Step 'standard employee: managed policy enforced, personal policy ignored, changes refused' {
        $script:sid = New-Employee
        $receipt = Invoke-AsEmployee (Join-Path $policies 'expect-v1.json') 'employee-v1'
        "mandatory: $($receipt.keep_mandatory), uninstall: $($receipt.uninstall_exit)"
    }
    Invoke-Step 'policy replaced by install-policy and by the UAC helper of the window' {
        $python = Join-Path $MachineDir 'runtime\python.exe'
        $code = Invoke-Native { & $python -I -m privacyguard.admin install-policy --file (Join-Path $policies 'policy-v2.json') *> (Join-Path $Logs 'install-policy.log') }
        Assert-That ($code -eq 0) 'install_policy'
        $receipt = Invoke-AsEmployee (Join-Path $policies 'expect-v2.json') 'employee-v2'
        Assert-That ($receipt.restore -eq 'RESTORE_FORBIDDEN') 'restore_forbidden'
        $code = Invoke-Native { & $python -I $Scenario install-elevated --dir (Join-Path $Work 'elevated') --expect (Join-Path $policies 'policy-v1.json') *> (Join-Path $Logs 'install-elevated.log') }
        Assert-That ($code -eq 0) 'install_elevated'
        $receipt = Invoke-AsEmployee (Join-Path $policies 'expect-v1.json') 'employee-v1-again'
        "v2 restore: RESTORE_FORBIDDEN; v1 again through the UAC helper"
    }
    Invoke-Step 'untrusted managed policy locations stop analysis (fail closed)' {
        & icacls.exe $ManagedPolicy /grant '*S-1-5-32-545:(M)' /Q | Out-Null
        $receipt = Invoke-AsEmployee (Join-Path $policies 'expect-untrusted.json') 'employee-weak-acl'
        $code = Invoke-Native { & (Join-Path $MachineDir 'runtime\python.exe') -I -m privacyguard.admin install-policy --file (Join-Path $policies 'policy-v1.json') *> $null }
        Assert-That ($code -eq 0 -and (Test-ProtectedAcl $ManagedPolicy)) 'acl_restored'
        $public = Join-Path $env:PUBLIC 'pgqa-policy.json'
        Copy-Item -LiteralPath (Join-Path $policies 'policy-v1.json') -Destination $public -Force
        New-Item -Path 'HKLM:\SOFTWARE\Policies\PrivacyGuard' -Force | Out-Null
        Set-ItemProperty -Path 'HKLM:\SOFTWARE\Policies\PrivacyGuard' -Name PolicyFile -Value $public
        try {
            $receipt = Invoke-AsEmployee (Join-Path $policies 'expect-untrusted.json') 'employee-registry-path'
        } finally {
            Remove-Item -Path 'HKLM:\SOFTWARE\Policies\PrivacyGuard' -Recurse -Force
            Remove-Item -LiteralPath $public -Force
        }
        $receipt = Invoke-AsEmployee (Join-Path $policies 'expect-v1.json') 'employee-trusted-again'
        'writable policy file and registry path to a public folder refused'
    }
    Invoke-Step 'content-free administrator diagnostics' {
        $report = Join-Path $Work 'diagnostics.json'
        $code = Invoke-Native { & (Join-Path $MachineDir 'runtime\python.exe') -I -m privacyguard.admin diagnostics --output $report *> $null }
        Assert-That ($code -eq 0) 'diagnostics_exit'
        $text = Get-Content -LiteralPath $report -Raw
        $data = $text | ConvertFrom-Json
        Assert-That ($data.policy.id -eq 'pgqa' -and $data.version -eq $CandidateVersion) 'diagnostics_policy'
        Assert-That (-not ($text -match 'Сапарова|Айгерим|Северный|pgqa-employee')) 'diagnostics_no_content'
    }
    Invoke-Step 'Setup refuses unsigned or malformed deployment commands before any change' {
        $policy = Join-Path $policies 'policy-v1.json'
        foreach ($case in @(@(@('--machine', '--policy', $policy, '--no-launch'), 1), @(@('--policy', $policy), 2),
                            @(@('--machine', '--unknown'), 2), @(@('--verify'), 1))) {
            $process = Start-Process -FilePath $Setup -ArgumentList $case[0] -PassThru -WindowStyle Hidden
            $null = $process.Handle
            $process.WaitForExit()
            Assert-That ($process.ExitCode -eq $case[1]) "setup_$($case[0] -join '_')_$($process.ExitCode)"
        }
        Assert-That ((Get-Version $MachineDir) -eq $CandidateVersion) 'setup_changed_nothing'
    }
    Invoke-Step "machine rollback to $PreviousVersion and forward again" {
        $code = Invoke-Install $Previous @{ Scope = 'Machine'; AllowDowngrade = $true } 'machine-rollback.log'
        Assert-That ($code -eq 0 -and (Get-Version $MachineDir) -eq $PreviousVersion) "machine_rollback_exit_$code"
        $code = Invoke-Native { & (Join-Path $MachineDir 'runtime\python.exe') -I -m privacyguard.admin show-policy *> $null }
        Assert-That ($code -eq 0) 'rollback_policy_trusted'
        $code = Invoke-Install $Candidate @{ Scope = 'Machine' } 'machine-forward.log'
        Assert-That ($code -eq 0 -and (Get-Version $MachineDir) -eq $CandidateVersion) "machine_forward_exit_$code"
        $receipt = Invoke-AsEmployee (Join-Path $policies 'expect-v1.json') 'employee-after-rollback'
        'policy and employee data usable after rollback and update'
    }
    Invoke-Step 'quiet uninstall string removes the machine installation and keeps every data folder' {
        $quiet = Get-ItemPropertyValue -LiteralPath $MachineKey -Name QuietUninstallString
        Assert-That ($quiet -match '^"([^"]+)" (.+)$') 'quiet_string'
        $exe, $rest = $Matches[1], ($Matches[2] -split ' ')
        $code = Invoke-Native { & $exe $rest *> (Join-Path $Logs 'machine-uninstall.log') }
        Assert-That ($code -eq 0) "machine_uninstall_exit_$code"
        Assert-That (-not (Test-Path -LiteralPath $MachineDir) -and -not (Test-Path -LiteralPath $MachineKey)) 'machine_removed'
        Assert-That (-not (Test-Path 'HKLM:\Software\Classes\SystemFileAssociations\.docx\shell\PrivacyGuard.Protect')) 'machine_verbs_removed'
        foreach ($folder in @([Environment]::GetFolderPath('CommonDesktopDirectory'), [Environment]::GetFolderPath('CommonPrograms'))) {
            Assert-That (-not (Test-Path -LiteralPath (Join-Path $folder 'PrivacyGuard.lnk'))) "common_shortcut_removed_$folder"
        }
        $employeeData = Join-Path (Get-CimInstance Win32_UserProfile | Where-Object SID -eq $script:sid).LocalPath 'AppData\Local\PrivacyGuard\data\history.db'
        Assert-That (Test-Path -LiteralPath $employeeData) 'employee_data_kept'
        $kept = Test-Path -LiteralPath $ManagedPolicy
        "managed policy left in ProgramData: $kept"
    }
}

try {
    if ($Part -in @('All', 'User')) { Invoke-UserPart }
    if ($Part -in @('All', 'Machine')) { Invoke-MachinePart }
} finally {
    Save-Receipt
    if (Get-LocalUser -Name $Employee -ErrorAction SilentlyContinue) { Remove-LocalUser -Name $Employee }
}
$failed = @($Results | Where-Object { -not $_.ok }).Count
Write-Host "Steps: $($Results.Count), failed: $failed"
exit [int]($failed -gt 0)
