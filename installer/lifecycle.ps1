# Shared by the installer and uninstaller. Keep transaction files beside the program.
$RegistrationKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\PrivacyGuard'
$DefaultInstallDir = Join-Path $env:LOCALAPPDATA 'Programs\PrivacyGuard'
$PrivateDataDir = Join-Path $env:LOCALAPPDATA 'PrivacyGuard'

function Assert-LocalPath([string]$Path) {
    if ($Path -notmatch '^[a-zA-Z]:\\[^:]+$') { throw 'INVALID_INSTALL_PATH' }
    for ($part = $Path; $part; $part = Split-Path -Parent $part) {
        $item = Get-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue
        if ($item -and (-not $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint))) {
            throw 'INVALID_INSTALL_PATH'
        }
    }
}

function Resolve-InstallPath([string]$Path) {
    $resolved = [IO.Path]::GetFullPath($Path).TrimEnd('\')
    $comparison = [StringComparison]::OrdinalIgnoreCase
    if ("$resolved\".StartsWith("$PrivateDataDir\", $comparison) -or
        "$PrivateDataDir\".StartsWith("$resolved\", $comparison)) { throw 'INSTALL_PATH_OVERLAPS_DATA' }
    Assert-LocalPath $resolved
    return $resolved
}

function Enter-Lifecycle {
    # The Windows profile, registration and shortcuts are shared by this user's installs.
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $mutex = [Threading.Mutex]::new($false, "Global\PrivacyGuard.Setup.$sid")
    try {
        try { $acquired = $mutex.WaitOne(0) } catch [Threading.AbandonedMutexException] { $acquired = $true }
        if (-not $acquired) { throw 'LIFECYCLE_BUSY' }
        return $mutex
    } catch {
        $mutex.Dispose()
        throw
    }
}

function Get-InstalledMetadata([string]$Path) {
    $runtime = Join-Path $Path 'runtime'
    Assert-LocalPath $runtime
    $marker = Get-Item -LiteralPath (Join-Path $runtime 'privacyguard-runtime.json') -Force -ErrorAction SilentlyContinue
    if (-not $marker) { return }
    if ($marker.PSIsContainer -or ($marker.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'INVALID_RUNTIME_MARKER' }
    $meta = Get-Content -LiteralPath $marker.FullName -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($meta.sandbox -ne 'appcontainer' -or $meta.granted -ne $true -or
        $meta.container -notmatch '^S-1-15-2(-\d+){7}$' -or $meta.version -notmatch '^\d+\.\d+\.\d+$') {
        throw 'INVALID_RUNTIME_MARKER'
    }
    return $meta
}

function Get-InstalledVersion([string]$Path) {
    $metadata = Get-InstalledMetadata $Path
    if ($metadata) { return [version]$metadata.version }
}

function Test-PrivacyGuardRunning([string]$Path) {
    $executables = @('python.exe', 'pythonw.exe') | ForEach-Object { Join-Path $Path "runtime\$_" }
    return [bool](Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
        Where-Object { $_.ExecutablePath -in $executables } | Select-Object -First 1)
}

function Repair-InstallTransaction([string]$Path) {
    $transaction = "$Path.setup"
    Assert-LocalPath $transaction
    if (-not (Test-Path -LiteralPath $transaction)) { return }
    $owner = Join-Path $transaction 'privacyguard.transaction'
    if (-not (Test-Path -LiteralPath $owner -PathType Leaf)) {
        # A termination between directory creation and the marker can only leave it empty.
        [IO.Directory]::Delete($transaction)
        return
    }
    if (((Get-Item -LiteralPath $owner -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        [IO.File]::ReadAllText($owner) -ne $Path) { throw 'INVALID_INSTALL_TRANSACTION' }
    $previous = Join-Path $transaction 'previous'
    $rejected = Join-Path $transaction 'rejected'
    foreach ($folder in @($previous, $rejected, (Join-Path $transaction 'stage'), (Join-Path $transaction 'downloads'))) {
        Assert-LocalPath $folder
    }
    $candidateFile = Join-Path $transaction 'candidate'
    $committed = Test-Path -LiteralPath (Join-Path $transaction 'committed') -PathType Leaf
    $current = Get-InstalledMetadata $Path
    if (-not $committed -and $current -and (Test-Path -LiteralPath $candidateFile -PathType Leaf)) {
        $candidate = [IO.File]::ReadAllText($candidateFile)
        if ($current.PSObject.Properties['setup_id'] -and $current.setup_id -eq $candidate) {
            [IO.Directory]::Move($Path, $rejected)
        }
    }
    if (Test-Path -LiteralPath $previous) {
        if (-not (Test-Path -LiteralPath $Path)) {
            if (-not (Get-InstalledVersion $previous)) { throw 'INVALID_PREVIOUS_INSTALL' }
            [IO.Directory]::Move($previous, $Path)
        } elseif (-not $committed -or -not $current) {
            throw 'INSTALL_PATH_OCCUPIED_DURING_RECOVERY'
        }
    }
    if (Test-Path -LiteralPath $candidateFile) { Remove-Item -LiteralPath $candidateFile -Force }
    Remove-Item -LiteralPath $transaction -Recurse -Force
}

function Get-RegisteredInstall {
    return (Get-ItemPropertyValue -LiteralPath $RegistrationKey -Name InstallLocation -ErrorAction SilentlyContinue)
}
