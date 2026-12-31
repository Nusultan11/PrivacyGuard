# PrivacyGuard Project State

**1.40.1 · development candidate · `detection.v40` (D-58–D-63)** — 2026-12-31. [Status definitions](QUALITY.md#1-status-vocabulary) · [Open work](ROADMAP.md) · [Deployment](admin/deployment.md)

Windows 10/11 x64, embedded Python 3.12.10. External dispatch **BLOCK**. Production signing, Windows reputation, independent security assessment, managed rollout and pilot remain **NOT_VERIFIED**. Hosted lifecycle checks use development credentials.

## 1. Functions and verification status

Status applies to the build and path exercised. For per-feature versions, negative tests and older environments see the [installed verification matrix](https://github.com/Nusultan11/PrivacyGuard/blob/0710cf9f91234d7d6d427dd5999d4b54b2c0b082/docs/STATE.md#1-functions-and-verification-status) or `git show 0710cf9:docs/STATE.md`.

| Area | Evidence and boundary |
| --- | --- |
| Local protection | `VERIFIED` installed intake, editable review, labels, confirmation, comparison, history and restoration. TXT, DOCX, XLSX, PPTX and CSV support reversible copies. PDF is irreversible. Partial coverage permits only verified TXT. [Format limits](ARCHITECTURE.md#5-document-processing) |
| Window | `VERIFIED` 1.32.0 redesign (D-60) and its 1.39.1 module split in KK/RU/EN, light and dark, keyboard and 375 px on recorded flows of an installed copy. Screen reader and axe-core `NOT_VERIFIED`. [Redesign checks](quality/windows-1.32.md) · [Windows QA](quality/windows-1.20.md) · [review and identity checks](quality/stabilization-1.21.md) |
| Backend reliability | `VERIFIED` 1.33.0 (D-61): cancellation, killed processes, damaged local storage, concurrent use and rollback to 1.32.0 on synthetic fixtures. Physical power loss, sleep and disk exhaustion in the window `NOT_VERIFIED`. [Defects, measurements and checks](quality/backend-1.33.md) |
| Organization | `VERIFIED` profiles, dictionaries, restoration rights, audit, Explorer intake and window batches on tested configurations. Machine install, ACLs and rollback exercised on disposable runners. [Lifecycle evidence](quality/qa-1.22.md#release-qualification-for-1221). Real UAC, Outlook attachment drag and deployment agents remain open. |
| Folder command | `VERIFIED` 1.34.0 (D-62) on synthetic fixtures: kills at every step, pause, missing, changed, locked, linked and added sources, a volume that is really full (hosted), damaged journal, jobs of 1.31.0–1.33.0, and 100,000 distinct TXT and CSV files on the installed worker of a shared workstation, resumed after three kills and one unplanned power-off with restart. Sleep, a dedicated host and Office or PDF files at that scale `NOT_VERIFIED`. [Defects, measurements and checks](quality/bulk-1.34.md) |
| Research tools | `IMPLEMENTED` for intake, annotation, leakage checks, training and scoring. Consult [dataset roles](../evaluation/datasets.json) for eligibility. |

## 2. Measurements

Retain V20. [V25](quality/ml/v25-20261229/README.md), [V26](quality/ml/v26-20261229/README.md), [V27](quality/ml/v27-20261230/README.md), [V28](quality/ml/v28-20261230/README.md), [V29](quality/ml/v29-20261230/README.md) and [V30](quality/ml/v30-20261230/README.md) remain research evidence. No independent original-file replacement decision. See [historical summaries](quality/README.md) and `git show 0bced88:docs/STATE.md`.

- **2026-12-29 · [Installed file privacy](quality/ml/file-privacy-20261229/README.md).** V20 and the three other shipped encoders remain under review. On 24 previously exposed R2 texts projected to TXT (19 source groups), the installed system fully covered 326/360 mentions with no literal residual for those mentions, versus 116/360 with rules alone. Potential leakage affected 14/23 positive documents versus 21/23. All 14 involved ORGANIZATION. Both arms restored 23 applicable files. The count replay reproduced every aggregate. The dirty source run is diagnostic only. No registered human_documents_v1 panel, no independent mixed-language or original-format privacy estimate, no reviewed-arm measurement. Independent qualification **NOT_EVALUATED**, external dispatch **BLOCK**.
- **Historical evidence correction.** [PERSON V8](quality/ml/person-v8-20261216/confirm-person-test-prec.json) already reported 43 ORGANIZATION mentions on the same MAPA digest as [V24](quality/ml/v24-multilingual-20261228/confirm-v24-test.json). This is historical E1 regression on two documents. The sentence interval cannot represent independent cases. On CUAD R2, [V18](quality/ml/v20-multilingual-20261225/confirm-v18-r2.json) to [V20](quality/ml/v20-multilingual-20261225/confirm-v20-xlmr-r2.json) ORGANIZATION document leaks increased from 9/17 to 11/17 despite higher overlap F1. Missing pairing prevents a paired inference. No new qualification or training-leakage conclusion follows.

Current detection is `detection.v40`. 1.39.1 is an engineering consolidation: its findings are byte-identical to 1.39.0 on the rule corpus (36,948 snapshot entries) and on every twentieth document with the packaged models (21,748 entries), so the 1.39.0 measurements below apply to it.

**V20 non-Kazakh ORGANIZATION encoder** `xlmr-base-l12-org-v20-20261225` (threshold `0.75`) against V18 `e5-small-l12-org-v18-20261223`. [Study, arms and rejected candidates](quality/ml/v20-multilingual-20261225/README.md) · [leakage audit](quality/ml/v20-multilingual-20261225/v20-scan-audit.json)

| Evidence | Cohort | Overlap F1 | Fully protected | False positives per 1,000 words |
| --- | --- | --- | --- | --- |
| Fresh E1-AI ([before](quality/ml/v20-multilingual-20261225/confirm-v18-e1ai.json), [after](quality/ml/v20-multilingual-20261225/confirm-v20-xlmr-e1ai.json)) | `ru-v20-confirm-e1ai-20261225` | 0.9282 → 0.9560 | 88.17 → 91.40 % | 2.28 → 1.14 |
| | `en-v20-confirm-e1ai-20261225` | 0.9401 → 0.9457 | 91.79 → 92.86 % | — |
| | `kk-v20-confirm-e1ai-20261225` | 0.7806 → 0.8445 | — | 7.25 → 4.92 |
| Human E1 ([before](quality/ml/v20-multilingual-20261225/confirm-v18-e1.json), [after](quality/ml/v20-multilingual-20261225/confirm-v20-xlmr-e1.json)) | `uner-en-ewt-test` | 0.7211 → 0.7337 | 62.62 → 64.49 % | 2.83 → 2.52 |
| | `uner-ru-pud-test` | 0.5212 → 0.5268 | 51.65 → 50.92 % | 9.76 → 8.96 |
| | `wnut17-test` | 0.4237 → 0.4825 | 31.74 → 44.78 % | 2.25 → 4.83 |
| R2 ([before](quality/ml/v20-multilingual-20261225/confirm-v18-r2.json), [after](quality/ml/v20-multilingual-20261225/confirm-v20-xlmr-r2.json)) | `cuad-contracts` | 0.7869 → 0.8471 | 83.33 % | 12.10 → 7.43 |
| | `ru-v18-biz-confirm` | 0.8247 → 0.9091 | 88.89 → 100 % | 25.97 → 19.48 |
| | `kk-v18-biz-confirm` | 0.8375 → 0.8913 | 88.89 → 98.15 % | 14.04 → 12.64 |

- `wnut17-test` trades precision (0.7473 → 0.5562) for coverage. Human E1, calibrated E1-AI (possible teacher correlation, `QR-15`) and self-verified R2 remain separate. Independent human E1 confirmation on business and legal text remains `NOT_EVALUATED`.
- [V21](quality/ml/v21-multilingual-20261226/README.md), [V22](quality/ml/v22-multilingual-20261227/README.md), [V23](quality/ml/v23-multilingual-20261228/README.md) and [V24](quality/ml/v24-multilingual-20261228/README.md) did not establish a replacement. Preserve all exposure corrections and exclusions.

- [Installed round trip](quality/ml/v20-multilingual-20261225/e2e-v20-installed-1.39.0.json): 60 of 60 fresh documents protected, verified under SR-04 (structure, not semantic completeness) and restored byte-exact.
- [AppContainer load](quality/ml/v20-multilingual-20261225/load-qr10-1.39.0.json), three interleaved runs against 1.38.1: 200 prose rows 24.43 → 35.19 s, peak RSS 1,227 → 1,635 MiB, model load 2.03 s, installed size +135.53 MiB. These measurements met the QR-07.4 resource limits.
- Earlier versions: [V19 rejection and 1.38.1](quality/ml/v19-multilingual-20261223/), [V18](quality/ml/v18-multilingual-20261223/), [V17 document-level repeats](quality/ml/kk-org-v17-20261223/), [V16](quality/ml/kk-org-v16-20261222/), [V15 Kazakh ORGANIZATION encoder](quality/ml/kk-org-v15-20261222/), [1.31.0](quality/ml/kk-org-v8-20261218/), [1.30.0](quality/ml/kk-org-v7-20261217/), [installed files 1.31.1](quality/e2e-doc-quality-1.31.1.json). Their figures are specific to their corpora and versions: [measurements up to 1.39.0](https://github.com/Nusultan11/PrivacyGuard/blob/bdf5a6c2db3f9d724ddb8164d3cfeee5f2835eda/docs/STATE.md#2-measurements), [up to 1.24.0](https://github.com/Nusultan11/PrivacyGuard/blob/0710cf9f91234d7d6d427dd5999d4b54b2c0b082/docs/STATE.md#2-measurements), [research records](quality/README.md).

## 3. Test runs

- 1.40.1 (Linux x86-64 development VM, Python 3.12.16). Resolved SR-04 `OUTPUT_UNVERIFIED` and `OUTPUT_UNSUPPORTED` on complete Kazakh/multilingual PDFs and hardened SR-04 PDF verification: `_write_pdf` redacts by exact `rawdict` character coordinates (matching `_extract_pdf.py`) with `_trim_redact_rect` trimming redaction boxes against kept glyph boxes so tightly-spaced adjacent lines and kerned glyphs are preserved 100%, removes `/Catalog /Lang` cleanly alongside `/StructTreeRoot`, `/MarkInfo` and `/StructParents`, `_extract_pdf.py` accepts explicit PDF `/Lang null`, and `_render` clears `"language"`. `_verify_pdf` enforces exact page-inventory equality, exact per-page non-whitespace text transformation (rejecting blank/wiped output, dropped unmodified text, unexpected edits, cross-page misplaced secrets, single-token partial-span leaks, wrong-occurrence removal, and tampered unedited PDFs), and kept-block bounding-box containment (catching wrong-occurrence removal even on identical-only blocks). Regression and adverse tests in `tests/test_documents.py` and `tests/test_product.py` passed 41/41 PDF tests (1 skipped requiring `PRIVACYGUARD_TEST_IMAGE`). Full non-worker suite on Linux (`pytest -q -ra -m 'not docker_worker'`): 1,254 passed, 25 Windows-only skips, 2 Linux-environment DPAPI failures (`test_developer_example_runs` `WindowsKeyStore` `KEY_UNAVAILABLE`, `test_the_command_explains_every_outcome` Windows DPAPI). `evaluation/detection_snapshot.py --rules-only` produced byte-identical output against `71768c8` on 37,696 cases (SHA-256 `a90b2c8c59ae022d45e17841d07958e98a472a29739408f04d419d2b9975ec81`); `evaluation/provenance.py check` passed (`PASS`, packaged models unchanged). Windows AppContainer installed checks (`PRIVACYGUARD_RUNTIME`, fresh `installer/install.ps1`, `QR-09` window flows), real Linux Docker worker tests (`-m docker_worker`, blocked by VM `/sys/class/net/sit0` isolation self-check), re-verification of the 3 local V16 Kazakh PDFs (absent from remote Linux VM), and Windows `backup-source` remain `NOT_VERIFIED` until run on the Windows workstation.

- 2026-12-31, Windows development checkout, changes in `bc673ab` with concurrent uncommitted evaluation work. Fresh scratch runtime and rebuilt Docker worker. Full `pytest -q -ra --require-no-skips` passed 1,332 tests in 615.84 s. Production provenance passed. Structurizr validate and inspect passed the complete DSL. No release claim.
- Clean detached `bc673ab` reproduced tree `941609b036bbd7bbf6704efb9df4cc84dd9d2d98`. Kaggle and Colab data-only bundles matched byte-for-byte (1,208,220 bytes, SHA-256 `618aec47b8f1b95988299833416bc9c8d77c48b90099f949aa8c1bdd74b80784`). Hosted dispatch, accelerator allocation, provider recovery and GitHub restore of the new changes remain NOT_VERIFIED.
- The final standalone checks for skill routing, governance references and MCP configuration passed 23 tests, including two added after full-suite collection. Client configuration drift checks passed for Codex and Antigravity. Claude uses the AGENTS import. Live skill selection in fresh sessions across all three clients remains NOT_VERIFIED.

- **2026-12-29 · evaluation tooling, no product change.** Fresh 1.40.0 scratch install with AppContainer and Docker, full suite 1,277 passed without skips before new test collection. Separate overlapping runs passed 334 ML/provenance tests and 17 final file-evaluation tests without skips. Installed blind-packet intake rejected incomplete reviews. [Eight historical originals](quality/ml/file-privacy-20261229/originals.json) yielded five partial TXT outputs and three blocked PDF exports. No original-format success or human qualification. Production provenance passed. No new release claim.

- 1.40.0, Windows x64. [Window, detection and development checks](quality/window-1.40.md). Both workers, installed runtime, 1,273 passed without skips. Filtered review, manual edits, history, confirmed restoration and batch checks passed in three languages. Limited NVDA keyboard interaction only. Spoken output, full WCAG conformance, physical scaling and fresh Claude Code and Antigravity inference remain `NOT_VERIFIED`. Codex selected public reference search. Aggregate routing varied and unattended indexing was denied. No quality or distribution status change.

For earlier test runs, environments, failures and skips use `git show 0bced88:docs/STATE.md` §3.

## 4. Limitations and blockers

- **Production BLOCK.** [QR-12](QUALITY.md#qr-12-release-criteria) lacks the independent assessment, trusted distribution, enterprise, accessibility and pilot evidence. Repeat the [bulk recovery qualification](quality/bulk-1.34.md#scale-and-recovery) on a dedicated host with Office and PDF.
- **Independent recognition NOT_EVALUATED.** Prioritize [original-file intake](quality/ml/file-privacy-20261229/README.md#one-use-decision). Keep the human reserve, DBT and HMT inventories blind. Resolve original PDF refusals including Kazakh OUTPUT_UNVERIFIED before claiming coverage. Require rights-cleared KK/RU/EN/mixed finance, business, administration and law originals, source-disjoint double review and adjudication. Keep previously scored UNER PUD out of selection and all six colliding CAP groups out of fitting. Earlier unscheduled experiments and follow-ups remain in `git show 0bced88:docs/ROADMAP.md`.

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
- A hard process kill while protecting leaves encrypted values until a start or History view at least one hour later removes them (D-61). Values left by versions before 1.33.0 stay until expiry. The history record is the commit point for Workspace restoration.
- The fail-closed writer never renames an Excel defined name: a real personal name there gives verified TXT only.
- Opening History unseals every record to show its name (about 0.5 s per 1,000 records on the QA host); finding a record by its labels no longer does (QA-07 of the [1.22 record](quality/qa-1.22.md)).
- `IbanRecognizer` keeps Presidio's internal 60 s timeout on one candidate of at most 34 characters; the scan itself is bounded by the 2 s fail-closed pass.

## 5. Model artifacts

Four pinned ONNX models cover PERSON (all languages plus an additional Kazakh route) and ORGANIZATION (overlapping Kazakh and Russian/English routes). [Routing and thresholds](ARCHITECTURE.md#73-routing) · [Model lineage, exposure, licences and digests](../evaluation/models.json) · [historical checkpoints, studies and unavailable artifacts](https://github.com/Nusultan11/PrivacyGuard/blob/0710cf9f91234d7d6d427dd5999d4b54b2c0b082/docs/STATE.md#5-model-artifacts).

| Model | Route | State |
| --- | --- | --- |
| `xlmr-base-l12-org-v20-20261225` (`224c390d…`, 290.84 MB, threshold 0.75) | ORGANIZATION, Russian and English | Shipped since 1.39.0. Rollback: V18 `e5-small-l12-org-v18-20261223` (`f5fada70…`), weights also in `e471677` |
| `e5-small-l12-kk-org-v15-20261222` (`04d22172…`, threshold 0.80) | ORGANIZATION, Kazakh | Shipped since 1.35.0. Rollback: V6f `models/checkpoints/e5-small-kk-org-v6f-unglue-onnx-ce7555d1` |
| `e5-small-person-v8-prec-20261216` (`2a977718…`) | PERSON, all languages | Shipped since 1.26.0 (`detection.v29`) |
| `e5-small-person-v6-expanded-20261213` | PERSON, additional Kazakh route | Shipped since 1.17.0 ([receipts](quality/ml/kk-person-v6-20261212/)) |

- Check individual rejected and superseded V7–V22 candidates against `models/checkpoints/` and [models.json](../evaluation/models.json). The rejected V19 weights remain recoverable from `b6133d5`.
- Training corpora: `datasets/processed/v24-unified-corpus-20261228.tar.gz` (SHA-256 `6846837e…`, `LOCATION`-complete across all 14 complete training datasets), `datasets/processed/v22-unified-corpus-20261227.tar.gz` (SHA-256 `a1e9e854…`), `datasets/processed/v21-unified-corpus-20261226.tar.gz` (SHA-256 `143af5d3…`), `datasets/processed/v20-unified-corpus-20261225.tar.gz` (SHA-256 `1f7e6f1e…`) and `datasets/processed/v18-unified-corpus-20261223.tar.gz` (SHA-256 `1e5653ea…`).
- Every V15–V24 confirmation cohort (including `mapa-en-test` consumed in V24) is consumed, the V11 reserve `kk-confirm-news-r2-20261221` included. They stay protected from learning and cannot confirm another model. The 38-document 4-language human annotation-ready reserve `v21-human-reserve-20261226` remains untouched in `datasets/processed/v21-human-reserve-20261226/` (`NOT_EVALUATED`).
- [Outcome, digests and storage of every cycle up to V20](https://github.com/Nusultan11/PrivacyGuard/blob/bdf5a6c2db3f9d724ddb8164d3cfeee5f2835eda/docs/STATE.md#5-model-artifacts).

### Research storage audit · 2026-12-31

- All 113 [registered releases](../evaluation/datasets.json) at `bc673ab` matched Drive metadata by unique path and SHA-256 with owner-only file permissions (49 URL-backed, 64 private). Checked the mount and remote metadata without reading reserve text or annotations. Full independent restore of all datasets remains NOT_VERIFIED.
- [Drive recovery receipt](quality/research-storage-20261231.json) and [model pins](../evaluation/research_models.json). Nine V28–V30 research bundles remain rejected. Drive holds 28 unique objects and nine manifests. Verified owner-only access and server hashes, reconstructed every bundle and checked provenance. Removed 32 matching workstation files (1,810,315,486 bytes). Restore by digest to the former staging path for authorized replay. Pruned two expired cache files (15,501,618 bytes) after checking both against registered Drive hashes.
- Retain unclassified provider outputs, local research and historical backups pending per-artifact rights, references and recovery checks. Of 32 registered local research directories checked, 23 older bundles failed current deployability checks. No cloud authorization inferred. Protect earlier studies, private staging, active worktrees, installed assets and shared caches. The project research roots inventoried before cleanup included 79,596,871,159 logical bytes across eight scratch roots and 35,515,072,141 in Kaggle staging. Counts include environment files and worktrees and do not estimate reclaimable space. Full historical consolidation remains NOT_VERIFIED.

## 6. Backup

Use [Git recovery](developer/api.md#source-recovery) for new releases. Preserve the following historical records and archives. No release or tag in this governance change.

| Field | Value |
| --- | --- |
| Identifier | `v24-multilingual-1.39.2` |
| Commit | `9e483ff1c275c5e1180370718fe504491e27f191` |
| Location | `G:\Мой диск\PrivacyGuard\backups\source` (`.zip`, `.zip.sha256`, `.meta.json`) |
| Restoration check | `backup-source` archived 605,434,010 bytes (SHA-256 `dd7c115317e80541d64686f651d5f44297b43b6c54aa12b17d00746e52bc7de1`) and reproduced Git tree `5c6c464b0909caacc0d1c6c620242e3bf7756321` verbatim. |

The previous backups `window-1.40.0` (commit `d18aad2`), `app-privacy-1.39.3` (commit `eed4610`) and `v23-multilingual-1.39.2` (commit `1d4c57b`) remain protected.

The earlier backups `v22-multilingual-1.39.2` (commit `106fa1b`), `export-1.39.2` (commit `578f5b3`), `v21-multilingual-1.39.1` (commit `4ec72d1`), `consolidation-1.39.1` (commit `2aad19b`), `v20-multilingual-1.39.0` (commit `1cad3f8`), `v19-stabilized-1.38.1` (commit `5c5968f`), `kk-org-v15-1.35.0-ext` (commit `a224bd2`), `kk-org-v8-1.31.1` (commit `782ba9f`) and `kk-org-fresh-1.30.0` remain protected. See `git show 216d3fe:docs/STATE.md` for `1.30.0` verification details.

[Retention and removal ledger at 1.30.0](https://github.com/Nusultan11/PrivacyGuard/blob/0710cf9f91234d7d6d427dd5999d4b54b2c0b082/docs/STATE.md#6-backup) (also available offline via the Git command above). Retention protection covers all entries there, including older studies, experimental trees and backups.

Private data of the 1.30.0 cycle: Kazakh intake (raw pages, collected and pooled texts, annotation sheets and marks) `datasets/raw/kk-fresh-20261217/kk-fresh-20261217-intake.tar` (SHA-256 `6a98931c006f707951057a797147b574e91d6c56639884bf30e2286a5e18a6e6`), releases and inventories `datasets/processed/kk-fresh-20261217/`, checkpoints `models/checkpoints/e5-small-kk-org-v6f-unglue-onnx-ce7555d1` (production) and rejected `e5-small-kk-org-v7-onnx-474feee5`, `e5-small-kk-org-v7b-onnx-3540b08f`. Earlier: CAP volumes `datasets/raw/cap-us-court-20261214/` (12 archives, `SHA256SUMS`), R2 releases, inventories, raw cases and annotation lists `datasets/processed/cap-us-court-r2-20261214/`, recovered EUR-Lex proposals `datasets/processed/research/eurlex-en-court-recovery-20261214/`, per-sample evaluation backups `receipts/cap-us-court-20261214/`.

The v5 experimental working tree is in `experiments/v5-20261129/privacyguard-v5-development-worktree.zip` (SHA-256 `014f03679bc2fb0e4be1d76a567064332e0eab5f6ea7c3217af5e5cb785fac0a`). The private R2 release, inventory, raw acts, sheets and annotation rows of `kk-adilet-r2-20261204` are in persistent storage `datasets/processed/kk-adilet-r2-20261204/`.
