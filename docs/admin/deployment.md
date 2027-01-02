# PrivacyGuard Installation and Maintenance

[README](../../README.md) · [Security model](../security-model.md) · [Architecture](../ARCHITECTURE.md)

Guide for administrators installing, updating, diagnosing, or removing PrivacyGuard (`SR-13`).

Check [qualification status](../STATE.md) before rollout. Development signatures only demonstrate the test lifecycle. Set the detection minimum to the version you deploy.

## Resumable folder export

Close the window and wait for the server to stop. From the installation folder run the following command with two separate local, non-synchronized NTFS directories. The destination must already exist and be empty on first use.

```powershell
.\runtime\python.exe -I -m privacyguard.app.bulk C:\Input --save-to C:\Protected
```

This command authorizes **irreversible masking** with the default organization profile. Use private directories restricted to the operator, SYSTEM and administrators. The destination and source must be disjoint. Keep the data directory outside both. The command refuses shared destination or journal permissions, links and reparse points. Use a stable local source tree. Keep the destination exclusively for this job. Use `--language ru`, `kk` or `en` to override Windows. Use `--workers 1` for serial processing (range 1–16). `--names` also prints the path of each file that failed. The backend accepts up to 64 MiB per input, compared with 16 MiB in the window. Review copies for missed data. Partial coverage yields verified TXT only.

The initial snapshot reads up to 100,000 supported files recursively (400,000 entries, 128 path components). Office temporary names and unsupported extensions are excluded. Numbers start at one in case-sensitive relative path order with / separators. For example, 12 maps to 000012 plus the output extension. Equal bytes with the same extension share a result. The arrow gives its number. Keep the original tree for correspondence. Without `--names` no path is printed. Keep diagnostic output from `--names` private. Never distribute it with the numbered copies. Files left out are counted by reason: unsupported format, Office temporary file, link. A folder without access stops a new job, because its documents would be missing from the list.

Ctrl+C pauses (exit 130) within seconds, or after the current step of a large document. To resume after a pause, a crash or a restart, repeat the same command with the same account, folders, language and policy. An update of PrivacyGuard continues the job while the detection rules stay the same, including jobs started by 1.31.0–1.33.0. Finished copies are rechecked by SHA-256 and not processed again.

| Message or situation | What to do |
| --- | --- |
| Source missing | The document has no copy. Restore it at its path and repeat. If its copy was finished before, the copy is valid and the file does not count as failed |
| Source changed | The new content is not processed. Restore the original, or process the new version into a new folder |
| File in use or without access | Close it or grant access and repeat. It is bound when it is first read |
| Empty file | It has no copy and counts as failed. Replace it or take it out of the folder |
| Files added after the start | They are counted and not protected. The last lines repeat this. Process them into a new empty folder. Exit stays 1 |
| Entries missing in the operations log | The copies are valid, but `audit.db` could not be written. Check free space and access to the data folder |
| Low disk space | The job pauses below 256 MiB free on the disk of the copies or of the data folder. Free space and repeat |
| Repeated failures of the computer | The job pauses after 16 in a row. Correct the cause and repeat |
| Damaged copy | It is never overwritten. Move it away and repeat |
| Another language, folder or policy | The message names the difference. Repeat with the original values or use a new empty folder |

Exit 0 means that every listed document has a verified copy. Exit 1 means incomplete work: the last lines give the number of saved, rechecked, repeated, failed and pending files. Never treat a directory listing as proof of completion and never distribute `.partial` files. While a job runs, the window does not open and says why. The computer does not go to sleep on its own, but closing the lid or shutting down ends the run. Measured scale and open checks: [quality record](../quality/bulk-1.34.md).

## Installer behavior

The Windows distribution entry point is `PrivacyGuard-Setup.exe`. The current candidate status is recorded in [STATE](../STATE.md). Setup checks the Windows signature and timestamp before unpacking its embedded payload. The signed `installer\install.ps1` runs for the current user without admin rights (`-Scope User`, default) or, run by an administrator or SYSTEM with `-Scope Machine` (Setup `--machine`), for every user from `%ProgramFiles%\PrivacyGuard`. Only the machine scope makes the program folder unchangeable by employees, which organization policy enforcement relies on (`SR-18`).
1. Checks Windows 10/11 x64, 800 MB free space, and that PrivacyGuard is not running.
2. Downloads pinned `python-3.12.10-embed-amd64.zip` and `pip-26.3-py3-none-any.whl` and verifies embedded SHA-256 hashes.
3. Installs the hash-locked wheels of `installer\requirements.lock` (`--require-hashes --only-binary=:all: --no-deps`).
4. Copies `src\privacyguard` (including the SHA-256 pinned models in `models\`) into `runtime\Lib\site-packages`. Nothing is downloaded at run time.
5. Creates AppContainer profile `PrivacyGuard.DocumentWorker` and grants read+execute (`(OI)(CI)RX`) only on the program folder.
6. Runs `privacyguard.doctor` in the staging directory and again at the final path before committing the replacement. The installer refuses a downgrade and a nonempty destination without a PrivacyGuard runtime marker.
7. With `-PolicyFile` (machine scope) installs the organization policy through `privacyguard.admin install-policy`; an invalid policy stops setup and keeps the previous version.
8. Saves the previous copy in the sibling `PrivacyGuard.setup` transaction directory. A failed publication restores the prior version, and the next verified setup or maintenance run recovers an interrupted transaction. The transaction excludes the user data directory. After commit, setup creates Desktop and Start Menu shortcuts (all users' folders for the machine scope), the Explorer verbs «PrivacyGuard: защитить / проверить / восстановить» for supported files and «защитить / проверить» for folders (HKCU or HKLM `Software\Classes`), the per-user Send To entry, and the uninstall entry with `UninstallString` and `QuietUninstallString`. `-NoExplorer` leaves out the Explorer verbs and Send To; `-Language ru|kk|en` sets their language (default: Windows UI language). Rerun the same verified setup to repair an interrupted shortcut or registration step.

Measured installed size and install times: [STATE](../STATE.md).

## Parameters and offline installation

```powershell
.\PrivacyGuard-Setup.exe --offline <wheel-directory>
```

To prepare an offline folder (`-WheelDir`) on an internet-connected machine:
```powershell
python -m pip download --only-binary=:all: --platform win_amd64 --python-version 3.12 --implementation cp --abi cp312 --no-deps -r installer\requirements.lock -d offline
```
Add `python-3.12.10-embed-amd64.zip` and `pip-26.3-py3-none-any.whl` to `offline`. Transfer the folder and the verified Setup to the target computer. SHA-256 checks still run. From a trusted source checkout, `installer\install.ps1` accepts `-InstallDir`, `-WheelDir`, `-Scope User|Machine`, `-PolicyFile`, `-Language`, `-AllowDowngrade`, `-NoExplorer`, `-NoShortcuts` and `-NoLaunch`. Exit codes: 0 installed, 1 failed (previous version kept), 1618 another PrivacyGuard setup running, 1641 administrator rights required.

## Enterprise deployment (Intune, Configuration Manager)

| Step | Command (run as SYSTEM or an administrator) |
| --- | --- |
| Install | `PrivacyGuard-Setup.exe --machine --policy policy.json [--offline <wheels>]` |
| Detect | `installer\detect.ps1 -MinimumVersion 1.30.0 -Scope Machine` (exit 0 and one output line when installed) |
| Update | Deploy the newer Setup with the same command; data and policy are kept |
| Roll back | `installer\install.ps1 -Scope Machine -AllowDowngrade` from the kept older release; restoration keys and history are kept. Releases up to 1.22.0 cannot open the Vault once a newer version has protected a document («Хранилище PrivacyGuard недоступно»): nothing is lost, and reinstalling the newer version restores access. From 1.22.1 the older version opens the Vault and refuses only documents protected by the newer one (`VAULT_RECORD_NEWER`, D-52) |
| Replace the policy | `"%ProgramFiles%\PrivacyGuard\runtime\python.exe" -I -m privacyguard.admin install-policy --file policy.json` |
| Uninstall | The registered `QuietUninstallString` (keeps every user's data). It leaves the managed policy in `%ProgramData%\PrivacyGuard`; run `privacyguard.admin remove-policy` first when the organization withdraws PrivacyGuard |

Intune Win32 app: package Setup (and `policy.json`) with the Win32 Content Prep Tool, install behavior *System*, return codes 0 success, 1618 retry, 1641 failure; detection rule = custom script `detect.ps1`. Configuration Manager: application with the same command lines and the script detection method. Without a deployment agent an administrator can use «Настройки» → «Управление» → «Установить для всех на этом компьютере»; Windows asks for administrator rights.

### Organization policy

Author the policy in the window («Настройки» → «Управление»; every action there states where it applies): organization name and code, version, default profile and whether employees may choose their department profile, who may restore (everyone, members of a Windows group, nobody), log retention, profiles (per category *обязательно* / *скрывать* / *по выбору*, reversible protection, restoration term), dictionaries (with optional word forms, bulk import from CSV/TXT) and patterns, tested on a sample in «Проверка». «Файл для развёртывания» exports `privacyguard-policy-<code>-v<version>.json`: dictionary terms appear only as keyed digests. «Исходник для администратора» exports the plain source; keep it in an administrators-only location. The draft itself is sealed with DPAPI for the authoring account. Dictionary and pattern entries are saved with each change. «Сохранить черновик» and every action that uses the draft save the policy and profile fields. The page marks unsaved changes and asks before it drops them. Importing a file and deleting a profile ask for confirmation.

`privacyguard.admin validate --file policy.json` checks a policy without installing it. A policy is valid for the PrivacyGuard version whose window wrote it and for later versions; an earlier version refuses categories it does not know (1.19.0 refuses a 1.22 policy with «Номер договора»), and a refused managed policy stops analysis on every computer. Where several versions are deployed, or before a rollback, write the policy with the oldest version in use and validate it with that version. The managed location is `%ProgramData%\PrivacyGuard\policy.json`, or a path set in `HKLM\SOFTWARE\Policies\PrivacyGuard` value `PolicyFile` (REG_SZ) by Group Policy or Intune. `AllowLocalPolicy` (REG_DWORD 0) forbids personal policies when no managed one exists. The file and every folder above it must be changeable only by SYSTEM, Administrators or TrustedInstaller; `install-policy` sets that ACL. A missing, untrusted or invalid managed policy stops analysis and restoration with a plain message until it is fixed.

### Diagnostics

`"%ProgramFiles%\PrivacyGuard\runtime\python.exe" -I -m privacyguard.admin diagnostics --output report.json` writes versions, readiness checks, the policy identity (code, version, digest), the policy error if any, and the operations log integrity and counts. It contains no file names, values or account names and can be sent to support.

## Data locations and permissions

| Path | Content | Access |
| --- | --- | --- |
| `%LOCALAPPDATA%\Programs\PrivacyGuard\runtime` | Python, packages, PrivacyGuard, `privacyguard-runtime.json` | User; AppContainer RX only |
| `%LOCALAPPDATA%\PrivacyGuard\data\vault` | `authority.db`, `data.db` (AES-256-GCM), `keys\*.dpapi` | User only |
| `%LOCALAPPDATA%\PrivacyGuard\data\history.db` | File SHA-256, dates, DPAPI-sealed name and label map | User only |
| `%LOCALAPPDATA%\PrivacyGuard\data\settings.json` | Window theme, language and chosen profile; no document data | User only |
| `%LOCALAPPDATA%\PrivacyGuard\data\audit.db` | Operations log: time, operation, outcome, versions, counts; no names or values | User only |
| `%LOCALAPPDATA%\PrivacyGuard\data\organization` | Personal policy (`policy.json`, digests) and the DPAPI-sealed administrator draft | User only |
| `%LOCALAPPDATA%\PrivacyGuard\data\instance.json` | Port and launch token of the running window (removed on exit) | User only |
| `%ProgramData%\PrivacyGuard\policy.json` | Managed organization policy | Administrators write, users read |
| `%ProgramFiles%\PrivacyGuard` (machine scope) | Program and runtime | Administrators write; users and AppContainer RX |
| `%LOCALAPPDATA%\PrivacyGuard\cache` | Bounded ephemeral local cache (auto-pruned, max 256 MiB / 7 days) | User only |
| `%LOCALAPPDATA%\PrivacyGuard\window` | Edge app profile (no cached responses) | User only |

DPAPI keys work only in the same Windows account. Restore records expire after the profile's term (at most 365 days) or the policy's shorter limit and are purged at start; there is no cross-user restoration.

## Persistent storage (maintainers only)

The installed application never reads or writes persistent storage, and the installer does not configure it. Restore keys, the Vault and history stay in `%LOCALAPPDATA%\PrivacyGuard\data` and are never copied to a synced folder, even encrypted (`SR-15`). Maintainers configure persistent storage only for approved research artifacts ([developer guide §7](../developer/api.md#7-research-storage-and-recovery)). Earlier development builds read a per-user pointer `%LOCALAPPDATA%\PrivacyGuard\storage.json`; versions since 1.1.1 ignore it, and it can be deleted.

## Signed releases and verified updates

1. Verify the hosted workflow for the exact clean `main` commit. From that checkout, run `python installer\build_release.py build --out <unsigned>`. Record the Git commit, tree and manifest SHA-256 values. The manifest covers the ZIP and every file, including the dependency lock and packaged models. Rebuild the unsigned ZIP and manifest in a second directory and compare bytes.
2. Extract the unsigned ZIP into a staging directory. On an authorized signing workstation, run `installer\sign_release.ps1 -TargetDir <stage> -Thumbprint <sha1> -TimestampServer <script-tsa>`. Run `-VerifyOnly -TargetDir <stage> -ExpectedThumbprint <sha1>` from a trusted checkout to check every required script. The approved signing identity uses a non-exportable key exposed through the Windows certificate store. The timestamp endpoint must support the PowerShell Authenticode signing provider.
3. Run `python installer\build_release.py build --out <package> --signed-from <stage>` to rebuild from the committed source with the signed script copies. Run `python installer\build_release.py sign --package <package> --kind production --expected-thumbprint <sha1> --private-key <encrypted-key>`. Use the separately authorized Ed25519 key on the signing workstation. Keep its encrypted PEM and passphrase outside Git, backups, staging, CI and artifacts. The default workflow uses temporary development keys and has no production credential access.
4. Run `python installer\build_release.py setup --package <package> --public-key <trusted-pub> --expected-thumbprint <sha1> --compiler-package <nupkg> --out <output>\PrivacyGuard-Setup.exe`. The tool verifies the detached signature, signed script inventory, committed source, and pinned Microsoft Roslyn package [Microsoft.Net.Compilers.Toolset 4.12.0](https://www.nuget.org/packages/Microsoft.Net.Compilers.Toolset/4.12.0). Use its output to record Python, zlib, compiler package and .NET Framework assembly hashes. Rebuild Setup before PE signing with the same inputs and compare byte hashes. Script signatures and RFC 3161 timestamps are inputs to that comparison. Separately signed copies can differ because of the signing time and signature metadata.
5. Preserve an unsigned Setup copy, then run `installer\sign_release.ps1 -SetupPath <exe> -SignTool <signtool.exe> -Thumbprint <sha1> -TimestampServer <rfc3161-tsa>`. An independent verifier uses `-VerifyOnly -SetupPath <exe> -SignTool <signtool.exe> -ExpectedThumbprint <sha1>` on Windows with its normal public root store. Run `python installer\build_release.py verify-setup-bytes --unsigned <independently-rebuilt-setup> --signed <exe>` to check byte equivalence outside the PE signing fields and record the final SHA-256. Keep the signed ZIP, manifest and signature as verification material and distribute Setup as the user entry point. [Windows SDK SignTool](https://learn.microsoft.com/windows/win32/seccrypto/signtool).
6. Download the final Setup via the intended HTTPS release channel on clean Windows under a standard user. Record Mark of the Web, publisher and certificate chain, SmartScreen or Smart App Control behavior, and the installed lifecycle. Leave Windows security settings intact. Verify fresh install, first launch, protection, download, restoration, restart, update, transaction recovery and uninstall with both retention choices before publishing a qualified release. [Microsoft SmartScreen guidance](https://learn.microsoft.com/windows/apps/package-and-deploy/smartscreen-reputation).

For a verified offline archive update, use `installer\update.ps1 -PackageDir <dir> -TrustedPublicKey <pub> -TrustedThumbprint <sha1>` from an independently trusted checkout. The updater verifies the Ed25519 signature, every file, the Windows signer and timestamp, and rejects versions at or below the installed version. Trusted key and certificate identities come from the authorized release record. Users update by running the newer verified Setup. The Setup transaction also permits an equal-version repair. Setup and its uninstall command honor explicitly configured PowerShell execution policies. With all scopes undefined they use process-local `AllSigned`.

## Diagnostics and removal

- UI: «Настройки» → «Проверить». CLI: `"%LOCALAPPDATA%\Programs\PrivacyGuard\runtime\python.exe" -I -m privacyguard.doctor [--quiet]` (exit 0 = ready); the check includes the organization policy.
- Launch options: `python -m privacyguard.app [--no-window] [--port N] [--home DIR] [--intake protect|inspect|restore PATH...]`.
- Uninstall through Windows Settings → Apps → PrivacyGuard or the installed `uninstall.ps1 [-Scope User|Machine] [-RemoveData | -KeepData]`; it also removes the Explorer verbs and Send To entry. A machine-scope removal needs administrator rights and keeps every user's data folder. The registered installation owns the shortcuts, uninstall registration, and per-user AppContainer profile. `-KeepData` preserves the per-user PrivacyGuard folder. `-RemoveData` deletes it after explicit approval. An unregistered scratch install removes only its program files.

## Docker worker (optional, for library/CI)

```powershell
docker build --pull=false --tag privacyguard-parser:local --file containers/parser.Dockerfile .
$env:PRIVACYGUARD_PARSER_IMAGE = docker image inspect privacyguard-parser:local --format '{{.Id}}'
```

Used when `PRIVACYGUARD_PARSER_IMAGE` is set and no granted AppContainer runtime is present. Container limits and `--network none` are verified before input (`SR-02`).
