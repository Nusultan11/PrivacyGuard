# PrivacyGuard Release History

Type: historical. This page records completed stages, their recorded results, and the location of their evidence. Nothing here is a requirement. Current rules are listed in [AGENTS.md §2](../../AGENTS.md#2-governing-documents); the current state is in [STATE.md](../STATE.md).

## Archive rules

- Files in [reports/](reports/) are the original stage reports, written in Russian. They are frozen; only their links were repaired when they were moved here. Contracts described in them were consolidated into the active English specifications; where they differ, the active specifications describe the current system.
- Files in [evidence/](evidence/) are the original machine-readable results. They are unchanged.
- Measurements of stages 3–13 on synthetic or unadmitted corpora are diagnostics under the evidence rule introduced in 1.0 ([`QR-01`](../QUALITY.md#qr-01-admissible-recognition-evidence), [`QR-02`](../QUALITY.md#qr-02-synthetic-data)). They are recorded as measured, including failed thresholds, and are not quality evidence.
- The Russian-language specifications that preceded this documentation (ARCHITECTURE, security model, policies, QUALITY, STATE, ROADMAP, AGENTS) are available in Git at commit `3e51311`.

## Stage summary

| Stage | Version | Commit | Result | Report | Evidence |
| --- | --- | --- | --- | --- | --- |
| 1. Architecture and foundation | 0.1.0 | `87f0b39` | Specification, C4 model, Python package, source-text contract | — | — |
| 2. Presidio and base detection | 0.2.0 | `0038370` | Local Presidio rule engine with `NoOpNlpEngine` | — | — |
| 3. KK/RU/EN validation and policies | 0.3.0 | `112d535` | Validators, language rules, profiles `strict`, `financial_analysis`, `basic_pii` | [stage3-evaluation.md](reports/stage3-evaluation.md) | `evaluation/stage3-holdout.jsonl` (removed; in Git before `ecb3e20`) |
| 4. Documents | 0.4.0 | `b9cbb00` | PDF, DOCX, XLSX, CSV extraction in an isolated Docker worker, DocumentIR, coverage | [stage4-documents.md](reports/stage4-documents.md) | — |
| 5. Pseudonymization and Vault | 0.5.0 | `f1c9e64` | Scoped SQLite Vault, ACL, epochs, DPAPI keys, restoration | [stage5-vault.md](reports/stage5-vault.md) | — |
| 6. Secure computation | 0.6.0 | `23b2c68` | Decimal operations over registered table cells | [stage6-computation.md](reports/stage6-computation.md) | — |
| 7. LLM Gateway | 0.7.0, 0.7.1 | `dbba692`, `28d8fd9` | Operator console, Security Gate, permits, durable job journal, mock provider, restricted HTTPS adapter (closed) | [stage7-gateway.md](reports/stage7-gateway.md) | — |
| 8. Performance | 0.8.0 | `4916325` | `LocalBatch` up to 100,000 records | [stage8-performance.md](reports/stage8-performance.md) | [stage8-results.json](evidence/stage8-results.json) |
| 9. Stabilization and acceptance | 0.9.0 | `e4c898f` | Acceptance matrix, external text controls | [stage9-acceptance.md](reports/stage9-acceptance.md) | [stage9-detection.json](evidence/stage9-detection.json), [stage9-independent.json](evidence/stage9-independent.json), [stage9-load.json](evidence/stage9-load.json) |
| 10. Final audit and agent interface | 0.10.0 | `e4f0fe5` | Public plan skill for Claude Code and Codex; `pymupdf-lite` 2.1 | [release-acceptance.md](reports/release-acceptance.md) | [release-detection.json](evidence/release-detection.json), [release-load.json](evidence/release-load.json) |
| 11. Detection improvement | 0.10.1 | `3bc6932` | Search normalization with source coordinates; `detection.v2` | [detection-quality.md](reports/detection-quality.md) | [detection-quality-results.json](evidence/detection-quality-results.json), [detection-quality-load.json](evidence/detection-quality-load.json) |
| 12. Independent profile checks | 0.10.2 | `a09276a` | Phone and SNILS fixes; `detection.v3` | [stage12-acceptance.md](reports/stage12-acceptance.md) | [stage12-results.json](evidence/stage12-results.json), [stage12-load.json](evidence/stage12-load.json) |
| 13. Error analysis | 0.10.3 | `845d54a` | Unicode composition, spaced e-mail, passport series and number; `detection.v4` | [error-analysis.md](reports/error-analysis.md) | [stage13-results.json](evidence/stage13-results.json) |
| 14. Product 1.0 | 1.0.0 | `c910edc` | Desktop application, AppContainer worker, Presidio Anonymizer, verified writing, review, restoration, history, real-data evaluation; `detection.v5` | [STATE.md](../STATE.md), [quality report](../quality/README.md) | [quality/](../quality/) |

## Stage records

### Stage 7 — LLM Gateway (0.7.1)

- The local chain combines verified extraction, detection, Vault, Security Gate, a single-use provider worker, response validation, and restoration under current rights. `privacyguard-chat` runs in an interactive Windows session with one regular round and a second round for a preselected computation.
- Outbound content is limited to approved literals, numbered references, and structural fields of the closed protocol. A permit binds exact bytes, route, document version, rights, and policy. A durable reservation prevents a resend after a failure or a data-only restore.
- Recorded checks: 246 tests without skips on Windows with Linux Docker; one and two rounds on the real mock; worker substitution; DPAPI; cross-process lease; recovery after a failed result write. The HTTPS adapter was tested on local TLS only; no provider profile was approved; route isolation and provider terms were `NOT_EVALUATED`.
- Backups: `stage-07-20261119-r2`, `stage-08-20261119`.

### Stage 8 — Performance (0.8.0)

- Isolated `LocalBatch` processed all 12 combinations of PDF, DOCX, XLSX, CSV with 1,000, 10,000, and 100,000 synthetic records; 0 rejected, 0 unprocessed.
- Isolated gateway: 10,000 records in 40 jobs, up to two concurrent. In-process overload at 100,000 records: 64,000 processed, 36,000 rejected with `RESOURCE_LIMIT`, 0 unprocessed.
- Source and installed wheel 0.8.0: 254 tests each without skips. Independent real documents and a production HTTPS route: `NOT_EVALUATED`.

### Stage 9 — Stabilization and acceptance (0.9.0)

- Local profile verified on Windows with Linux Docker, DPAPI, and the offline mock for PDF, DOCX, XLSX, CSV. Source and wheel 0.9.0: 268 tests each without skips.
- Synthetic extraction oracle: 16/16 documents fully covered; 192/192 text and path matches.
- Formal identifiers on the synthetic corpus: precision 100 %, recall 87.0 % (23 gold spans). The 99 % recall threshold was not met: `FAIL`.
- External text controls (diagnostic): KazNERD recall 0 %, HiveTrace RU recall 49.0 %, PrivacyBench EN recall 44.0 %.
- Load: all 12 `LocalBatch` scenarios and three isolated gateway scenarios completed without rejections; the isolated gateway processed 100,000 records in 1,052.24 s.
- HTTPS closed with `ROUTE_UNQUALIFIED`. Backup `stage-09-20261119`.

### Stage 10 — Final audit and agent interface (0.10.0)

- Public skill for Claude Code and Codex; closed plan accepted in the trusted console after a one-time code. Direct cloud and remote routes closed.
- Source and wheel: 296 tests each without skips. Formal detection unchanged at 20/23, recall 87.0 %.
- `LocalBatch` on the new PDF parser: 100,000 records in 308.92 s, 0 rejected, 0 unprocessed.
- Backup `stage-10-20261119`.

### Stage 11 — Detection improvement (0.10.1)

- Synthetic formal control: 2,304/2,304 with 0 false positives. Historical control: 20/23 → 23/23 in each of four formats.
- Diagnostic HiveTrace phones: precision 93.8 %, recall 85.7 %. Arbitrary organizations remained weak.
- 324 tests without skips; 100,000 records in each format without rejections. Paired CSV run: 101.55 → 115.19 s.
- Backup `stage-11-20261119`.

### Stage 12 — Independent profile checks (0.10.2)

- Diagnostic HiveTrace: 10 missed phone forms fixed; four SNILS overlaps fixed. redmadrobot phones: precision 93.8 %, recall 75.6 %, F1 74.0 → 83.7 %. PrivacyBench English `PERSON` F1 1.0 → 19.2 %.
- Russian phone diagnostic profile: `FAIL`. Kazakhstan formal categories: `NOT_EVALUATED`. Cloud qualification: `BLOCK`.
- Paired CSV run at 100,000 records: 137.88 → 121.97 s. 342 tests without skips.
- Backup `stage-12-20261119`.

### Stage 13 — Error analysis (0.10.3)

- Diagnostic Russian slice: micro F1 33.13 % → 47.34 %; full local protection 528/1,847 → 762/1,847. ALROSA: four more exact `PERSON` spans with unchanged false positives. RedactionBench synthetic part: 550 → 556 of 6,620 mandatory spans fully protected.
- Independent qualification of IIN, BIN, KZ documents, KZ IBAN, and commercial terms: `NOT_EVALUATED`. Cloud profile: `BLOCK`.
- Source: 361 tests with real Docker workers, no skips. Installed offline wheel: 136 detection regression tests. 16-document matrix: complete extraction and 40/44 exact matches per format (38/44 at the base).
- `LocalBatch` 100,000 CSV records: 429.78 → 467.44 s; peak RSS 213.12 → 223.66 MiB.
- Backup `stage-13-20261119`.

### Stage 14 — Product 1.0 (1.0.0)

Release facts are kept in [STATE.md](../STATE.md) and the [quality report](../quality/README.md). The 1.0 evidence rule excluded the synthetic corpora of stages 9–13 from quality evidence. Backup `stage-14-20261124`.

## Backups

Stage backups were stored in `C:\Users\nurs\backups\privacyguard`. The current backup is recorded in [STATE §6](../STATE.md#6-backup).
