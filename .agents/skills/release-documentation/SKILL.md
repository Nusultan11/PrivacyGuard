---
name: release-documentation
description: Package, version, install, and document PrivacyGuard releases and keep repository documentation accurate. Use when changing installer/, the lock file, runtime dependencies, the Docker parser image, versions, doctor self-checks, upgrades or uninstall, or when updating STATE, ROADMAP, specs, README, user guides, or the source backup.
---

# Release and Documentation

## Activate when

- A change affects what ships or how it installs, or a document must change with the code. Version and close-out steps: AGENTS.md §5, §7.

## Release

1. Runtime dependencies go in `installer/runtime-requirements.in`; training and development packages stay out.
2. Installer and parser image follow `SR-13`; `privacyguard.doctor` must check every new runtime component.
3. Check installed size and start time against STATE; justify growth.
4. Release gate: `QR-12`, plus an upgrade install over the previous version and uninstall.

## Documentation

5. Each fact lives in one document of the right type ([docs/README.md](../../../docs/README.md)): requirement (SR, QR, PR), design (ARCHITECTURE, `D-*`), status and evidence (STATE), plan (ROADMAP), procedure (AGENTS.md, skills, api.md). Link; never restate.
6. Update the authoritative document in place; delete obsolete text. No new report files except measurement receipts in `docs/quality/`.
7. Write status with the vocabulary of [QUALITY.md §1](../../../docs/QUALITY.md#1-status-vocabulary) and its evidence. Never edit `docs/history/`.
8. User documents: plain language, limitations stated.

## Critical failure modes

- Unpinned or runtime-downloaded package.
- Version bumped in one of three files.
- Documentation claims `VERIFIED` without installed-program evidence.

Sources: Python Packaging User Guide (hash-checking mode); reproducible-builds.org; Docker docs (digest pinning); Diátaxis; Google developer documentation style guide.
