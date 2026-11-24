---
name: release-documentation
description: Package, version, install, and document PrivacyGuard releases and keep repository documentation accurate. Use when changing installer/, the lock file, runtime dependencies, the Docker parser image, versions, doctor self-checks, upgrades or uninstall, or when updating STATE, ROADMAP, specs, README, user guides, or the source backup.
---

# Release and Documentation

## Activate when

- A change affects what ships or how it installs, or any document must change with the code.

## Release

1. Runtime dependency: add to `installer/runtime-requirements.in`, regenerate `installer/requirements.lock` with `installer/lock.py` (SHA-256, binary wheels). Training and development packages stay out.
2. Installer downloads only hash-pinned Python and pip, installs with `--require-hashes --only-binary=:all: --no-deps`, runs `privacyguard.doctor` before replacing, keeps the previous version on failure (`SR-13`).
3. Docker base images pinned by digest; started by image ID.
4. User-visible change: bump `pyproject.toml`, `src/privacyguard/__init__.py`, and `installer/install.ps1` together.
5. Check installed size and start time against STATE; justify growth.
6. Release gate `QR-12`: suite 0 failures and 0 skips, fresh install plus upgrade, `tests/test_product.py` on the runtime, changed flows in the installed window, uninstall.

## Documentation

7. Each fact lives in one document of the right type ([docs/README.md](../../../docs/README.md)): requirement (SR, QR, PR), design (ARCHITECTURE, `D-*`), status and evidence (STATE), plan (ROADMAP), procedure (AGENTS.md, skills, api.md). Link; never restate.
8. Update the authoritative document in place; delete obsolete text. No new report files except measurement receipts in `docs/quality/`.
9. Write status with the vocabulary of [QUALITY.md §1](../../../docs/QUALITY.md#1-status-vocabulary) and its evidence. Never edit published measurements or `docs/history/`.
10. User documents: plain language, window wording, limitations stated; EN and RU guides match.
11. Check relative links and anchors after every rename.
12. Close-out: STATE, ROADMAP, commit, verified source backup recorded in STATE ([procedure](../../../docs/developer/api.md#source-backup)).

## Critical failure modes

- Unpinned or runtime-downloaded package.
- Version bumped in one of three files.
- Documentation claims `VERIFIED` without installed-program evidence.

## Done when

Installed program verified, documents agree with code, links resolve, backup ID in STATE.

Sources: Python Packaging User Guide (hash-checking mode); reproducible-builds.org; Docker docs (digest pinning); Diátaxis; Google developer documentation style guide.
