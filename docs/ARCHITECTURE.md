# PrivacyGuard Architecture

Type: descriptive. Describes the implemented system. Normative requirements live in [security-model.md](security-model.md), [policies.md](policies.md), and [QUALITY.md](QUALITY.md).

## 1. System overview

PrivacyGuard is a local Python 3.12 monolith for Windows 10/11 running under the user's account: a loopback web application that opens in an Edge app window (or the default browser). It has no external server component and no outbound network path.

```
 Edge app window                       Trusted process (user's Windows account)
 ┌──────────────────────────┐  HTTP   ┌───────────────────────────────────────────────────┐
 │ HTML/JS, no external     │127.0.0.1│ app.server: launch token, Host/Origin checks, CSP │
 │ resources; token in URL  ├────────►│ protection.Workspace: analyze, review, protect,   │
 │ fragment                 │         │   verify, restore, history                        │
 └──────────────────────────┘         │   detection: Presidio registry + spaCy name model │
                                      │   policies detection.v6 → ingestion.apply_review  │
                                      │   Presidio AnonymizerEngine → labeled output      │
                                      │   vault: SQLite + AES-256-GCM + DPAPI; history    │
                                      └────────────────────────┬──────────────────────────┘
                                                               │ anonymous pipes / stdio
                                      ┌────────────────────────▼──────────────────────────┐
                                      │ Single-use document worker: Windows AppContainer  │
                                      │ (0 capabilities, Job Object) or Linux Docker      │
                                      │ (--network none): extract or write one file       │
                                      └───────────────────────────────────────────────────┘
```

```mermaid
flowchart LR
    User["User / Maintainer"] --> UI["Edge App Window<br/>(HTML/JS, loopback only)"]
    UI -->|"127.0.0.1 HTTP + Token"| Core["Trusted Process<br/>(app.server, Workspace, Presidio, Vault)"]
    Core -->|"Anonymous pipes / stdio"| Worker["Single-Use Document Worker<br/>(AppContainer or Docker --network none)"]
    Core -->|"Active SQLite + DPAPI"| LocalData["Local Active State<br/>(%LOCALAPPDATA%\\PrivacyGuard\\data<br/>authority.db, data.db, history.db, keys/*.dpapi)"]
    Dev["Maintainer tools<br/>(evaluation, source backup)"] -.->|"Opt-in public datasets, reports,<br/>source archives (NO Vault data, NO keys)"| Cloud["Persistent Storage<br/>(e.g. Google Drive)"]
    Dev -.->|"Source archive only;<br/>aggregate receipts and candidate artifacts back"| Kaggle["Kaggle private kernels<br/>(all ML research, SR-16)"]
    Kaggle -.->|"Pinned public datasets"| Datasets["Public dataset sources"]
    Dev -.->|"Qualified model + SHA-256 (QR-14)"| Core
```

C4 model source: [workspace.dsl](workspace.dsl).

Deployment profiles:
- **Desktop application (product profile):** Edge app window (or default browser), loopback window server, `Workspace`, local Vault, Windows AppContainer worker (`%LOCALAPPDATA%\Programs\PrivacyGuard\runtime` with `privacyguard-runtime.json`). Requires no cloud storage.
- **Python library & development environment:** `Workspace`, `ingestion`, `vault`, `evaluation`, and `storage` using an installed AppContainer runtime (`PRIVACYGUARD_RUNTIME`) or Linux Docker parser image (`PRIVACYGUARD_PARSER_IMAGE`), with optional persistent storage for maintainer tools configured via `PRIVACYGUARD_STORAGE_ROOT` or the repository's `.privacyguard-storage.json`. Without a sandbox, document analysis is refused. ML research (training, tuning, evaluation) never runs here; it runs on Kaggle (§9).

## 2. Modules (`src/privacyguard/`)

| Modules | Responsibility |
| --- | --- |
| `app/__main__.py`, `app/launch.py`, `app/server.py`, `app/static/` | Loopback HTTP server (2-thread job executor, expiring in-memory results and downloads, activity keep-alive for the open review, idle shutdown), sandbox discovery, Edge launcher. Russian UI in plain HTML/CSS/JS without a framework or build step: intake (file or text), paged review with highlights and keyboard navigation, before/after comparison, restore, history, help. Dynamic UI strings live in one table in `app.js`. |
| `protection.py` | `Workspace`: sessions, items, manual marks, column suggestions, protection, label rendering (Presidio `AnonymizerEngine`), output verification, restoration, DPAPI-sealed history. |
| `ingestion.py`, `document_ir.py`, `segments.py` | Worker RPC (`ingest_document`, `write_document`), policy application (`analyze_document`, `apply_review`), DocumentIR schema, coverage report, Unicode coordinate contract. |
| `_sandbox.py`, `_win_sandbox.py` | Start and verify single-use document workers: `WindowsSandbox` (AppContainer + Job Object) and `ParserSandbox` (Docker `--network none`). AppContainer workers start one at a time (profile and suspended-process creation under one lock; concurrent starts failed), then exchange with their job concurrently. |
| `_parser_worker.py`, `_parser_isolation.py`, `_parser_protocol.py`, `_document_extract.py`, `_extract_*.py`, `_ooxml.py`, `_write_document.py` | Worker-side isolation self-check, format extractors (PDF, DOCX, XLSX, CSV, TXT), coverage inventory, and format-preserving writer. |
| `detection.py`, `detection_rules.py`, `detection_context.py`, `detection_prose.py`, `detection_text.py`, `validation.py` | Presidio `RecognizerRegistry` (`kk`, `ru`, `en` + `NoOpNlpEngine` for the rule pass), KZ/RU validators (IIN, BIN, passports, SNILS), Presidio predefined checksum recognizers (card, IBAN, crypto, IP), source-mapped normalization, overlap merging. |
| `detection_ner.py`, `models/ner/` | Statistical `PERSON` recognizer (D-12): SHA-256 pinned spaCy pipeline (9.3 MB) run by Presidio `SpacyNlpEngine` + `SpacyRecognizer`, only on segments with a Kazakh-specific letter. Trained by `evaluation/train_ner.py`. |
| `policies.py`, `categories.py`, `tokenization.py` | Protection decision rules (`detection.v6`, `PR-*`), category registry (`locked` flags, Russian labels/tags), typed projection fragments (`Text`, `TokenRef`, `Mask`). |
| `vault.py`, `_vault_store.py`, `vault_keys.py` | Scoped pseudonymization, single-transaction restoration, AES-256-GCM encryption, DPAPI key store (`authority.db` + `data.db`). |
| `storage.py` | Maintainer tool, not used by the application: opt-in persistent storage (`CloudStorage`) for public datasets, reports and verified Git source backups with atomic SHA-256 transfers; refuses keys, secrets and every database (`SR-15`); bounded local cache (`LocalCacheManager`). |
| `doctor.py`, `messages.py` | Readiness self-check (`privacyguard-doctor`) and plain-language Russian error/issue explanations. |

## 3. Core data flows

1. **Analysis:** `detect_format` checks extension, 16 MiB limit, and file signature → `ingest_document` extracts DocumentIR in a new worker (CSV/TXT try UTF-8 then CP1251; ambiguous CSV delimiter tries most frequent first-line delimiter with user note) → `analyze_document` evaluates `detection.v6` (`financial_analysis`, `local`) → `Workspace` groups findings into `Item`s and adds column suggestions (`PR-11`; also for cells found only in part, which a confirmed suggestion then covers whole). Sessions expire after 30 min idle.
2. **Review & protection:** The window reads the document in pages (`Workspace.preview`, 2,000 elements per page). `apply_review` applies kept items and manual/column marks (`PR-08`). Reversible protection (complete coverage, non-PDF) enrolls a 365-day Vault scope (`TOKENIZE | RESTORE`), runs `Vault.tokenize`, and assigns `[TAG-N]` labels (adding `#xxxx` suffix if label-shaped text already exists). Presidio `AnonymizerEngine` renders protected text (cross-checked against direct span replacement; mismatch → `OUTPUT_UNVERIFIED`). Office author fields and PDF metadata are cleared. The result carries before/after pairs with exact replaced ranges for the comparison view. Incomplete coverage or `text_only` emits verified TXT; otherwise a worker writes the copy and a **new** worker re-extracts and verifies every element (`SR-04`). On verification failure, the file is withheld and any new Vault scope is deleted.
3. **Restoration:** Finds history record by file SHA-256 or record ID; extracts file in a worker (complete coverage required) or reads pasted text; resolves all known labels in **one** `Vault.restore_fragments` transaction; for files, writes and re-verifies output (`SR-04`).
4. **History deletion & expiry:** `forget` tombstones the scope in `authority.db` and only then removes the history record (a failed tombstone keeps the record and reports the error). Startup verifies the Vault and purges expired/tombstoned scopes. A protection with nothing restorable keeps no scope and no record.

## 4. Formats and coverage

| Format | Extraction | Incomplete coverage / rejection | Protected write |
| --- | --- | --- | --- |
| PDF | PyMuPDF text blocks, line bounds, glyph-trace check, xref/drawing inventory | Images/scans, forms, annotations, attachments, actions, vector/unknown content, layers → partial; encrypted/damaged → reject | `apply_redactions`, metadata cleared; irreversible only |
| DOCX | Transitional OOXML paragraphs, headings, runs, nested tables, headers, footers, metadata | Fields, tracked changes, comments, footnotes, drawings, objects, macros, external rels, unknown parts → partial; ZIP/XML errors → reject | Byte-level `w:t` patching; markup kept; author cleared |
| XLSX | Sheets, rows, cells, shared/inline strings, headers/footers, comments, hidden items, exact OOXML numbers | Formulas (`FORMULA_UNVERIFIED`), external links, macros, drawings, VML, unknown parts → partial; bad coords/numbers → reject | Byte-level text patching; replaced number becomes string; author cleared |
| CSV | Strict UTF-8 / UTF-16 BOM / CP1251 / CP1252; delimiters `,` `;` tab `|` | Ambiguous dialect, broken quotes, uneven rows, control chars → reject | Span replacement preserving encoding, quotes, delimiter |
| TXT | Strict UTF-8 or CP1251 lines | Decoding errors → reject | Span replacement preserving encoding |

## 5. Detection and Presidio integration

| Presidio component | Use | Reason |
| --- | --- | --- |
| `RecognizerRegistry`, `EntityRecognizer` | Core of detection: every PrivacyGuard rule and the name model are registered recognizers per language (`kk`, `ru`, `en`) | Single extension point; the statistical recognizer joins as another evidence source under the same policy and review (`QR-07`). |
| Predefined recognizers | `CreditCardRecognizer`, `IbanRecognizer`, `CryptoRecognizer`, `IpRecognizer`: their patterns, flags, checksums (`validate_result`/`invalidate_result`) and scores | International formats Presidio already validates; the pattern loop itself runs in PrivacyGuard (D-11). KZ/RU identifiers, phones and e-mail stay local because Presidio has no IIN/BIN/SNILS validators or Unicode source mapping. |
| `NoOpNlpEngine` | Used for the rule pass | Rules need no NLP artifacts. |
| `SpacyNlpEngine`, `NerModelConfiguration`, `SpacyRecognizer` | Run the packaged name model (D-12): the engine turns text into `NlpArtifacts` (model label `PERSON` mapped; `ORGANIZATION` and `LOCATION`, trained as contrast classes, ignored through `labels_to_ignore`), `SpacyRecognizer` returns the results | Presidio's own NLP path. `SpacyNlpEngine.load()` is not called because it downloads a missing model; PrivacyGuard loads the verified directory with `spacy.load` and assigns it to the engine. `SpacyRecognizer` returns nothing without artifacts, so the adapter treats missing artifacts as a failure. |
| `AnonymizerEngine` | Renders every protected value (`replace`/`redact`), cross-checked against direct span replacement | Presidio produces the output text; the cross-check keeps a renderer change from passing silently. |
| `AnalyzerEngine.analyze` | Not used | It drops contained same-type results and catches no timeouts before PrivacyGuard can apply precedence (`PR-05`), record the full rule inventory (`PR-07`) and fail closed (`SR-12`). The registry is iterated directly instead. |
| Presidio Structured | Not used | Needs pandas; table cells already pass through the same detector, and column suggestions (`PR-11`) cover header context. |
| Presidio Image Redactor | Not used | Needs a separate OCR engine, and OCR output cannot prove that an image carries no residual personal data (`SR-04`, `SR-05`). Images and scans are refused or reported as unverified. |

- `Detector` registers PrivacyGuard rules (`EntityRecognizer` adapters), Presidio predefined recognizers (`CreditCardRecognizer`, `IbanRecognizer`, `CryptoRecognizer`, `IpRecognizer`) and the name model (`ner.person.v1`) in `RecognizerRegistry`. A recognizer is registered for each category the model maps (`detection_ner.MODEL_LABELS`); evaluation can map more for candidates. No component uses the network or downloads anything.
- The name model lives in the program folder (`privacyguard/models/ner`). Before loading, the SHA-256 of every file is combined into one digest and compared with `MODEL_SHA256`; a missing, altered or extra file stops detection with `NER_MODEL_UNAVAILABLE` (plain message: reinstall). It is loaded once per process and shared by all language modes. `analyze_document` hands the model each part of a document (at most 256 elements and 500,000 characters) as one spaCy batch, which gives identical entities and is about five times faster for short cells; the prepared results belong to the calling thread and are released after the document, and a failed batch falls back to one pass per segment. It reads only segments with a Kazakh-specific letter (`ә ғ қ ң ө ұ ү һ і`), the only language where it meets `QR-07`; rules scan every segment. An exception or missing artifacts during inference blocks the segment (`COVERAGE_INCOMPLETE`). Model findings are `CONTEXTUAL` but unconfirmed (`MATCH_UNCONFIRMED`, `PR-03`) until review, like the free-text grammars. Leading and trailing blank characters (no-break or zero-width spaces that spaCy keeps inside tokens) are trimmed from model spans.
- PrivacyGuard provides what Presidio lacks: KZ/RU validators, source-mapped Unicode normalization (`DetectionText`), union overlap merging (`PR-05`), and full rule execution inventory (`PR-07`).
- At construction the detector fixes one execution plan per language mode from the registry and verifies it covers every expected rule; a registry without a rule cannot produce a detector (`PR-07`).
- Built-in patterns skip provably empty scans (e.g. no digit or `@`) while still counting as executed. Each regex pass, including Presidio's predefined patterns, has a 2 s timeout; any timeout or error blocks the segment (`SR-12`), and the document stays blocked even when its coverage is incomplete.
- The `presidio-analyzer` and `presidio-anonymizer` loggers are disabled: `IbanRecognizer` logs rejected candidates verbatim (`SR-11`).

## 6. Resource limits

| Area | Limit |
| --- | --- |
| Input file / worker response | 16 MiB / 32 MiB |
| Inventory entries / single value | 150,000 / 250,000 code points |
| ZIP / XML | 2,048 parts, 64 MiB uncompressed, 16 MiB/part, ratio ≤ 500:1 / depth 64, 500,000 nodes, 128 attrs |
| PDF / XLSX | 512 pages, 40,000 xref slots / 512 sheets |
| Document worker | 384 MiB RAM (no swap), 1 process, 12 s CPU, 25 s wall time |
| Name model | 9.3 MB on disk, loaded once per process after the digest check; runs only on segments with a Kazakh-specific letter; batches of at most 256 elements and 500,000 characters |
| Regex / Session / Download, unfetched result / Manual mark | 2 s per rule pass / 30 min without window activity (keyboard or mouse in the review renews it through the 15 s ping) / 15 min / 500 chars |
| Review preview / Result comparison | 2,000 elements per page / first 400 changed elements, 4,000 chars each |
| Window server idle shutdown | 90 s after last ping (600 s if never connected); active jobs finish first |
| Restore records / Vault restore | 365 days / 32 MiB restored text, 150,000 fragments, 5 s SQLite lock timeout |

## 7. Design decisions

| ID | Decision | Rationale |
| --- | --- | --- |
| D-01 | Microsoft Presidio as detection/anonymization foundation | Proven registry, anonymizer, predefined checksum recognizers, single extension point for future NLP models (`QR-07`). |
| D-02 | No third-party NLP model | Available ru/multilingual spaCy models use auto-labeled data (`QR-02`); `en_core_web_sm` (OntoNotes, not an admitted split) lowered precision by 10–32 points on development sets and does not read kk/ru. Superseded for Kazakh by D-12. |
| D-03 | AppContainer worker (Windows) + Docker worker (library/CI) | Strong OS isolation without Docker or admin rights for end users. |
| D-04 | Loopback web UI in Edge app mode | Single Python codebase without Electron or .NET runtime. |
| D-05 | Byte-level XML text patching + independent re-extraction verification | Preserves Office styles/markup while treating the writer as untrusted (`SR-04`). |
| D-06 | Single-transaction batch Vault restoration | Per-label reads took >12 min on 112k-cell tables; single transaction finishes in ~18 s. |
| D-07 | No outbound network / cloud gateway in codebase | Keeps attack surface minimal; cloud profile stays `BLOCK` until `QR-06` and `SR-09` are satisfied. |
| D-08 | Application data strictly local; persistent storage only for maintainer artifacts | Vault and history (`authority.db`, `data.db`, `history.db`) and DPAPI keys stay on the local NTFS volume. Encrypted Vault/history snapshots in cloud storage were removed in 1.1.1: AGENTS.md forbids Vault contents in any external service, and the keys are machine-bound, so a cloud copy could not help after machine loss. Public datasets, reports, source archives and wheels persist atomically when configured (`SR-15`). |
| D-09 | Presidio registry and anonymizer as the core; `AnalyzerEngine.analyze`, Structured and Image Redactor not used | See §5: each unused component either removes evidence before policy, adds a heavy dependency, or cannot be verified. |
| D-10 | Framework-free window UI (one HTML, CSS and JS file) | No build chain or third-party runtime code in the trusted window; CSP stays `'self'`; the UI loads instantly from the package. |
| D-11 | Presidio predefined recognizers run through a PrivacyGuard pattern pass | Presidio's `PatternRecognizer` catches regex timeouts, logs them and returns partial results after 60 s, which would fail open (`SR-12`). The adapter reuses Presidio's patterns, flags, checksum methods and scores, applies the 2 s timeout and propagates it; findings are byte-identical to Presidio's loop (`evaluation/detection_snapshot.py`, 19,668 texts × 4 language modes). |
| D-12 | Own spaCy model for personal names, Kazakh text only | Trained only on admitted real, human-annotated training splits (KazNERD, TAB, FactRuEval-2016, Broad Twitter Corpus) with leakage exclusion and `ORGANIZATION`/`LOCATION` as contrast classes; spaCy is already a Presidio dependency, so no package is added. On development sets it met `QR-07` only for Kazakh and for English court judgments, which cannot be told apart from other English text, so it reads only segments with a Kazakh-specific letter. On the KazNERD test its organization output lowered precision by 5.9 points, so only names are used. Russian and English stay rule-only until admitted data supports a model ([quality/README.md](quality/README.md#5-name-model-why-which-and-where)). Attribution of the training data is in the quality report. |
| D-13 | ML research only on Kaggle, at most 10,000 samples per role; transformer candidates through ONNX Runtime | Development needs GPUs and training packages that never belong on the workstation or in the product (`SR-16`, §9). A per-role budget split evenly by language keeps each experiment to minutes and stops one large corpus from dominating (`QR-03`). A transformer may enter the product only as an ONNX artifact with `onnxruntime` and `tokenizers` (no PyTorch). No candidate has met `QR-07`: a fine-tuned multilingual MiniLM met the development gates for Kazakh text but cost 7.2× on mixed-length prose; the same encoder cut to 3 layers fell below D-12 on Kazakh names and cost 2.18× on prose beside it; cut to 2 layers and used only for Kazakh organizations beside D-12 it met development and resources but lost 14.3 points of organization precision against the rules on the KazNERD test. D-12 stays alone ([quality §5.1–5.4](quality/README.md#51-transformer-candidate-ml-cycle-after-120)); the adapter and its tooling stay in `evaluation/`. |
| D-14 | ML only for names and organizations in free text, through one shared recognizer; every other capability deterministic or not justified | Formal identifiers, labeled fields, amounts, extraction, protection and verification have exact semantics that a score can only weaken; names and organizations are the only measured gap no rule can close (§9.1). One recognizer for both keeps one artifact, one inference cost and one qualification. OCR, clause classification, column-type and language-identification models lack admissible data or a verifiable output and stay hypotheses with stated reopening evidence ([ROADMAP](ROADMAP.md#hypotheses-not-scheduled)). |

## 8. Persistent storage (maintainer tools)

The application never uses persistent storage (`SR-15`). Maintainer tools (`evaluation/real_data.py`, source backup) use it when `PRIVACYGUARD_STORAGE_ROOT` or the repository's gitignored `.privacyguard-storage.json` points to a root; there is no per-user pointer. `privacyguard.storage.CloudStorage` organizes the root as:

| Directory | Contents |
| --- | --- |
| `datasets/raw/`, `datasets/processed/`, `datasets/registry.json` | Pinned public evaluation datasets (`evaluation/datasets.json`), SHA-256 verified; read directly or through the bounded `LocalCacheManager` |
| `models/checkpoints/`, `models/artifacts/` | Candidate model artifacts from Kaggle, named by base model, variant and digest prefix (kept also when rejected, for reproducibility); `artifacts/` holds shipped models |
| `experiments/` | Aggregate evaluation reports and ML cycle receipts (no dataset text) |
| `backups/source/`, `backups/releases/` | Tree-hash-verified Git archives (`.zip`, `.sha256`, `.meta.json`) and release wheels |
| `metadata/` | `manifest.json`, `migration-log.json`, exclusive `.storage.lock` |

Writes refuse keys, secrets and every SQLite database, including encrypted Vault and history files.

## 9. ML architecture

Machine learning in PrivacyGuard is one evidence source inside the Presidio detector, used only where a measured gap cannot be closed deterministically. This section owns the capability map (D-14), the contract of a statistical component, the ML task definitions, the data strategy, and the development lifecycle. Requirements: [`SR-17`](security-model.md#sr-17-statistical-recognizers), [`QR-07`](QUALITY.md#qr-07-nlp-model-qualification); reopening conditions: [ROADMAP](ROADMAP.md#hypotheses-not-scheduled) hypotheses (H7 for T1 beyond D-12).

### 9.1 Capability map (D-14)

Classes: **Deterministic** — rules, validators, grammars, or code with exact semantics. **Hybrid** — deterministic recognizers and a qualified statistical recognizer under one policy and review. **ML-assisted** — statistical output only informs a deterministic rule or a person. **ML-based** — the capability itself is a model. **Not justified** — no measured gap, no admissible data, or the result cannot be verified; stated with the evidence that would reopen it.

| Capability | Current implementation | Evidence | Class | Reason |
| --- | --- | --- | --- | --- |
| Formal identifiers: `KZ_IIN`, `KZ_BIN`, `KZ_IDENTIFIER`, `DOCUMENT_NUMBER`, `RU_SNILS`, `IBAN_CODE`, `CREDIT_CARD`, `CRYPTO`, `IP_ADDRESS` | `detection_rules.py`, `validation.py` (checksums, structure), Presidio checksum recognizers (D-11) | E2 correctness; quality `NOT_EVALUATED` (no real data) | Deterministic | Closed formats with checksum or structure: a model can only add false positives to what a validator proves. Locked categories (`PR-09`) never depend on a score. The gap is evidence, not method (ROADMAP #3). |
| `PHONE_NUMBER`, `EMAIL_ADDRESS` | Rules with validators (number plans, address syntax) | E2; quality `NOT_EVALUATED` | Deterministic | Formal syntax; no measured miss a model could close. |
| Labeled fields («ФИО:», «Адрес:», «ИИН:») and table headers | Context rules (`detection_context.py`), column suggestions (`PR-11`) | E2, installed program | Deterministic | The label states the category; header suggestions act only through review. |
| Personal names in free text | Prose cues (`detection_prose.py`) + spaCy name model on Kazakh text (D-12) | KazNERD `PERSON` F1 33.8 → 94.6 %; Russian and English recall 0.2–9.6 %; 94–99.7 % of development misses touched by no rule ([quality §5](quality/README.md#5-name-model-why-which-and-where)) | Hybrid | Demonstrated: names are an open, inflected vocabulary without a closed form; rule cues cannot reach them. |
| Organization names in free text | Prose cues (legal forms, quotes, roles), context rules | Recall 0–7.2 % on every test set; Kazakh organizations reach test F1 63.5–81.1 % with a model, but every candidate lowered precision by 5.9–14.3 points against the rules or exceeded the time budget ([quality §5](quality/README.md#5-name-model-why-which-and-where)) | Hybrid (no qualified model; H7) | Demonstrated gap; the same recognizer family as names (task T1). Blocked by evidence, not by method: no admissible learning data where precision fails, and the transformer cost on prose |
| Postal addresses | Context and prose grammars (street markers, house numbers, units) | `NOT_EVALUATED`: NER corpora label places, not addresses | Deterministic | Addresses carry the lexical cues the grammars use; no admitted annotated address data to show a gap (hypothesis H1). |
| Places (cities, countries) | Not a protected category; `LOCATION` is a training contrast class | — | Not justified as a category | Not a direct identifier; masking places costs readability without a requirement. |
| Commercial amounts | Labeled amounts with currency (`context.commercial_amount.*`, prose cues) | `NOT_EVALUATED` | Deterministic | An amount is a formal value; which amount is confidential is a business decision left to review. |
| Contractual and commercial terms | Labeled-field rule only (`context.commercial_terms.*`) | `NOT_EVALUATED` | Not justified (H2) | Needs clause classification; no Kazakh or Russian labeled corpus (CUAD is English clause types, [register](../evaluation/datasets.json)); no measured user miss. |
| Other contextual or semantic data (health, salary statements, quasi-identifiers such as birth dates or job titles) | Manual mark | — | Not justified (H5) | No category in `PR-*` and no admitted data; the category must be defined first. |
| Table and column semantics | Header suggestions (`PR-11`) over the cell findings of the detector | E2, installed program | Deterministic, ML-assisted where cells carry model findings | Headers are explicit labels. Column-type models (SOTAB, GitTables) learn from automatically derived labels (`QR-02`) on English web tables. Columns without headers: aggregate existing cell findings, no new model (H3). |
| Language and script routing, mixed-language text | Every rule language on every segment (mixed mode); model gated by Kazakh-specific letters (`detection_ner.KAZAKH_LETTERS`) | D-12 measurements in mixed mode | Deterministic | The gate needs a property of characters, not a language guess. A model's scope is the set of scripts on which it passes `QR-07`; a language-identification model would add a failure mode without changing that set (H6). |
| Document extraction and structure (PDF, DOCX, XLSX, CSV, TXT) | Worker extractors, coverage inventory (§4) | E2, E3 | Deterministic | Patching and verification need exact text and positions (`SR-04`). |
| OCR and visual document understanding | Image files refused; images in documents make coverage partial (verified TXT only) | — | Not justified (H4) | OCR output cannot prove an image holds no residual personal data (`SR-04`, `SR-05`, D-09); no admitted Kazakh or Russian scanned corpus. |
| Protection, pseudonymization, restoration, output verification | Vault, `AnonymizerEngine` with cross-check, re-extraction in a new worker | E2 (`QR-08`), E3 | Deterministic | Security guarantees; a statistical step would make them probabilistic (`SR-17`). |
| Protection decisions and review | `policies.py`, `ingestion.apply_review` (`PR-*`) | E2, E3 | Deterministic + human | Scores never set an action (`SR-17`). |

### 9.2 Hybrid boundary and model contract

```
 segment text ──► deterministic route (script gate, D-12) ──┐
      │                                                       ▼
      ├──► deterministic recognizers ──────────► evidence ─► union merge (PR-05) ─► policy (PR-01…PR-07):
      │    (validators, context, prose, Presidio)              ▲                   model evidence unconfirmed
      └──► statistical recognizer (SR-17) ──────► evidence ───┘                   → at least MASK (PR-03)
                                                                                   ─► review (PR-08) ─► AnonymizerEngine
                                                                                   ─► output verification (SR-04)
```

Every statistical component, present or future, meets this contract ([`SR-17`](security-model.md#sr-17-statistical-recognizers) and [`QR-07`](QUALITY.md#qr-07-nlp-model-qualification) are normative):

| Aspect | Contract |
| --- | --- |
| Input | One segment's original text, batched per document part (§5); no document file, no state from other documents |
| Output | Spans on the original string (blank characters trimmed), category from the model's mapped set, score; evidence `CONTEXTUAL`, unconfirmed (`MATCH_UNCONFIRMED`) |
| Scope | Only the categories and scripts on which the artifact passed `QR-07`; never a locked category |
| Effect | Adds evidence only; cannot remove, shorten, re-type, or confirm a deterministic finding; overlaps merge by union |
| Failure | Unverifiable or missing artifact → `NER_MODEL_UNAVAILABLE`, analysis stops; inference exception or missing output → segment blocked (`COVERAGE_INCOMPLETE`); never an empty result |
| Determinism | The same text gives the same spans; batching, caching, thread count and background inference beside the rule scan are proven identical (`QR-07` criterion 5) |
| Resources and packaging | `QR-07` criterion 4; program folder, per-file SHA-256 combined into `MODEL_SHA256`, nothing downloaded; inference packages only in `installer/requirements.lock` (spaCy now; `onnxruntime` and `tokenizers` when a transformer ships, D-13); threads capped against the job executor |
| Privacy | No telemetry or logging of input; the artifact holds no training text |

### 9.3 ML task definitions

One ML task is justified: **T1, a shared recognizer for personal and organization names**. Every other capability is deterministic or not justified (§9.1).

| Field | T1 shared name and organization recognizer |
| --- | --- |
| Product problem | Names of people and organizations in free text are missed: `PERSON` recall 0.2–9.6 % in Russian and English, `ORGANIZATION` 0–7.2 % in all languages; Kazakh `PERSON` is solved by D-12 |
| Why not deterministic | 94–99.7 % of development misses are touched by no rule; open, inflected vocabulary; cues («ФИО:», legal forms, initials) are absent from most mentions |
| Input → output | Segment text (paragraph, cell, header, line) → spans `PERSON`, `ORGANIZATION`; `LOCATION` trained as a contrast class and ignored (`labels_to_ignore`) |
| Languages and formats | Kazakh, Russian, English and their mixture; every format through DocumentIR segments; scope gated by script (§9.1) |
| Annotation | Human span annotation of real text; corpus labels mapped to PrivacyGuard categories in the register; differing definitions narrow the claim (`ml-data-evaluation`) |
| Baselines | Rules only, and the shipped 1.2.0 configuration (rules + spaCy names on Kazakh text), on the same parts and host |
| Model families | spaCy CNN (shipped: 9.3 MB, fails precision outside Kazakh text and on Kazakh organizations); compact multilingual encoder fine-tuned and exported to ONNX (MiniLM-L12: passes development gates for Kazakh text and Cyrillic names, 1.88× on the CSV fixture but 7.2× on mixed-length prose; cut to 3 layers: below D-12 on Kazakh names, 2.18× on prose beside it; cut to 2 layers for Kazakh organizations beside D-12: within the budget, test precision −14.3 points against rules; [quality §5.3–5.4](quality/README.md#53-the-same-candidate-in-the-product-on-prose-roadmap-2c)). Compute per token decides: on the reference host about 2,600 tokens/s for 12 layers, so prose within 2× of 1.2.0 needs about a quarter of that compute. Excluded: XLM-R base (int8 exceeds 250 MB), zero-shot or PII models trained on generated or LLM annotation (GLiNER family, `QR-02`), local LLMs (size, time), third-party NER models trained on silver data (D-02), distillation from a teacher's predictions (generated labels) |
| Pretrained or custom | No public model trained only on admitted human-annotated kk/ru/en data with redistributable weights was found (D-02, D-12); fine-tuning a self-supervised pretrained encoder on admitted parts is justified |
| Dependencies | DocumentIR segmentation, script gate, Presidio registry (§5), review (`PR-03`, `PR-08`), load fixture (`evaluation/load_app.py`) |
| Integration | A Presidio recognizer per mapped category (`ner.person.*`, `ner.organization.*`) replacing or beside D-12; `POLICY_VERSION` bump (`PR-10`); failure handling per §9.2 |
| Acceptance | `QR-07` criteria 1–5 on every admitted test part in mixed mode, then installed verification (`QR-09`) and `QR-14` |

### 9.4 Data strategy

Training data is needed only for T1. Deterministic capabilities need verification data (precision and recall of the rules on real documents), never training data. All data follows `QR-01`–`QR-04` and the `sample_budget` of the [register](../evaluation/datasets.json); a gap is recorded there under `not_evaluated` or `excluded`, never filled with synthetic text.

| Capability | Learning parts (training, development) | Test parts (verification only) | Missing; blocks |
| --- | --- | --- | --- |
| T1, Kazakh | KazNERD train, valid | KazNERD test (`reported_before`; used to reject two organization candidates) | A public licensed Kazakh business text annotated by people as a fresh `held_out` part (none found; contractual documents have no compliant evaluation route under `QR-13` and `SR-16`) |
| T1, Russian | FactRuEval-2016 (`split`) | UNER PUD (`held_out`) | A licensed Russian corpus beyond FactRuEval: NEREL, RuNNE and their mirrors publish no licence, SlavicNER is research-only, the legal NER mirror has unconfirmed rights (register `excluded`, checked 2026-11-25) |
| T1, English | TAB train/dev, Broad Twitter Corpus, WNUT-17 train/dev, UNER EWT dev (development only) | TAB, UNER EWT, WNUT-17 tests | Web-text learning data where precision fails: Tweebank-NER is non-commercial, TweetNER7 has no terms, OpenNER 1.0 and Universal NER v2 add nothing new (register `excluded`) |
| Formal identifiers, phones, e-mail | None needed (validators) | None admitted | Contractually de-identified real KZ/RU documents (ROADMAP #3) |
| Addresses, commercial terms, OCR, semantic categories | None | None | Register `not_evaluated`; hypotheses H1, H2, H4, H5 |

### 9.5 Development lifecycle

Models are developed in a separate research environment and enter the product only as a verified, hash-pinned artifact. Rules: [`QR-03`](QUALITY.md#qr-03-dataset-roles-splits-and-test-discipline), [`QR-04`](QUALITY.md#qr-04-leakage-control-and-privacy), [`QR-07`](QUALITY.md#qr-07-nlp-model-qualification), [`QR-13`](QUALITY.md#qr-13-ml-computation-and-experiment-records), [`QR-14`](QUALITY.md#qr-14-model-lifecycle), [`SR-16`](security-model.md#sr-16-ml-research-computation-development-only).

```
 Workstation (no ML computation)            Kaggle (private kernels)                     Product
 ┌──────────────────────────────┐ source   ┌──────────────────────────────────────┐
 │ evaluation/kaggle_run.py     ├─────────►│ data_audit.py  → integrity, EDA      │
 │  packs src/, evaluation/,    │ archive  │ train_ner.py prepare → corpora       │
 │  SOURCE.json (commit)        │          │ train_ner.py train (spaCy, CPU)      │
 │                              │◄─────────┤ train_transformer.py screen | tune   │
 │ docs/quality/*.json receipts │ receipts │   (Optuna) | train | export (GPU)    │
 │ persistent storage: studies, │ artifact │ real_data.py --split development     │
 │   candidate artifacts        │          │ real_data.py (test parts, once)      │
 └──────────────┬───────────────┘          └──────────────────────────────────────┘
                │ qualified artifact + digest (QR-07, QR-14)
                ▼
 src/privacyguard/models/<model>/ → installer → program folder → digest check → Presidio recognizer
```

| Stage | Tool | Reads | Writes (where) |
| --- | --- | --- | --- |
| Admission | `evaluation/datasets.json` | Public dataset cards, licences, pinned URLs | Register entry: role or `split`, label mapping, `contaminated_for` (Git) |
| Audit and exploration | `data_audit.py` | All parts (integrity, leakage); learning parts (exploration) | `data-audit.json`, charts (Git, `docs/quality/`) |
| Preparation and split | `real_data.partition`, `train_ner.py prepare` | Learning parts; test parts only to exclude leaks | Corpora (Kaggle output only), receipt (Git) |
| Baselines and candidates | `real_data.py --split development`, `train_ner.py train`, `train_transformer.py` | Prepared corpora, development parts | Receipts (Git); Optuna study and checkpoints (Kaggle output, persistent storage) |
| Qualification | `real_data.py` on test parts, `load_app.py`, installed verification | Frozen artifact and threshold | Test receipt, load receipt, STATE (Git) |
| Packaging and serving | `train_ner.py package` or `train_transformer.py export`; `detection_ner.py` | Selected checkpoint | Model directory and `MODEL_SHA256` (Git, installer) |

- **Separation:** research code lives in `evaluation/` and runs with Kaggle's training packages (PyTorch, Transformers, Optuna) that never enter `installer/requirements.lock`. The product loads only the packaged artifact from the program folder (§5); nothing is downloaded at run time.
- **Experiment identity:** every receipt names the source commit (`SOURCE.json`), corpus SHA-256, configuration, seeds, Kaggle image and package versions (`environment.json`), and the decision. Git history and the receipts are the experiment log; no tracking server is used.
- **Replacement and rollback:** a new artifact replaces the previous one only after `QR-07` and `QR-14`; rollback is a Git revert of the model directory, `MODEL_SHA256`, and `POLICY_VERSION`, followed by the release gate.

Stages are proportional to the change; a receipt names the stages that do not apply (`QR-13`):

| Change | Stages |
| --- | --- |
| New candidate (architecture, base model, or recipe) | Deterministic baseline on development parts, audit, preparation, screening with one recipe, Optuna on development parts, three seeds, export with parity, development system against the plan fixed beforehand, resources, test parts once, integration, installed verification |
| Same recipe on newly admitted data | Audit of the new part, preparation, training with three seeds, development system, resources, test parts once; screening and Optuna only if the development objective falls |
| Inference change with identical mentions (batching, caching, threads) | Parity on all development lines (`QR-07` criterion 5) and load measurement; no quality re-measurement |
| Inference change that alters mentions (quantization, pruning, routing, threshold) | A new candidate: development system, resources, test parts once |
| Rule or validator change | E2 tests and `detection_snapshot.py` locally; regression with `real_data.py` on Kaggle; no training |
