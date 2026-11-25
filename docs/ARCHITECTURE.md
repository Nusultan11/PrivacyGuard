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
| `_sandbox.py`, `_win_sandbox.py` | Start and verify single-use document workers: `WindowsSandbox` (AppContainer + Job Object) and `ParserSandbox` (Docker `--network none`). |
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
| D-13 | ML research only on Kaggle, at most 10,000 samples per role; transformer candidates through ONNX Runtime | Development needs GPUs and training packages that never belong on the workstation or in the product (`SR-16`, §9). A per-role budget split evenly by language keeps each experiment to minutes and stops one large corpus from dominating (`QR-03`). A transformer may enter the product only as an ONNX artifact with `onnxruntime` and `tokenizers` (no PyTorch); the first candidate, a fine-tuned multilingual MiniLM, met the development gates for Kazakh text but analysed the load fixture 3.5–8.5× slower than 1.2.0 and was rejected (`QR-07` criterion 4), so D-12 stays ([quality §5.1](quality/README.md#51-transformer-candidate-ml-cycle-after-120)). |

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

## 9. ML development lifecycle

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
