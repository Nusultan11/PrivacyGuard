# PrivacyGuard Installation and Maintenance

[README](../../README.md) · [Security model](../security-model.md) · [Architecture](../ARCHITECTURE.md)

Guide for administrators installing, updating, diagnosing, or removing PrivacyGuard (`SR-13`).

## Installer behavior

`Установить PrivacyGuard.cmd` runs `installer\install.ps1` for the current user without admin rights:
1. Checks Windows 10/11 x64, 800 MB free space, and that PrivacyGuard is not running.
2. Downloads pinned `python-3.12.10-embed-amd64.zip` and `pip-26.3-py3-none-any.whl` and verifies embedded SHA-256 hashes.
3. Installs the 58 hash-locked wheels in `installer\requirements.lock` (`--require-hashes --only-binary=:all: --no-deps`).
4. Copies `src\privacyguard` into `runtime\Lib\site-packages`.
5. Creates AppContainer profile `PrivacyGuard.DocumentWorker` and grants read+execute (`(OI)(CI)RX`) only on the program folder.
6. Runs `python -m privacyguard.doctor`; aborts without replacing an existing installation on failure.
7. Replaces the program folder, creates Desktop/Start Menu shortcuts, and registers `HKCU` Uninstall.

Installed size: ~305 MB (4 min 13 s with downloads on the reference host).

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

## Optional persistent storage (development / backups)

Ordinary end users run PrivacyGuard completely locally without cloud storage. Administrators or maintainers may optionally point persistent backups, datasets, and consistent encrypted Vault snapshots to a synced folder (such as Google Drive) via `PRIVACYGUARD_STORAGE_ROOT` or `python -m privacyguard.storage configure <DIR>`:
- Live SQLite databases (`authority.db`, `data.db`, `history.db`) and DPAPI keys (`keys/*.dpapi`) ALWAYS remain strictly local (`SR-15`).
- Snapshot backup: `python -m privacyguard.storage backup-vault [--home DIR]`.
- Snapshot restore (honors live `authority.db` tombstones, revocations, key rotations, and expiry): `python -m privacyguard.storage restore-vault <snapshot_id> [--home DIR]`.

## Diagnostics and removal

- UI: «Справка» → «Проверить». CLI: `"%LOCALAPPDATA%\Programs\PrivacyGuard\runtime\python.exe" -I -m privacyguard.doctor [--quiet]` (exit 0 = ready).
- Launch options: `python -m privacyguard.app [--no-window] [--port N] [--home DIR]`.
- Uninstall: Windows Settings → Apps → PrivacyGuard, or `installer\uninstall.ps1 [-RemoveData | -KeepData]`.

## Docker worker (optional, for library/CI)

```powershell
docker build --pull=false --tag privacyguard-parser:1.1.0 --file containers/parser.Dockerfile .
$env:PRIVACYGUARD_PARSER_IMAGE = docker image inspect privacyguard-parser:1.1.0 --format '{{.Id}}'
```

Used when `PRIVACYGUARD_PARSER_IMAGE` is set and no granted AppContainer runtime is present. Container limits and `--network none` are verified before input (`SR-02`).
