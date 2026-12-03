# PrivacyGuard Installation and Maintenance

[README](../../README.md) · [Security model](../security-model.md) · [Architecture](../ARCHITECTURE.md)

Guide for administrators installing, updating, diagnosing, or removing PrivacyGuard (`SR-13`).

## Installer behavior

The Windows distribution entry point is `PrivacyGuard-Setup.exe`. The current candidate status is recorded in [STATE](../STATE.md). Setup checks the Windows signature and timestamp before unpacking its embedded payload. The signed `installer\install.ps1` runs for the current user without admin rights.
1. Checks Windows 10/11 x64, 800 MB free space, and that PrivacyGuard is not running.
2. Downloads pinned `python-3.12.10-embed-amd64.zip` and `pip-26.3-py3-none-any.whl` and verifies embedded SHA-256 hashes.
3. Installs the hash-locked wheels of `installer\requirements.lock` (`--require-hashes --only-binary=:all: --no-deps`).
4. Copies `src\privacyguard` (including the SHA-256 pinned models in `models\`) into `runtime\Lib\site-packages`. Nothing is downloaded at run time.
5. Creates AppContainer profile `PrivacyGuard.DocumentWorker` and grants read+execute (`(OI)(CI)RX`) only on the program folder.
6. Runs `privacyguard.doctor` in the staging directory and again at the final path before committing the replacement. The installer refuses a downgrade and a nonempty destination without a PrivacyGuard runtime marker.
7. Saves the previous copy in the sibling `PrivacyGuard.setup` transaction directory. A failed publication restores the prior version, and the next verified setup or maintenance run recovers an interrupted transaction. The transaction excludes the user data directory. After commit, setup creates Desktop and Start Menu shortcuts and registers the current user uninstall entry. Rerun the same verified setup to repair an interrupted shortcut or registration step.

Measured installed size and install times: [STATE](../STATE.md).

## Parameters and offline installation

```powershell
.\PrivacyGuard-Setup.exe --offline <wheel-directory>
```

To prepare an offline folder (`-WheelDir`) on an internet-connected machine:
```powershell
python -m pip download --only-binary=:all: --platform win_amd64 --python-version 3.12 --implementation cp --abi cp312 --no-deps -r installer\requirements.lock -d offline
```
Add `python-3.12.10-embed-amd64.zip` and `pip-26.3-py3-none-any.whl` to `offline`. Transfer the folder and the verified Setup to the target computer. SHA-256 checks still run. For maintainer verification from a trusted source checkout, `installer\install.ps1` accepts `-InstallDir`, `-WheelDir`, `-NoShortcuts` and `-NoLaunch`.

## Data locations and permissions

| Path | Content | Access |
| --- | --- | --- |
| `%LOCALAPPDATA%\Programs\PrivacyGuard\runtime` | Python, packages, PrivacyGuard, `privacyguard-runtime.json` | User; AppContainer RX only |
| `%LOCALAPPDATA%\PrivacyGuard\data\vault` | `authority.db`, `data.db` (AES-256-GCM), `keys\*.dpapi` | User only |
| `%LOCALAPPDATA%\PrivacyGuard\data\history.db` | File SHA-256, dates, DPAPI-sealed name and label map | User only |
| `%LOCALAPPDATA%\PrivacyGuard\data\settings.json` | Window appearance (`system`, `light` or `dark`); no document data | User only |
| `%LOCALAPPDATA%\PrivacyGuard\cache` | Bounded ephemeral local cache (auto-pruned, max 256 MiB / 7 days) | User only |
| `%LOCALAPPDATA%\PrivacyGuard\window` | Edge app profile (no cached responses) | User only |

DPAPI keys work only in the same Windows account. Restore records expire after 365 days and are purged at start.

## Persistent storage (maintainers only)

The installed application never reads or writes persistent storage, and the installer does not configure it. Restore keys, the Vault and history stay in `%LOCALAPPDATA%\PrivacyGuard\data` and are never copied to a synced folder, even encrypted (`SR-15`). Maintainers configure persistent storage only for public datasets and source backups ([developer guide §7](../developer/api.md#7-persistent-storage-and-source-backup)). Earlier development builds read a per-user pointer `%LOCALAPPDATA%\PrivacyGuard\storage.json`; versions since 1.1.1 ignore it, and it can be deleted.

## Signed releases and verified updates

1. Verify the hosted workflow for the exact clean `main` commit. From that checkout, run `python installer\build_release.py build --out <unsigned>`. Record the Git commit, tree and manifest SHA-256 values. The manifest covers the ZIP and every file, including the dependency lock and packaged models. Rebuild the unsigned ZIP and manifest in a second directory and compare bytes.
2. Extract the unsigned ZIP into a staging directory. On an authorized signing workstation, run `installer\sign_release.ps1 -TargetDir <stage> -Thumbprint <sha1> -TimestampServer <script-tsa>`. Run `-VerifyOnly -TargetDir <stage> -ExpectedThumbprint <sha1>` from a trusted checkout to check every required script. The approved signing identity uses a non-exportable key exposed through the Windows certificate store. The timestamp endpoint must support the PowerShell Authenticode signing provider.
3. Run `python installer\build_release.py build --out <package> --signed-from <stage>` to rebuild from the committed source with the signed script copies. Run `python installer\build_release.py sign --package <package> --kind production --expected-thumbprint <sha1> --private-key <encrypted-key>`. Use the separately authorized Ed25519 key on the signing workstation. Keep its encrypted PEM and passphrase outside Git, backups, staging, CI and artifacts. The default workflow uses temporary development keys and has no production credential access.
4. Run `python installer\build_release.py setup --package <package> --public-key <trusted-pub> --expected-thumbprint <sha1> --compiler-package <nupkg> --out <output>\PrivacyGuard-Setup.exe`. The tool verifies the detached signature, signed script inventory, committed source, and pinned Microsoft Roslyn package [Microsoft.Net.Compilers.Toolset 4.12.0](https://www.nuget.org/packages/Microsoft.Net.Compilers.Toolset/4.12.0). Use its output to record Python, zlib, compiler package and .NET Framework assembly hashes. Rebuild Setup before PE signing with the same inputs and compare byte hashes. Script signatures and RFC 3161 timestamps are inputs to that comparison. Separately signed copies can differ because of the signing time and signature metadata.
5. Preserve an unsigned Setup copy, then run `installer\sign_release.ps1 -SetupPath <exe> -SignTool <signtool.exe> -Thumbprint <sha1> -TimestampServer <rfc3161-tsa>`. An independent verifier uses `-VerifyOnly -SetupPath <exe> -SignTool <signtool.exe> -ExpectedThumbprint <sha1>` on Windows with its normal public root store. Run `python installer\build_release.py verify-setup-bytes --unsigned <independently-rebuilt-setup> --signed <exe>` to check byte equivalence outside the PE signing fields and record the final SHA-256. Keep the signed ZIP, manifest and signature as verification material and distribute Setup as the user entry point. [Windows SDK SignTool](https://learn.microsoft.com/windows/win32/seccrypto/signtool).
6. Download the final Setup via the intended HTTPS release channel on clean Windows under a standard user. Record Mark of the Web, publisher and certificate chain, SmartScreen or Smart App Control behavior, and the installed lifecycle. Leave Windows security settings intact. Verify fresh install, first launch, protection, download, restoration, restart, update, transaction recovery and uninstall with both retention choices before publishing a qualified release. [Microsoft SmartScreen guidance](https://learn.microsoft.com/windows/apps/package-and-deploy/smartscreen-reputation).

For a verified offline archive update, use `installer\update.ps1 -PackageDir <dir> -TrustedPublicKey <pub> -TrustedThumbprint <sha1>` from an independently trusted checkout. The updater verifies the Ed25519 signature, every file, the Windows signer and timestamp, and rejects versions at or below the installed version. Trusted key and certificate identities come from the authorized release record. Users update by running the newer verified Setup. The Setup transaction also permits an equal-version repair. Setup and its uninstall command honor explicitly configured PowerShell execution policies. With all scopes undefined they use process-local `AllSigned`.

## Diagnostics and removal

- UI: «Настройки» → «Проверить». CLI: `"%LOCALAPPDATA%\Programs\PrivacyGuard\runtime\python.exe" -I -m privacyguard.doctor [--quiet]` (exit 0 = ready).
- Launch options: `python -m privacyguard.app [--no-window] [--port N] [--home DIR]`.
- Uninstall through Windows Settings → Apps → PrivacyGuard or the installed `uninstall.ps1 [-RemoveData | -KeepData]`. The registered installation owns the shortcuts, uninstall registration, and per-user AppContainer profile. `-KeepData` preserves the per-user PrivacyGuard folder. `-RemoveData` deletes it after explicit approval. An unregistered scratch install removes only its program files.

## Docker worker (optional, for library/CI)

```powershell
docker build --pull=false --tag privacyguard-parser:local --file containers/parser.Dockerfile .
$env:PRIVACYGUARD_PARSER_IMAGE = docker image inspect privacyguard-parser:local --format '{{.Id}}'
```

Used when `PRIVACYGUARD_PARSER_IMAGE` is set and no granted AppContainer runtime is present. Container limits and `--network none` are verified before input (`SR-02`).
