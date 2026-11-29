# PrivacyGuard Installation and Maintenance

[README](../../README.md) · [Security model](../security-model.md) · [Architecture](../ARCHITECTURE.md)

Guide for administrators installing, updating, diagnosing, or removing PrivacyGuard (`SR-13`).

## Installer behavior

`Установить PrivacyGuard.cmd` runs `installer\install.ps1` for the current user without admin rights:
1. Checks Windows 10/11 x64, 800 MB free space, and that PrivacyGuard is not running.
2. Downloads pinned `python-3.12.10-embed-amd64.zip` and `pip-26.3-py3-none-any.whl` and verifies embedded SHA-256 hashes.
3. Installs the hash-locked wheels of `installer\requirements.lock` (`--require-hashes --only-binary=:all: --no-deps`).
4. Copies `src\privacyguard` (including the SHA-256 pinned models in `models\`) into `runtime\Lib\site-packages`. Nothing is downloaded at run time.
5. Creates AppContainer profile `PrivacyGuard.DocumentWorker` and grants read+execute (`(OI)(CI)RX`) only on the program folder.
6. Runs `python -m privacyguard.doctor` (including the model digest check); aborts without replacing an existing installation on failure.
7. Renames the current installation aside and moves the verified stage into place. If the second move fails, it attempts to move the previous folder back. If the destination is occupied, the previous installation stays in the sibling `.old-<id>` folder. The installer refuses a nonempty destination without a PrivacyGuard runtime marker. After a successful replacement, it creates Desktop/Start Menu shortcuts and registers `HKCU` Uninstall.

Measured installed size and install times: [STATE](../STATE.md).

## Parameters and offline installation

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File installer\install.ps1 [-InstallDir DIR] [-WheelDir DIR] [-NoShortcuts] [-NoLaunch]
```

To prepare an offline folder (`-WheelDir`) on an internet-connected machine:
```powershell
python -m pip download --only-binary=:all: --platform win_amd64 --python-version 3.12 --implementation cp --abi cp312 --no-deps -r installer\requirements.lock -d offline
```
Add `python-3.12.10-embed-amd64.zip` and `pip-26.3-py3-none-any.whl` to `offline`, copy it to the target computer, and run `install.ps1 -WheelDir <path>`. SHA-256 checks still run.

## Data locations and permissions

| Path | Content | Access |
| --- | --- | --- |
| `%LOCALAPPDATA%\Programs\PrivacyGuard\runtime` | Python, packages, PrivacyGuard, `privacyguard-runtime.json` | User; AppContainer RX only |
| `%LOCALAPPDATA%\PrivacyGuard\data\vault` | `authority.db`, `data.db` (AES-256-GCM), `keys\*.dpapi` | User only |
| `%LOCALAPPDATA%\PrivacyGuard\data\history.db` | File SHA-256, dates, DPAPI-sealed name and label map | User only |
| `%LOCALAPPDATA%\PrivacyGuard\cache` | Bounded ephemeral local cache (auto-pruned, max 256 MiB / 7 days) | User only |
| `%LOCALAPPDATA%\PrivacyGuard\window` | Edge app profile (no cached responses) | User only |

DPAPI keys work only in the same Windows account. Restore records expire after 365 days and are purged at start.

## Persistent storage (maintainers only)

The installed application never reads or writes persistent storage, and the installer does not configure it. Restore keys, the Vault and history stay in `%LOCALAPPDATA%\PrivacyGuard\data` and are never copied to a synced folder, even encrypted (`SR-15`). Maintainers configure persistent storage only for public datasets and source backups ([developer guide §7](../developer/api.md#7-persistent-storage-and-source-backup)). Earlier development builds read a per-user pointer `%LOCALAPPDATA%\PrivacyGuard\storage.json`; versions since 1.1.1 ignore it, and it can be deleted.

## Signed releases and verified updates

Reproducible release packaging, cryptographic signing, and fail-closed updates are implemented under `installer/`:
- `python installer\build_release.py build --out <dir>` produces a byte-reproducible ZIP archive (`PrivacyGuard-<version>-win64.zip`) and `release-manifest.json` (SHA-256 of the archive and every contained file).
- `python installer\build_release.py sign --package <dir> --private-key <key> --kind production|development` signs `release-manifest.json` with Ed25519 (`release-manifest.sig`).
- `installer\sign_release.ps1 -Thumbprint <sha1> [-TimestampServer <url>]` applies Windows Authenticode signatures to `install.ps1`, `update.ps1`, `uninstall.ps1`, and `sign_release.ps1`. Run `-VerifyOnly -ExpectedThumbprint <sha1> -RequireTimestamp` to check all four scripts against the authorized signer and verify timestamp presence. Sign the scripts before building and Ed25519-signing the archive. Publicly trusted signing and SmartScreen download reputation are separate checks. Exercise the signed distribution on a clean Windows profile and record the observed warning behavior. [Microsoft SmartScreen guidance](https://learn.microsoft.com/windows/apps/package-and-deploy/smartscreen-reputation). `-DevSelfSigned` is strictly for non-production verification and is rejected by default unless `-AllowDevCertificate` is explicitly passed.
- `installer\update.ps1 -PackageDir <dir> -TrustedPublicKey <pub> [-RequireAuthenticode]` verifies the Ed25519 signature, archive and per-file SHA-256 digests, anti-downgrade version ordering, and optional Authenticode signatures before touching the installed program; on any install or `doctor` failure it automatically rolls back to the previous installation while keeping `%LOCALAPPDATA%\PrivacyGuard\data` (Vault, DPAPI keys, history) untouched.

## Diagnostics and removal

- UI: «Справка» → «Проверить». CLI: `"%LOCALAPPDATA%\Programs\PrivacyGuard\runtime\python.exe" -I -m privacyguard.doctor [--quiet]` (exit 0 = ready).
- Launch options: `python -m privacyguard.app [--no-window] [--port N] [--home DIR]`.
- Uninstall: Windows Settings → Apps → PrivacyGuard, or `installer\uninstall.ps1 [-RemoveData | -KeepData]`.

## Docker worker (optional, for library/CI)

```powershell
docker build --pull=false --tag privacyguard-parser:local --file containers/parser.Dockerfile .
$env:PRIVACYGUARD_PARSER_IMAGE = docker image inspect privacyguard-parser:local --format '{{.Id}}'
```

Used when `PRIVACYGUARD_PARSER_IMAGE` is set and no granted AppContainer runtime is present. Container limits and `--network none` are verified before input (`SR-02`).
