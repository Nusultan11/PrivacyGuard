# PrivacyGuard Project State

**1.31.1 · development candidate · `detection.v34` (D-58, D-59)** — 2026-12-19. [Status definitions](QUALITY.md#1-status-vocabulary) · [Open work](ROADMAP.md) · [Deployment](admin/deployment.md)

Windows 10/11 x64, embedded Python 3.12.10. External dispatch **BLOCK**. Production signing, Windows reputation, independent security assessment, managed rollout and pilot remain **NOT_VERIFIED**. Hosted lifecycle checks use development credentials.

## 1. Functions and verification status

Status applies to the build and path exercised. For per-feature versions, negative tests and older environments see the [installed verification matrix](https://github.com/Nusultan11/PrivacyGuard/blob/0710cf9f91234d7d6d427dd5999d4b54b2c0b082/docs/STATE.md#1-functions-and-verification-status) or `git show 0710cf9:docs/STATE.md`.

| Area | Evidence and boundary |
| --- | --- |
| Local protection | `VERIFIED` installed intake, editable review, labels, confirmation, comparison, history and restoration. TXT, DOCX, XLSX, PPTX and CSV support reversible copies. PDF is irreversible. Partial coverage permits only verified TXT. [Format limits](ARCHITECTURE.md#5-document-processing) |
| Window | `VERIFIED` KK/RU/EN, keyboard and narrow layout on recorded flows. [Windows QA](quality/windows-1.20.md) · [review and identity checks](quality/stabilization-1.21.md) |
| Organization | `VERIFIED` profiles, dictionaries, restoration rights, audit, Explorer intake and window batches on tested configurations. Machine install, ACLs and rollback exercised on disposable runners. [Lifecycle evidence](quality/qa-1.22.md#release-qualification-for-1221). Real UAC, Outlook attachment drag and deployment agents remain open. |
| Folder command | Experimental. [Pilot](quality/bulk-pilot-1.25.0.json) and [recovery](quality/bulk-recovery-1.25.0.json) used synthetic TXT/CSV. 100,000 distinct files, reboot and disk exhaustion `NOT_VERIFIED`. |
| Research tools | `IMPLEMENTED` for intake, annotation, leakage checks, training and scoring. Consult [dataset roles](../evaluation/datasets.json) for eligibility. |

## 2. Measurements

- [V8 KazNERD regression](quality/ml/kk-org-v8-20261218/kaznerd-test.json) passed the v33 comparison on 10,770 samples. ORGANIZATION fully protected 590 → 589 of 681, overlap precision 85.49 → 85.59 %, exact F1 0.7471 → 0.7438. PERSON remained 999/1,032.
- [1.31.0 V8](quality/ml/kk-org-v8-20261218/) keeps the shipped V6f weights. Final v34 fully covers 184/241 organizations on fresh development R2 and 150/183 on Adilet. On official news, V6f covers 45/77 and C4 covers 52/77. C4 failed the precision and false positive criteria. These are diagnostic counts.
- **Diagnostic only.** Register-wide leakage checks retained **19/40** confirmation and **10/24** development documents. The full cohorts below cannot establish independent quality. [Intake, rejected retraining, overlap and decision](quality/ml/kk-org-v7-20261217/).
- [Kazakh organizations 1.30.0](quality/ml/kk-org-v7-20261217/) (application pipeline, `detection.v33`): fresh R2 confirmation (40 documents, 302 organizations, preregistered, scored once) residual 75 → 74, precision 79.0 → 80.2 %, FP 7.80 → 7.21 per 1,000 words, identity consistency 35.1 → 51.4 %, 0 linking merges; fresh R2 development residual 80 → 70 of 241, identity 36.7 → 59.4 %; E1 `kaznerd-test` fully hidden 86.80 → 86.64 %, precision 84.99 → 85.49 %; Adilet R2 residual 43 → 42, precision 92.4 → 97.6 %, identity 71 → 86 %; English and Russian cohorts identical.
- [Installed 1.31.1 TXT pipeline](quality/e2e-doc-quality-1.31.1.json) verified protection of 374/437 mentions against [370/437 on 1.30.0](quality/e2e-doc-quality-1.30.0.json) with the same 32 input hashes in order. The 63 residuals comprise 29 misses, 30 missed repeats and 4 incomplete boundaries. One document was unverified, so document leakage is unknown. Restoration was exact for all 31 applicable files.
- [Historical 1.30.0 subset](quality/e2e-doc-quality-1.30.0.json) against 1.29.0 cohorts improved from 296 to 298 of 362 verified-protected mentions. Fresh confirmation covered 72/75, restoration exact on 31/31. No extraction, write or verification failure observed.
- [AppContainer load](quality/ml/kk-org-v7-20261217/load-1.30.0.json), three interleaved runs against 1.29.0. Median analysis 20.72 → 21.29 s (200 prose rows), 25.34 → 25.29 s (5,000 Kazakh rows). Peak RSS 1,288 → 1,312 and 991 → 990 MiB respectively.
- [Historical measurements](https://github.com/Nusultan11/PrivacyGuard/blob/0710cf9f91234d7d6d427dd5999d4b54b2c0b082/docs/STATE.md#2-measurements) and [research records](quality/README.md) are specific to their corpora and versions. Human E1, calibrated E1-AI (possible teacher correlation) and self-verified R2 remain separate.

## 3. Test runs

- Windows passed 1,140 tests in 288.38 seconds on the source and tests committed as `782ba9f` with `--require-no-skips`, the fresh 1.31.1 installation, AppContainer and Docker image `sha256:d3ad6ed539d17dcb014c0077c2aceff4ababb1285ce6a745f205fd15da98db0e`.
- [V8 regression](quality/ml/kk-org-v8-20261218/regression.json) matched 1.30.0 on 578 Russian and English documents. The 1.31.0 installed TXT run restored 30/31 applicable copies exactly. One long organization exceeded the worker replacement limit. D-59 corrects the mapping in 1.31.1. In a fresh install, headless Edge masked the ministry name, email and a manual 216-character value. After cancellation and confirmation, the restored TXT matched the input bytes. No console, CSP or page errors were observed.
- Local Windows `ee2a3a1` passed 1,110 tests with `--require-no-skips` in a clean clone using a fresh 1.30.0 AppContainer installation and Docker worker `sha256:539d98c37b6ee36f97733d5d933b43cf9871006d1af5e1a8db5f66b93b25839a`.
- [Agent tooling](developer/api.md#8-development-mcp-servers) follow-up passed 18 standalone checks. Codex CLI 0.144.0 exposed seven Serena tools and Claude Code 2.1.337 connected on demand. Antigravity CLI 1.6.0 ACP returned seven tools in an isolated profile. Workspace-only loading remains `NOT_VERIFIED` because ACP started no server from the workspace file alone.
- 1.30.0 `930b313` passed hosted [Verify](https://github.com/Nusultan11/PrivacyGuard/actions/runs/50234503234) and [Qualify lifecycle](https://github.com/Nusultan11/PrivacyGuard/actions/runs/50234503300). Local Docker daemon unavailable during verification.
- Installed AppContainer 1.30.0 passed 81 product tests without skips. The window linked Kazakh spellings and inflected acronyms, excluded dates and titles, verified output and restored exactly without console/CSP errors. Invented input tests behavior only.
- [Earlier runs including failures and skips](https://github.com/Nusultan11/PrivacyGuard/blob/0710cf9f91234d7d6d427dd5999d4b54b2c0b082/docs/STATE.md#3-test-runs). Hosted 1.24.0 [Qualify failed](https://github.com/Nusultan11/PrivacyGuard/actions/runs/49629049706) at `single_instance_2`.

## 4. Limitations and blockers

- [Kazakh organizations](quality/ml/kk-org-v8-20261218/). Official news remains weak. The 23-document R2 cohort is consumed and only 21 documents pass the sample scan. The aggregate scores cover all 23. Independent confirmation remains NOT_EVALUATED. Kazakh business correspondence and contracts remain NOT_EVALUATED. Press release authorship and Wikipedia translation screening depend on source metadata.
- Irreversible copies made before 1.21 carry no marker: choosing an old reversible record of the same text and confirming can still restore them. Irreversible protection never withdraws the original document or restorable copies released earlier.
- Entity labels link spellings within one document only and conservatively: a short name that fits two people, a single word or initials alone keep their own number.
- A male and a female form of one name («Александр Ким», «Александра Ким») share a number, because the genitive of the first is spelled like the second; some declined spellings of one person («Сергей», «Сергея») keep separate numbers. Every label still restores its own spelling.
- Restore records made before 1.22 do not know label-like text of their original («Подпись: [ИМЯ-1]»): pasted text with such a label still asks to confirm the record, and confirming restores it as a value.
- A contract number is found only after a contract noun («договор», «контракт», «шарт», "contract", "agreement"); a bare identifier stays readable unless marked.
- In table cells, sheet names and Excel defined names a lower-case single word or a listed table word («Итого», "Total") is not taken as a name from the models; a capitalised single word is. Words glued by extraction are read with a blank between them (`unglue-v1`), so "SaparovaAigerim" is read as two words; a glued pair with fewer than three lower-case letters before the capital («McDonald») is not split.
- Verify initials, court names, informal organizations and long compounds manually. Independent E1 business-document quality for KZ/RU identifiers, contacts, addresses, commercial terms and names remains `NOT_EVALUATED`. Russian administrative R2 is diagnostic (115/120 acts share context with RusLawOD). [Earlier domain limitations](https://github.com/Nusultan11/PrivacyGuard/blob/0710cf9f91234d7d6d427dd5999d4b54b2c0b082/docs/STATE.md#4-limitations-and-blockers).
- Image files are refused. Scans, charts, diagrams, media, embedded objects, Excel formulas that refer to other files, sites or add-ins, PDF curves, annotations and layers are not read (verified TXT only); a value found outside a formula's string literal or in a sheet name gives TXT only. Stored formula results are removed (Excel recalculates them). Text drawn as shapes in a PDF is not text and is not found.
- PDF protection is irreversible; restoration works only in the same Windows account, for the profile's term (at most 365 days); there is no cross-user restoration.
- With a per-user installation an employee can change the program files in their own profile, so an organization policy is enforced against employees only with the machine-scope installation. Dictionary digests prevent reading the term list but not testing a guessed term.
- Rolling back to 1.22.0 or earlier after a later version protected a document makes the older version refuse the Vault («Хранилище PrivacyGuard недоступно») until the later one is reinstalled; nothing is lost. From 1.22.1 an older version opens the Vault and refuses only those documents (`VAULT_RECORD_NEWER`, D-52).
- A managed policy is valid for the version whose window wrote it and later ones; an earlier version refuses unknown categories and stops analysis. Machine deployment with a managed policy needs 1.22.1 or later (REL-03–05). Removing the machine installation leaves the managed policy in `%ProgramData%`.
- The release tests reconstruct both interruption points around the final rename and run an actual setup retry against them. A physical shutdown was not induced.
- A hard process kill between Vault enrollment and the history insert can leave encrypted values until expiry and startup purge. The history record is the commit point for Workspace restoration.
- The fail-closed writer never renames an Excel defined name: a real personal name there gives verified TXT only.
- Opening History unseals every record to show its name (about 0.5 s per 1,000 records on the QA host); finding a record by its labels no longer does (QA-07 of the [1.22 record](quality/qa-1.22.md)).
- `IbanRecognizer` keeps Presidio's internal 60 s timeout on one candidate of at most 34 characters; the scan itself is bounded by the 2 s fail-closed pass.

## 5. Model artifacts

Four pinned ONNX models cover PERSON (all languages plus an additional Kazakh route) and ORGANIZATION (overlapping Kazakh and Russian/English routes). [Routing and thresholds](ARCHITECTURE.md#73-routing) · [Model lineage, exposure, licences and digests](../evaluation/models.json) · [historical checkpoints, studies and unavailable artifacts](https://github.com/Nusultan11/PrivacyGuard/blob/0710cf9f91234d7d6d427dd5999d4b54b2c0b082/docs/STATE.md#5-model-artifacts).

- Kazakh PERSON continuation (2026-12-13). Private storage `models/checkpoints/kkp6-{control,expanded}-20261213/train/checkpoint-seed0` and `models/checkpoints/kkp6-expanded-20261213/export/int8-embeddings-per-row-latin-cyrillic`. [Receipts](quality/ml/kk-person-v6-20261212/) and [model register](../evaluation/models.json). Partial learning and reserve releases in [datasets.json](../evaluation/datasets.json).
- [V9 development](quality/ml/kk-org-v9-20261219/) retains V6f. Boundary ranking reduced residual organizations from 104 to 101 of 737 prepared KazNERD mentions. On filtered E1-AI official news it remained at 44 of 150. Earlier prepared AI development lines can omit uncertainty markers. Rejoin the original release or prepare again before scoring.
- [V10 out-of-fold replay](quality/ml/kk-org-v10-20261219/) retains V6f. Ten arms are rejected and stay in local research storage. The best gated arm saved 3 of 150 official-news residuals and 4 of 737 KazNERD residuals. It lost KazNERD and business-act precision.
- [V11 proposal verification](quality/ml/kk-org-v11-20261221/) retains V6f. Four verifiers and twelve development policies failed to establish a transferable precision gain. Guarded linear verification reduced E1-AI official-news residuals from 44 to 41 of 150 and raised precision from .8760 to .8788. E1 KazNERD precision fell from .8416 to .8383. The unscored gov.kz reserve has 17 protected two-pass R2 documents after one containment and two scope exclusions. Independent qualification remains `NOT_EVALUATED`.
- [V13 sequential transfer](quality/ml/kk-org-v13-20261221/) retains V6f in detection.v34. Compared with its matched Kazakh-only control, Russian and English source supervision improved one-to-one precision at equal KazNERD and E1-AI residual counts. Both continued encoders exceeded the shipped false-positive density and reduced precision. The multilingual arm changed KazNERD complete misses from 91 to 56 and precision from 84.03% to 78.36%. The V11 reserve remains unscored and independent qualification is `NOT_EVALUATED`.
- [V12 supervision audit](quality/ml/kk-org-v12-20261221/) reproduces the V11 application results. Most V6f misses on both development cohorts lacked an overlapping in-scope Kazakh model proposal. The refreshed corpus D passes current leakage and provenance checks. Frozen V6f identified 67 in-sample hard negatives on 54,872 human-labelled KazNERD training lines outside the V11 mining subset. All four provisional Adilet training acts were present in the prior raw archive, and gov.kz supplied development and confirmation intake only. V6f remains shipped and the V11 reserve remains unscored.
- Kazakh ORGANIZATION 1.31.0. The [register](../evaluation/models.json) records 16 rejected V8 arms, 16 ONNX exports and 10 PyTorch checkpoints verified in persistent storage. [Training records](quality/ml/kk-org-v8-20261218/runs.json).
- Kazakh ORGANIZATION 1.30.0 (2026-12-18): shipped `models/checkpoints/e5-small-kk-org-v6f-unglue-onnx-ce7555d1` (V6f weights from `e5-small-kk-org-v6f-pytorch-52621140`, `unglue-v1`); rejected `e5-small-kk-org-v7-onnx-474feee5` and `e5-small-kk-org-v7b-onnx-3540b08f`; V6f ONNX `e5-small-kk-org-v6f-onnx-3bddce83` kept for rollback (`superseded`). [Receipts](quality/ml/kk-org-v7-20261217/).

## 6. Backup

| Field | Value |
| --- | --- |
| Identifier | `kk-org-v8-1.31.1` |
| Commit | `782ba9f0500912062f7f56d7beb395756c4aabad` |
| Location | `G:\Мой диск\PrivacyGuard\backups\source` (`.zip`, `.zip.sha256`, `.meta.json`) |
| Restoration check | `backup-source` archived 391,199,746 bytes (SHA-256 `94bf4ae8e765ac9957d310cf52ff2402edad5429b3c33b8211720e3f3f33ce06`) and reproduced Git tree `debc397652e46f85082928efb0fc9bdffb69f603` including the executable mode of `tools/pre-commit` from the ZIP metadata. |

The earlier backup `kk-org-fresh-1.30.0` remains protected. See `git show 216d3fe:docs/STATE.md` for its verification details.

[Retention and removal ledger at 1.30.0](https://github.com/Nusultan11/PrivacyGuard/blob/0710cf9f91234d7d6d427dd5999d4b54b2c0b082/docs/STATE.md#6-backup) (also available offline via the Git command above). Retention protection covers all entries there, including older studies, experimental trees and backups.

Private data of the 1.30.0 cycle: Kazakh intake (raw pages, collected and pooled texts, annotation sheets and marks) `datasets/raw/kk-fresh-20261217/kk-fresh-20261217-intake.tar` (SHA-256 `6a98931c006f707951057a797147b574e91d6c56639884bf30e2286a5e18a6e6`), releases and inventories `datasets/processed/kk-fresh-20261217/`, checkpoints `models/checkpoints/e5-small-kk-org-v6f-unglue-onnx-ce7555d1` (production) and rejected `e5-small-kk-org-v7-onnx-474feee5`, `e5-small-kk-org-v7b-onnx-3540b08f`. Earlier: CAP volumes `datasets/raw/cap-us-court-20261214/` (12 archives, `SHA256SUMS`), R2 releases, inventories, raw cases and annotation lists `datasets/processed/cap-us-court-r2-20261214/`, recovered EUR-Lex proposals `datasets/processed/research/eurlex-en-court-recovery-20261214/`, per-sample evaluation backups `receipts/cap-us-court-20261214/`.

The v5 experimental working tree is in `experiments/v5-20261129/privacyguard-v5-development-worktree.zip` (SHA-256 `014f03679bc2fb0e4be1d76a567064332e0eab5f6ea7c3217af5e5cb785fac0a`). The private R2 release, inventory, raw acts, sheets and annotation rows of `kk-adilet-r2-20261204` are in persistent storage `datasets/processed/kk-adilet-r2-20261204/`.
