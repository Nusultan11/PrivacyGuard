# PrivacyGuard

PrivacyGuard checks documents locally on Windows 10/11 x64. It highlights possible personal and confidential data in Kazakh, Russian, English and mixed text. Review the highlights, add anything missed and save a separate copy with labels such as `[ИМЯ-1]`. The original stays unchanged.

**Development candidate.** Check [release status](docs/STATE.md) before installing. Production publisher trust and managed rollout remain unverified. The application opens in Microsoft Edge, works offline after installation and never sends the copy for you.

[English guide](docs/user/guide.md) · [Русское руководство](docs/user/guide.ru.md) · [Қазақша нұсқаулық](docs/user/guide.kk.md)

## Install

For a qualified release, follow the [installation steps](docs/user/guide.md#install). Verify the publisher before running Setup. Stop if the signature is missing or unexpected. Administrators can [prepare an offline installation](docs/admin/deployment.md#parameters-and-offline-installation).

## Protect your first document

1. Drag DOCX, XLSX, PPTX, text PDF, CSV or TXT into **Protect**, or paste text with Ctrl+V. The window accepts files up to 16 MiB and batches up to 300 files / 256 MiB.
2. Check names, organizations, contacts, identification numbers, financial details and contract terms. Select missed text and choose **Hide here** or **Hide everywhere**. Locked identifiers stay hidden.
3. Choose reversible or irreversible protection where available. Click **Protect**, compare the result and download the verified copy. Read it again before sharing.

## Bring the original data back

[Restore](docs/user/guide.md#restore) requires a reversible copy, the same computer and Windows account, an active matching record and permission. Keep the original. Deleting keys, revocation or expiry can prevent recovery. Reversible labels are pseudonymization.

## Limitations

- Output checks verify the changes you requested. They cannot detect every missed secret. Check initials, repeated labels, long names, tables and unlabeled numbers.
- Local models suggest people and organizations. Human-labeled tests (E1) include news. Calibrated AI labels (E1-AI) may share teachers with training. Self-reviewed references (R2) are diagnostic. On 40 Kazakh documents, 74 of 302 organizations remained partly or fully visible. Only 19 documents passed register-wide leakage checks. [Scope and measurements](docs/STATE.md#2-measurements).
- Version 1.39.0 upgrades multilingual organization detection (`xlmr-base-l12-org-v20-20261225`, `detection.v40`; [V20 study](docs/quality/ml/v20-multilingual-20261225/README.md)). Review organization names, roles and financial codes before sharing. File verification cannot detect every missed mention.
- Independent business-document quality for Kazakh and Russian identifiers, contacts, addresses and commercial terms remains `NOT_EVALUATED`. Do not assume news results transfer to contracts.
- Images are refused. Scans and embedded objects can leave gaps. PDF protection is irreversible. With incomplete coverage only verified extracted TXT can be released. Check [messages](docs/user/guide.md#messages) before proceeding.
- [Resumable folder export](docs/admin/deployment.md#resumable-folder-export) is experimental. One job of 100,000 small TXT and CSV files [completed with recovery](docs/quality/bulk-1.34.md#scale-and-recovery) on one workstation. Other formats were not tested at that scale.

## Documentation

- [User guide](docs/user/guide.md) ([на русском](docs/user/guide.ru.md), [қазақша](docs/user/guide.kk.md)) — installation, everyday use, folders, Explorer and Office, messages, removal.
- [For administrators](docs/admin/deployment.md) — enterprise deployment, organization policy, offline installation, data folders, updates, rollback, diagnostics, removal.
- [For developers](docs/developer/api.md) — programming interface, ML jobs, tests, artifact and source recovery.
- [Quality report](docs/quality/README.md) — real datasets, method, results.
- [Rules for contributors and AI agents](AGENTS.md) — the map of all project documents is in its section 2.

The detector uses [Microsoft Presidio](https://github.com/data-privacy-stack/presidio) recognizers and its anonymizer for rendering.

## Licensing

The [third-party notices](src/privacyguard/THIRD_PARTY_NOTICES.txt) identify the four derived model licences, training credits and upstream licence texts for runtime packages without separate licence files. Keep the runtime package metadata with the installation. This repository has no project-wide source licence from its owner. Distribution clearance remains open.
