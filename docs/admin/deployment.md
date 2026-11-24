# PrivacyGuard Installation and Maintenance

[README](../../README.md) · [Security model](../security-model.md) · [Architecture](../ARCHITECTURE.md)

This guide is for administrators who install, update, diagnose, or remove PrivacyGuard. Security requirements for installation are defined in [`SR-13`](../security-model.md#sr-13-supply-chain).

## What the installer does

`Установить PrivacyGuard.cmd` runs `installer\install.ps1` for the current user, without administrator rights:

1. Checks Windows 10/11 x64, 800 MB of free space, and that PrivacyGuard is not running.
2. Downloads `python-3.12.10-embed-amd64.zip` from python.org and `pip-26.3-py3-none-any.whl` from PyPI and verifies both against SHA-256 values written in the script.
3. Installs the 58 packages of `installer\requirements.lock` with `--require-hashes --only-binary=:all: --no-deps`. Every package is verified by SHA-256; nothing is built from source.
4. Copies `src\privacyguard` into `runtime\Lib\site-packages`.
5. Creates the AppContainer profile `PrivacyGuard.DocumentWorker` and grants its SID read and execute rights on the program folder only (`icacls … (OI)(CI)RX`). The worker has no access to other files.
6. Runs `python -m privacyguard.doctor`. If the self-check fails, installation stops and the previous version stays in place.
7. Replaces the previous version, creates desktop and Start menu shortcuts, and registers the uninstall entry under `HKCU`.

Installed size: about 305 MB. Measured time on the test computer: 4 min 13 s with downloads.

## Parameters

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File installer\install.ps1 -InstallDir D:\Apps\PrivacyGuard
```

| Parameter | Purpose |
| --- | --- |
| `-InstallDir` | Program folder. Default: `%LOCALAPPDATA%\Programs\PrivacyGuard` |
| `-WheelDir` | Install without internet from a prepared folder |
| `-NoShortcuts` | No shortcuts, no uninstall entry, no launch; for test installations |
| `-NoLaunch` | Do not open the program after installation |

## Offline installation

On a computer with internet access, prepare a folder:

```powershell
python -m pip download --only-binary=:all: --platform win_amd64 --python-version 3.12 --implementation cp --abi cp312 --no-deps -r installer\requirements.lock -d offline
```

Add `python-3.12.10-embed-amd64.zip` and `pip-26.3-py3-none-any.whl` to the folder, move it to the target computer, and run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File installer\install.ps1 -WheelDir E:\offline
```

Checksums are verified in offline mode as well.

## Data and permissions

| Path | Content | Access |
| --- | --- | --- |
| `%LOCALAPPDATA%\Programs\PrivacyGuard\runtime` | Python, packages, PrivacyGuard, marker `privacyguard-runtime.json` | User; AppContainer read and execute only |
| `%LOCALAPPDATA%\PrivacyGuard\data\vault` | `authority.db`, `data.db` (AES-256-GCM), keys `keys\*.dpapi` (user DPAPI) | User only |
| `%LOCALAPPDATA%\PrivacyGuard\data\history.db` | Restore records: SHA-256 of the released file, dates, DPAPI-sealed name and label map | User only |
| `%LOCALAPPDATA%\PrivacyGuard\window` | Edge profile of the application window. Responses are not cached | User only |

A backup of the restore keys works only in the same Windows account, because DPAPI is bound to the user. Restore records expire after 365 days; expired Vault data is purged at the next start.

## Diagnostics

- In the program: «Помощь» (Help) → «Проверить» (Check).
- In a console: `"%LOCALAPPDATA%\Programs\PrivacyGuard\runtime\python.exe" -I -m privacyguard.doctor`. Exit code 0 means ready; `--quiet` prints nothing.

| Problem | Cause and solution |
| --- | --- |
| «Изолированная среда — проблема» (isolated environment problem) | The program folder permissions were reset, for example after copying. Run the installer again |
| «Хранилище восстановления — проблема» (restore storage problem) | Vault files are damaged or belong to another Windows account. Sign in with the right account. If the files are damaged, delete `%LOCALAPPDATA%\PrivacyGuard\data`; restoring earlier files then becomes impossible |
| The window does not open | Without Microsoft Edge the program opens in the default browser. If nothing opens, run `runtime\python.exe -I -m privacyguard.app --no-window` and open the printed address |
| SmartScreen blocks the `.cmd` file | The file was downloaded from the internet. Click «Подробнее» → «Выполнить в любом случае», or open the file properties and select «Разблокировать» (Unblock) |

`python -m privacyguard.app` also accepts `--port N` (fixed port on `127.0.0.1`) and `--home DIR` (data folder other than `%LOCALAPPDATA%\PrivacyGuard\data`).

## Removal

Windows Settings → Apps → PrivacyGuard → Uninstall, or run `installer\uninstall.ps1`. The script removes the shortcuts, the registry entry, the AppContainer profile, and the program folder. It asks before deleting restore keys and history; `-RemoveData` deletes them without asking, `-KeepData` keeps them without asking.

## Docker profile

For servers, the library, `LocalBatch`, and the operator console, documents can be processed in Linux Docker workers instead of the AppContainer. Build the images from the repository root and use their immutable IDs:

```powershell
docker build --pull=false --tag privacyguard-parser:1.0.0 --file containers/parser.Dockerfile .
docker build --pull=false --tag privacyguard-provider:1.0.0 --file containers/provider.Dockerfile .
$env:PRIVACYGUARD_PARSER_IMAGE = docker image inspect privacyguard-parser:1.0.0 --format '{{.Id}}'
```

The application window uses Docker only when `PRIVACYGUARD_PARSER_IMAGE` is set and no granted AppContainer runtime is found. Container settings are listed in [ARCHITECTURE.md §7](../ARCHITECTURE.md#7-resource-limits) and verified before input ([`SR-02`](../security-model.md#sr-02-isolated-document-worker)). The Docker daemon and the images are part of the trusted computing base.
