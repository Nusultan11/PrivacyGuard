# PrivacyGuard Project State

**1.39.2 · development candidate · `detection.v40` (D-58–D-63)** — 2026-12-27. [Status definitions](QUALITY.md#1-status-vocabulary) · [Open work](ROADMAP.md) · [Deployment](admin/deployment.md)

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
- **V21 evaluation expansion & rejected candidates ([V21 study](quality/ml/v21-multilingual-20261226/README.md) · [leakage audit](quality/ml/v21-multilingual-20261226/v21-scan-audit.json)):** admitted two new human E1 sets (`tweebank-ner-test` 1,194 eligible tweets: V20 ORG F1 `0.5709`, Full `45.6%`, PER Full `68.4%`; `redocred-en-test` 445 eligible Wikipedia docs, `en-wikipedia` disclosed: V20 ORG F1 `0.7809`, Full `67.0%`, PER Full `83.8%`), three fresh isolated V21 E1-AI cohorts (`kk-v21-confirm-e1ai-20261226` V20 ORG F1 `0.7401`; `ru-v21-confirm-e1ai-20261226` `0.9774`; `en-v21-confirm-e1ai-20261226` `0.9327`), and a protected 38-document 4-language human annotation-ready reserve (`v21-human-reserve-20261226`, `NOT_EVALUATED`). Four V21 candidates (`e5-base-l12-org-v21-20261226`, dynamic `MatMul` `QUInt8`/`QInt8` failing the 99% parity gate at `93.11%`/`85.31%`, and `xlmr-base-l12-org-v21-20261227@0.60` failing frozen Russian/Tweebank confirmation guards despite `+3.94 pp` on `redocred-en-test` and `+2.78 pp` on `en-v21-confirm-e1ai`) were rejected; shipped V20 (`detection.v40`) is retained.
- **V22 controlled ablations, confirmation expansion & rejected candidate ([V22 study](quality/ml/v22-multilingual-20261227/README.md) · [leakage audit](quality/ml/v22-multilingual-20261227/v22-scan-audit-final.json)):** isolated the V21 regression via a 3-arm Kaggle T4 ablation (`controlled-ablations.json`: V21 tripled `ru-ai-complete-v3` to `60k × 3` with `partial_weight=0.70` and `uppercase_prob=0.0`, degrading human Russian precision `-6.62 pp` and English dev sets, whereas full eligible `ru-ai-complete-v3 × 1` achieved the best objective `0.6666`). Admitted untouched Human E1 `wnut16-test` (3,836 eligible tweets: V20 ORG F1 `0.5973`, Full `59.38%`, PER Full `70.69%`) and three fresh isolated V22 E1-AI cohorts (`kk-v22-confirm-e1ai-20261227` V20 ORG F1 `0.8965`; `ru-v22-confirm-e1ai-20261227` `0.7700`; `en-v22-confirm-e1ai-20261227` `0.9210`). Candidate `xlmr-base-l12-org-v22-20261227@0.75` (`99.75%` ONNX parity) gained on `redocred-en-test` (`+1.53 pp`, 95% CI `[+0.01, +3.16]`) and fresh V22 E1-AI (`ru +2.29 pp`, `en +1.99 pp`, both `1.00` precision) and avoided V21's `tweebank-ner-test`/`uner-ru-pud-test` regressions, but was **rejected** under frozen acceptance rules due to statistically significant regressions on `wnut16-test` (`-2.18 pp`, 95% CI `[-3.97, -0.29]`) and R2 business references (`ru-v18-biz -7.76 pp`, `en-v18-biz -4.72 pp`). Shipped V20 (`detection.v40`) is retained; `v21-human-reserve-20261226` remains untouched (`NOT_EVALUATED`).
- [Installed round trip](quality/ml/v20-multilingual-20261225/e2e-v20-installed-1.39.0.json): 60 of 60 fresh documents protected, verified under SR-04 (structure, not semantic completeness) and restored byte-exact.
- [AppContainer load](quality/ml/v20-multilingual-20261225/load-qr10-1.39.0.json), three interleaved runs against 1.38.1: 200 prose rows 24.43 → 35.19 s, peak RSS 1,227 → 1,635 MiB, model load 2.03 s, installed size +135.53 MiB. All are within `QR-10`.
- Earlier versions: [V19 rejection and 1.38.1](quality/ml/v19-multilingual-20261223/), [V18](quality/ml/v18-multilingual-20261223/), [V17 document-level repeats](quality/ml/kk-org-v17-20261223/), [V16](quality/ml/kk-org-v16-20261222/), [V15 Kazakh ORGANIZATION encoder](quality/ml/kk-org-v15-20261222/), [1.31.0](quality/ml/kk-org-v8-20261218/), [1.30.0](quality/ml/kk-org-v7-20261217/), [installed files 1.31.1](quality/e2e-doc-quality-1.31.1.json). Their figures are specific to their corpora and versions: [measurements up to 1.39.0](https://github.com/Nusultan11/PrivacyGuard/blob/bdf5a6c2db3f9d724ddb8164d3cfeee5f2835eda/docs/STATE.md#2-measurements), [up to 1.24.0](https://github.com/Nusultan11/PrivacyGuard/blob/0710cf9f91234d7d6d427dd5999d4b54b2c0b082/docs/STATE.md#2-measurements), [research records](quality/README.md).

## 3. Test runs

- 1.39.2 (`578f5b3`, D-63) export checks on Windows x64. The earlier ZIP contained a test address in the central directory and report. With the 1.39.1 scripts, Edge denied a download while the page announced a save. Batch numbers now replace source paths, including in failed and duplicate rows. Local history and the list retain their original purpose. The browser alone reports the final download outcome.
- Fresh scratch install, Edge 159.0.4402.78, 375 px, reduced motion, RU/KK/EN. Allowed and denied downloads, cancelled click by keyboard, interrupted transfer (length mismatch), simulated permission error, retry and double activation (one GET) passed without console or CSP errors. Reversible TXT restored byte-for-byte. Irreversible TXT, individual batch results, ZIP, audit CSV and both policy exports downloaded. All three ZIPs passed CRC, CSV-to-entry matching and checks for the test address and source-only multilingual names. Physical disk exhaustion and screen reader use remain `NOT_VERIFIED`.
- The clean candidate's `evaluation/detection_snapshot.py --rules-only` produced byte-identical output with `9ef5f1c` and `578f5b3` on the same 37,032 cases (SHA-256 `8a7701003b0433926f5454612079b3a3768fc8c952c2f0fd39de52dbd4484278`). Detector sources and packaged models are unchanged. This is functional evidence only. Structurizr validate and inspect exited 0.

- 1.39.1 (`f5eabfa`) passed 1,244 tests in 258 seconds (five parallel parts) in a clean worktree with `--require-no-skips`, `-m 'not docker_worker'` and a fresh scratch installation, and the 14 Docker worker tests with an image built from the same sources. The 1.39.0 baseline passed 1,243 tests under the same conditions. Two independent unsigned release builds were byte-identical.
- Installed 1.39.1: update over 1.39.0, refused downgrade and removal with kept data in a scratch folder without shortcuts. Its window protected and restored a TXT file in KK/RU/EN, with the dark theme and 375 px checked in RU/EN, without console or CSP errors. Batch, history, administration and settings flows passed on the source tree with the installed 1.39.0 worker, not in the installed copy. Machine scope, shortcuts and Explorer entries were not repeated.
- 1.39.0 passed 1,246 tests in 657.69 seconds with `--require-no-skips`, `-m 'not docker_worker'` and a fresh scratch installation. The 14 Docker worker tests were not run.
- [Agent tooling](developer/api.md#8-development-mcp-servers) follow-up passed 18 standalone checks. Codex CLI 0.144.0 exposed seven Serena tools and Claude Code 2.1.337 connected on demand. Antigravity CLI 1.6.0 ACP returned seven tools in an isolated profile. Workspace-only loading remains `NOT_VERIFIED` because ACP started no server from the workspace file alone.
- 1.30.0 `930b313` passed hosted [Verify](https://github.com/Nusultan11/PrivacyGuard/actions/runs/50234503234) and [Qualify lifecycle](https://github.com/Nusultan11/PrivacyGuard/actions/runs/50234503300). Local Docker daemon unavailable during verification.
- Earlier runs including failures and skips: [1.30.0–1.38.1](https://github.com/Nusultan11/PrivacyGuard/blob/bdf5a6c2db3f9d724ddb8164d3cfeee5f2835eda/docs/STATE.md#3-test-runs), [before 1.30.0](https://github.com/Nusultan11/PrivacyGuard/blob/0710cf9f91234d7d6d427dd5999d4b54b2c0b082/docs/STATE.md#3-test-runs). Hosted 1.24.0 [Qualify failed](https://github.com/Nusultan11/PrivacyGuard/actions/runs/49629049706) at `single_instance_2`.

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
| `e5-small-person-v5c-20261211` | PERSON, all languages | Shipped since 1.16.0 |
| `e5-small-person-v6-expanded-20261213` | PERSON, additional Kazakh route | Shipped since 1.17.0 ([receipts](quality/ml/kk-person-v6-20261212/)) |

- Rejected and superseded candidates of V7–V22 stay in `models/checkpoints/` and in [models.json](../evaluation/models.json). The rejected V19 weights remain recoverable from `b6133d5`.
- Training corpora: `datasets/processed/v22-unified-corpus-20261227.tar.gz` (SHA-256 `a1e9e854…`), `datasets/processed/v21-unified-corpus-20261226.tar.gz` (SHA-256 `143af5d3…`), `datasets/processed/v20-unified-corpus-20261225.tar.gz` (SHA-256 `1f7e6f1e…`) and `datasets/processed/v18-unified-corpus-20261223.tar.gz` (SHA-256 `1e5653ea…`).
- Every V15–V22 confirmation cohort is consumed, the V11 reserve `kk-confirm-news-r2-20261221` included. They stay protected from learning and cannot confirm another model. The 38-document 4-language human annotation-ready reserve `v21-human-reserve-20261226` remains untouched in `datasets/processed/v21-human-reserve-20261226/` (`NOT_EVALUATED`).
- [Outcome, digests and storage of every cycle up to V20](https://github.com/Nusultan11/PrivacyGuard/blob/bdf5a6c2db3f9d724ddb8164d3cfeee5f2835eda/docs/STATE.md#5-model-artifacts).

## 6. Backup

| Field | Value |
| --- | --- |
| Identifier | `export-1.39.2` |
| Commit | `578f5b3e5945b8cba1ee5d05297b63ac40c5c828` |
| Location | `G:\Мой диск\PrivacyGuard\backups\source` (`.zip`, `.zip.sha256`, `.meta.json`) |
| Restoration check | `backup-source` archived 604,696,809 bytes (SHA-256 `7a9012dfdf10d9276e999adbe28165221fb1f0d3608099ed22ca74bbc0435da4`) and reproduced Git tree `4e5eff704abc570419ad663423389e5453886ab6` verbatim. `restore-source` reproduced all 2,007 files byte-for-byte. |

The earlier backups `v21-multilingual-1.39.1` (commit `4ec72d1`), `consolidation-1.39.1` (commit `2aad19b`), `v20-multilingual-1.39.0` (commit `1cad3f8`), `v19-stabilized-1.38.1` (commit `5c5968f`), `kk-org-v15-1.35.0-ext` (commit `a224bd2`), `kk-org-v8-1.31.1` (commit `782ba9f`) and `kk-org-fresh-1.30.0` remain protected. See `git show 216d3fe:docs/STATE.md` for `1.30.0` verification details.

[Retention and removal ledger at 1.30.0](https://github.com/Nusultan11/PrivacyGuard/blob/0710cf9f91234d7d6d427dd5999d4b54b2c0b082/docs/STATE.md#6-backup) (also available offline via the Git command above). Retention protection covers all entries there, including older studies, experimental trees and backups.

Private data of the 1.30.0 cycle: Kazakh intake (raw pages, collected and pooled texts, annotation sheets and marks) `datasets/raw/kk-fresh-20261217/kk-fresh-20261217-intake.tar` (SHA-256 `6a98931c006f707951057a797147b574e91d6c56639884bf30e2286a5e18a6e6`), releases and inventories `datasets/processed/kk-fresh-20261217/`, checkpoints `models/checkpoints/e5-small-kk-org-v6f-unglue-onnx-ce7555d1` (production) and rejected `e5-small-kk-org-v7-onnx-474feee5`, `e5-small-kk-org-v7b-onnx-3540b08f`. Earlier: CAP volumes `datasets/raw/cap-us-court-20261214/` (12 archives, `SHA256SUMS`), R2 releases, inventories, raw cases and annotation lists `datasets/processed/cap-us-court-r2-20261214/`, recovered EUR-Lex proposals `datasets/processed/research/eurlex-en-court-recovery-20261214/`, per-sample evaluation backups `receipts/cap-us-court-20261214/`.

The v5 experimental working tree is in `experiments/v5-20261129/privacyguard-v5-development-worktree.zip` (SHA-256 `014f03679bc2fb0e4be1d76a567064332e0eab5f6ea7c3217af5e5cb785fac0a`). The private R2 release, inventory, raw acts, sheets and annotation rows of `kk-adilet-r2-20261204` are in persistent storage `datasets/processed/kk-adilet-r2-20261204/`.
