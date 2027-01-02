# PrivacyGuard Architecture

Type: design specification. Describes how PrivacyGuard is built to operate. Requirements: [security-model.md](security-model.md) (`SR-*`), [policies.md](policies.md) (`PR-*`), [QUALITY.md](QUALITY.md) (`QR-*`). Current status: [STATE.md](STATE.md). Planned work: [ROADMAP.md](ROADMAP.md). C4 model: [workspace.dsl](workspace.dsl).

## 1. Purpose and boundaries

PrivacyGuard finds personal and confidential data in documents, replaces it with labels such as `[ИМЯ-1]`, releases only a re-verified protected copy, and restores the original values on the same computer and Windows account. Organizations apply one protection policy (department profiles, mandatory categories, corporate dictionaries and patterns, restoration rights and retention), protect single documents or whole folders, and keep a content-free operations log.

- **Product:** a local Python 3.12 application for Windows 10/11 under the user's account: a loopback window server, an Edge app window, a trusted core process, single-use document workers, and a local encrypted Vault. No server component, no outbound network path (`SR-01`, `SR-09`).
- **Library and development profile:** the same `Workspace`, `ingestion`, and `vault` modules with an installed AppContainer runtime (`PRIVACYGUARD_RUNTIME`) or a Linux Docker worker image (`PRIVACYGUARD_PARSER_IMAGE`). Without an isolated worker, document analysis is refused.
- **Outside the product:** maintainer tools (`evaluation/`, `privacyguard.storage`), Kaggle and Google Colab research runtimes, GitHub and private Google Drive. The product never depends on them (`SR-15`, `SR-16`).

### Target contracts

Keep one product path. The window owns transient presentation state. Bind each request, review, cancellation and download to server state. Discard stale responses. Keep domain decisions in the trusted core. Route CLI, batch and HTTP operations through the same applicable Workspace checks. Validate bounded requests and versioned worker responses before domain work. Return stable content-free errors and localize at the edge. See [API contracts](developer/api.md#2-workspace-api) and §§4, 10, 12.

Keep persistence behind the current transaction boundaries. Require old-state migration, interrupted-upgrade recovery and explicit refusal of incompatible newer records. Add a dependency, process or queue only for a demonstrated gap with a measured cost, owner and rollback path. Keep research dependencies outside runtime locks. Promote only reviewed, qualified offline packages through Git. Interpret this target against [observed status](STATE.md).

## 2. Principles and invariants

| Invariant | Mechanism |
| --- | --- |
| Data stays local | No outbound client exists; external channel decisions `BLOCK` (`SR-01`, `SR-09`, `PR-06`) |
| Untrusted parsing is isolated | Every extraction and write runs in a new single-use worker; its output is validated (`SR-02`, `SR-03`) |
| Release only what was verified | A written file is re-extracted in a new worker and compared element by element (`SR-04`); incomplete coverage releases only verified TXT (`SR-05`) |
| Detection fails closed | A timeout, recognizer error, missing recognizer, or missing model output blocks the segment (`SR-12`, `PR-07`) |
| Presidio is the core | `RecognizerRegistry` holds every recognizer; `AnonymizerEngine` renders every protected value (D-01, D-09) |
| Models are evidence, never decisions | A statistical recognizer adds unconfirmed findings only (`SR-17`, `PR-03`) |
| People decide | Review keeps, confirms, or adds ranges; locked categories cannot be kept (`PR-08`, `PR-09`) |
| Reversibility is scoped | Labels resolve only through a live, unexpired Vault scope of the same account (`SR-08`, `SR-14`) |

## 3. Components

```
 Edge app window                       Trusted process (user's Windows account)
 ┌──────────────────────────┐  HTTP   ┌───────────────────────────────────────────────────┐
 │ HTML/CSS/JS, no external │127.0.0.1│ app.server: launch token, Host/Origin checks, CSP │
 │ resources; token in URL  ├────────►│ protection.Workspace: analyze, review, protect,   │
 │ fragment                 │         │   verify, restore, history                        │
 └──────────────────────────┘         │ detection: Presidio registry, deterministic and   │
                                      │   statistical recognizers                         │
                                      │ policies → ingestion.apply_review → Anonymizer    │
                                      │ vault: SQLite + AES-256-GCM + DPAPI; history      │
                                      └────────────────────────┬──────────────────────────┘
                                                               │ anonymous pipes / stdio
                                      ┌────────────────────────▼──────────────────────────┐
                                      │ Single-use document worker: Windows AppContainer  │
                                      │ (0 capabilities, Job Object) or Linux Docker      │
                                      │ (--network none): extract or write one file       │
                                      └───────────────────────────────────────────────────┘
```

| Modules (`src/privacyguard/`) | Responsibility |
| --- | --- |
| `app/` (`__main__`, `launch`, `server`, `enterprise`, `static/`) | Loopback HTTP server with bounded connections, cancellable analysis jobs, sessions and downloads (D-21), window settings (theme, language, profile; D-27), batch queues, Explorer intake and the administrator draft (`enterprise`, D-38), sandbox discovery, Edge launcher, single-instance handoff (`instance.json`). Framework-free UI in Kazakh, Russian and English (D-10, D-40): `static/core.js` (requests, jobs, dialogs, navigation and its guard, D-66) and one module per view (`intake`, `review`, `batch`, `restore`, `admin`; `app` starts them), texts in `i18n.js`; top bar with three sections, one intake for one file, many files or a folder, review workspace, batch list, settings and administration (D-10, D-27–D-29, D-60) |
| `organization.py`, `corporate.py` | Organization policy: sources, trust check of the managed location, profiles, restoration rights, retention (D-36); corporate dictionaries (keyed digests) and patterns as Presidio recognizers |
| `audit.py`, `admin.py` | Hash-chained local operations log (D-37); administrator command line: install or remove the managed policy, validate, diagnostics |
| `protection.py`, `linking.py` | `Workspace`, the single product API: sessions, items, review edits (manual ranges that replace findings), column suggestions, protection, entity labels (`linking`), rendering through `AnonymizerEngine`, output verification, restoration, DPAPI-sealed history |
| `ingestion.py`, `document_ir.py`, `segments.py` | Worker RPC (`ingest_document`, `write_document`), policy application (`analyze_document`, `apply_review`), DocumentIR schema and coverage report, Unicode coordinate contract |
| `document_names.py` | Names across elements of one document: split names, labelled values, repeats, short forms and acronyms (D-25, D-55) |
| `_sandbox.py`, `_win_sandbox.py` | Start and verify single-use workers: `WindowsSandbox` (AppContainer, created inside its Job Object, so it ends with its parent; starts serialized) and `ParserSandbox` (Docker) |
| `_parser_protocol.py` | One request to a worker for both sandboxes: greeting, limits, deadlines, coded failures |
| `_parser_worker.py`, `_parser_isolation.py`, `_document_extract.py`, `_extract_*.py`, `_ooxml.py`, `_office_vocabulary.py`, `_formula.py`, `_write_document.py` | Worker side: isolation self-check, extractors (PDF, DOCX, XLSX, PPTX, CSV, TXT), coverage inventory, closed Excel formula grammar, format-preserving writer |
| `detection.py`, `detection_rules.py`, `detection_context.py`, `detection_prose.py`, `detection_text.py`, `validation.py` | Presidio registry and execution plan, deterministic recognizers, source-mapped normalization (`DetectionText`), union overlap merge |
| `detection_ner.py`, `models/` | Statistical recognizer adapter (§7), digest verification, script route; packaged model artifacts |
| `policies.py`, `categories.py`, `tokenization.py` | Decision rules (`PR-*`), category registry (labels in three languages, tags, `locked`), typed projection fragments |
| `vault.py`, `_vault_store.py`, `vault_keys.py` | Scoped pseudonymization, single-transaction restoration, AES-256-GCM, DPAPI key store |
| `doctor.py`, `messages.py` | Readiness self-check (`privacyguard-doctor`, includes the policy); plain-language explanations of error codes in Kazakh, Russian and English |
| `_files.py` | Atomic replacement of a small local file (settings, drafts, policies, instance hand-over) |
| `storage.py` | Maintainer tool only: research storage and legacy archive recovery (§9) |

## 4. Data and control flows

1. **Analysis.** `detect_format` checks extension (`.pdf .docx .xlsx .pptx .csv .txt`), size (16 MiB window, 64 MiB backend), and signature; image files are refused (`IMAGE_UNSUPPORTED`). A new worker extracts DocumentIR (CSV and TXT try UTF-8, then CP1251; an ambiguous CSV delimiter takes the most frequent first-line delimiter and adds a note). `analyze_document` runs detection and policy (`financial_analysis` profile, `local` channel). `Workspace` groups findings into items and adds column suggestions (`PR-11`). Sessions expire after 30 minutes without window activity.
2. **Review and protection.** The window reads the document in pages. `apply_review` applies kept items and manual or column marks (`PR-08`). Reversible protection (complete coverage, not PDF) enrolls a 365-day Vault scope (`TOKENIZE | RESTORE`). Labels number entities per tag (`[TAG-N]`, a further spelling of the same entity `[TAG-N.k]`, D-48) and carry a fresh record marker (`#` and 16 hex digits); a copy without a record (irreversible, or nothing restorable) lists its marker as masked (D-50). `AnonymizerEngine` renders the protected text, cross-checked against direct span replacement (`OUTPUT_UNVERIFIED` on mismatch). Author fields, comment authors, the Excel saved-from folder, and PDF metadata are cleared; stored formula results are removed (Excel recalculates them, D-15); OOXML preview pictures and the PDF structure tree are never released (D-16, D-17). Incomplete coverage or `text_only` yields verified TXT; otherwise a worker writes the copy and a new worker re-extracts and verifies it (`SR-04`). On failure the file is withheld and the new scope deleted.
3. **Restoration.** The history record is found by file SHA-256, a unique active label marker or explicit selection (D-47). A file is extracted in a worker (complete coverage required); pasted text is read directly. Labels whose markers are all masked are refused (`RESTORE_IRREVERSIBLE`) before any record is used. All known labels resolve in one `Vault.restore_fragments` transaction (D-06); unknown labels stay unchanged. A restored file is written and re-verified (`SR-04`); stored formula results in it are removed as well. PDF is never restored (`RESTORE_PDF`).
4. **Deletion, revocation and expiry.** `forget` tombstones the scope, then removes the history record. `revoke` tombstones the scope and keeps the record marked `revoked`. Records past their term or past the policy's longest retention are tombstoned and marked `expired` at start, on policy change and on history access (`SR-19`). A failed tombstone keeps the record. Retrying after history removal failed accepts the same committed tombstone. Start-up verifies the Vault and purges expired and tombstoned values; an authentic projection of a later detection policy (written before a rollback) is left for that version and refused on restoration (`VAULT_RECORD_NEWER`, D-52). A protection with nothing restorable keeps no active scope and no record.
5. **Organization policy.** `load_active_policy` takes the managed file (trusted location, `SR-18`), else a personal policy the person applied, else the built-in profile. `Workspace.analyze` builds a `Detector` with the policy's `CorporateRules`, then marks items of mandatory categories locked and optional ones `default_keep`; `protect` refuses a locked keep, forces irreversible protection when the profile forbids reversible, and sets the scope term from the profile. Every session keeps the policy it started with.
6. **Batch and Explorer intake.** A batch holds up to 300 files (256 MiB) in memory and processes them one at a time on its own thread: analysis with the chosen profile, protection with the profile defaults (only `optional` categories stay readable), a verified-TXT fallback when the original format cannot be released, session close. Listed files can be removed (a running one stops at its next progress step); content already listed is listed as a repeat and never processed. Any file can be reopened for review; the server binds that review to its item, and its reviewed result replaces the automatic one (or is delivered alone if the list expired). Results download per file or as one flat ZIP and a CSV report keyed by batch number (D-63). Explorer verbs and Send To start `privacyguard.app --intake`, which hands paths to the running window (`instance.json`, per-folder startup and server lifetime file locks serialize launches) or starts one; the server reads the files and queues one review or a batch.
7. **Folder export.** `privacyguard.app.bulk` holds the server lifetime lock, seals an ordered snapshot of paths and SHA-256, then analyzes and protects documents concurrently through `Workspace` without restoration records. One thread writes the sealed receipt, flushes a randomly named fragment, checks it and links it under its number. Repeating the command rechecks finished copies and processes the rest ([D-53, D-62](decisions/0053-folder-export.md)).
8. **Audit.** Every analysis, protection, restoration, deletion, revocation, expiry and policy change appends a chained `audit.db` entry (`SR-20`); restoration values are released only after their entry is written.

## 5. Document processing

Office markup is inspected separately from body text. Known font and style values in their formatting fields are structural. Other text remains subject to inspection. The writer removes preview images and opaque printer settings together with their references. Unsupported structures restrict output to verified text.

| Format | Extraction | Incomplete coverage / rejection | Protected write |
| --- | --- | --- | --- |
| PDF | PyMuPDF text blocks, line bounds, glyph-trace check, xref and drawing inventory; graphics profile (D-16): rectangles, horizontal and vertical lines, fills, clipping, graphics states without masks or blending, device colours, marked content with an id and language; tagged structure tree, XMP, earlier revisions and unreferenced objects (all removed on write); text under a later opaque fill is marked hidden | Images, scans, forms, annotations, attachments, actions, curves, diagonal lines, patterns, shadings, soft masks, layers, `ActualText` in content, unknown content → partial; encrypted or damaged → reject | `apply_redactions` by exact `rawdict` character coordinates (trimmed against kept glyph boxes to avoid clipping adjacent lines or kerned glyphs) with black boxes over removed text; structure tree, `/Catalog /Lang`, metadata, XMP removed; always written anew; irreversible only |
| DOCX | Transitional OOXML paragraphs, headings, runs, nested tables, headers, footers, metadata, supported notes, comments, hyperlink text and targets, styles and settings | Unsupported fields, tracked changes, drawings, objects, macros, other external relationships, unknown parts → partial; ZIP or XML errors → reject | Byte-level `w:t` patching; markup kept; author cleared |
| XLSX | Sheets, rows, cells, shared and inline strings, headers and footers, comments, hidden items, exact OOXML numbers; formulas and defined names in the closed grammar (D-15) with stored results when present; note drawings; calculation chain and settings | Formulas outside the grammar (other workbooks, DDE, network, add-in or execution functions, data tables, `_xHHHH_` escapes) → `FORMULA_UNVERIFIED`; external links, macros, unsupported drawings and VML, unknown parts → partial; invalid coordinates or numbers → reject | Byte-level text patching; a replaced number becomes a string; a shared-string cell with its own edits becomes an inline string; formula string literals only; stored results removed and `fullCalcOnLoad` set; author and saved-from folder cleared |
| PPTX | Slides in show order, hidden slides, shapes and groups, tables, notes, legacy and modern comments with authors, masters, layouts, themes, presentation properties; DrawingML paragraphs with run offsets (D-17) | Pictures, media, charts, diagrams, ink, OLE objects, controls, links, embedded fonts, custom shows, foreign markup, unknown parts → partial; ZIP or XML errors → reject | Byte-level `a:t` patching; shape names and alternative texts writable; comment authors cleared; preview picture removed |
| CSV | Strict UTF-8, UTF-16 BOM, CP1251, CP1252; delimiters `,` `;` tab `\|` | Ambiguous dialect, broken quotes, uneven rows, control characters → reject | Span replacement preserving encoding, quoting, delimiter |
| TXT | Strict UTF-8 or CP1251 lines | Decoding errors → reject | Span replacement preserving encoding |

Every element keeps a locator and its exact text; spans address that text. Unknown content makes coverage partial, never silently covered. In Office files, Microsoft extension markup (`extLst`, `mc:AlternateContent`, extension attributes) is inventoried without interpretation: Office ids, numbers and flags are checked as closed values, every other attribute and text is a scanned value that is not writable, and a reference to another part makes coverage partial. Real files saved by Microsoft Office (growth-hint ZIP padding, revision ids, calculation chains, thumbnails) are covered.

## 6. Detection and Presidio integration

| Presidio component | Use |
| --- | --- |
| `RecognizerRegistry`, `EntityRecognizer` | Every PrivacyGuard rule and every statistical recognizer is a registered recognizer per language (`kk`, `ru`, `en`). The detector fixes one execution plan per language mode at construction and verifies it covers every expected rule (`PR-07`) |
| Predefined recognizers | `CreditCardRecognizer`, `IbanRecognizer`, `CryptoRecognizer`, `IpRecognizer`: patterns, flags, checksum methods, and scores, run through the PrivacyGuard pattern pass (D-11) |
| `NoOpNlpEngine` | Rule pass (rules need no NLP artifacts) |
| `SpacyRecognizer`, `NlpArtifacts` | Map ONNX model output to Presidio results. The research spaCy adapter loads a verified local directory with `spacy.load` and never calls the download-capable `SpacyNlpEngine.load()` |
| `AnonymizerEngine` | Renders every protected value (`replace`, `redact`), cross-checked against direct span replacement |
| `AnalyzerEngine.analyze`, Presidio Structured, Image Redactor | Not used (D-09) |

- PrivacyGuard adds what Presidio lacks: KZ/RU validators (IIN, BIN, passports, SNILS), source-mapped Unicode normalization, union overlap merging (`PR-05`), and the full rule execution inventory (`PR-07`).
- Every regex pass, including Presidio's predefined patterns, has a 2 s timeout; any timeout or error blocks the segment, also when coverage is incomplete (`SR-12`). Prefilters skip only provably empty scans and still count the rule as executed.
- The `presidio-analyzer` and `presidio-anonymizer` loggers are disabled because they can quote input (`SR-11`).

## 7. Statistical recognition (hybrid architecture)

Machine learning is one evidence source inside the Presidio detector, used only where a measured gap cannot be closed deterministically (D-14). Research corpora may be labelled by registered annotation models in a research runtime (D-23, `QR-15`). The product runs only packaged, hash-pinned artifacts offline (`SR-16`, `QR-13`).

### 7.1 Capability map

| Capability | Class | Reason |
| --- | --- | --- |
| Formal identifiers (`KZ_IIN`, `KZ_BIN`, `KZ_IDENTIFIER`, `DOCUMENT_NUMBER`, `RU_SNILS`, `RU_INN`, `RU_OGRN`, `RU_BIK`, `RU_BANK_ACCOUNT`, `IBAN_CODE`, `CREDIT_CARD`, `CRYPTO`, `IP_ADDRESS`), `PHONE_NUMBER`, `EMAIL_ADDRESS` | Deterministic | Closed formats with checksum or structure; a score can only add false positives. Locked categories never depend on a score (`PR-09`) |
| Labeled fields («ФИО:», «ИИН:») and table headers | Deterministic | The label states the category; header suggestions act only through review (`PR-11`) |
| Personal and organization names in free text | Hybrid | Open, inflected vocabulary without a closed form; rule cues reach few mentions |
| Court case, complaint and application numbers (`CASE_NUMBER`, D-45) | Deterministic | A label («дело №», «іс №», "application no.") and a numbered shape; lists after one label are read item by item; a registry number in parentheses or a joined range (D-46) |
| English court and government record names (D-46) | Deterministic prose rules and document propagation | Partner firms, government bodies and units, judge panels, citation parties; parenthetical short forms of a found name |
| Postal addresses, commercial amounts | Deterministic | Lexical cues and formal values; hypotheses H1 in [ROADMAP](ROADMAP.md#hypotheses-not-scheduled) |
| Statistical clause classification beyond deterministic commercial rules, semantic categories, OCR, language identification, column-type inference | Not justified | No admissible data, no defined category, or an output that cannot be verified (H2–H6) |
| Extraction, protection, pseudonymization, restoration, verification, policy decisions | Deterministic | Security guarantees; a statistical step would make them probabilistic (`SR-17`) |

### 7.2 Task and composition

One ML task exists: **T1, recognition of personal (`PERSON`) and organization (`ORGANIZATION`) names** in Kazakh, Russian, English, and mixed text, in every format through DocumentIR segments. `LOCATION` is a training contrast class and is ignored at inference.

- **Evidence-driven composition:** use the architecture and recognizer set that deliver the best protection within the local resource budget (`QR-07` criterion 4). Shared or script-scoped recognizers run beside deterministic rules; findings merge by union (`PR-05`).

### 7.3 Routing

Routing is deterministic and documented (`SR-17`). A recognizer reads a segment only if the segment is in its qualified scope, expressed as a property of the characters and its mapped categories:
- `all` adds PERSON via `ner-person` (0.70) on letter-bearing segments except structured non-names such as bare URLs, emails and quantities.
- `kazakh` adds PERSON via `ner-kk-person` and ORGANIZATION via `ner-kk` (0.70 PERSON, 0.80 ORGANIZATION). Kazakh-specific letters or the common-Cyrillic cues in `_KAZAKH_CYRILLIC_CUE` suffice. Ignore the latter encoder's PERSON head. Kazakh organization boundaries are refined in `detection.py` (D-57).
- `non_kazakh` adds ORGANIZATION via `ner-org` (0.75) on letter-bearing, non-structured text without Kazakh-specific letters or with embedded ASCII letters or Russian organization cues. Both organization routes can run together (D-55). In structured elements, single-word lines use `is_structured_stopword` to suppress lowercase-only spans and listed table words.

[Model identities](../evaluation/models.json) and [route predicates](../src/privacyguard/detection_ner.py) define the packaged configuration. The `unglue-v1` view inserts spaces at likely word joins and maps predictions back to the original string.

The four pinned sessions share one executor (up to eight workers across both jobs) and one tokenizer per distinct verified configuration. Each document part schedules the first 32 texts of each route before the second batch of any route. The two PERSON sessions share one unglue transformation per exact source line in the current part. Its compact character map stays separate for distinct originals. Tokenizer results are keyed by the exact line after applying the model's view. A prediction call runs identical token windows once per encoder, then decodes each occurrence with its own source offsets. Distinct weights always run separately.

A recognizer's scope is the set of scripts and categories on which it passed `QR-07`. Rules always scan every segment in every language mode.

### 7.4 Recognizer contract

```
 segment ──► script route ──┐
    │                       ▼
    ├──► deterministic recognizers ──► evidence ─► union merge (PR-05) ─► policy: model evidence
    └──► statistical recognizer(s) ──► evidence ──┘                       unconfirmed → at least MASK
                                                                          ─► review (PR-08) ─► Anonymizer ─► verification (SR-04)
```

| Aspect | Contract |
| --- | --- |
| Input | Original segments in parts of at most 1,024 elements and 500,000 characters. ONNX batches contain up to 32 windows and 1,024 padded tokens with at most 10% padding |
| Output | Spans on the original string (blank and format characters trimmed), category from the recognizer's mapped set, score; evidence `CONTEXTUAL`, unconfirmed (`MATCH_UNCONFIRMED`) |
| Effect | Adds evidence only; never removes, shortens, re-types, or confirms another finding; never a locked category |
| Failure | Unverifiable or missing artifact → `NER_MODEL_UNAVAILABLE`, analysis stops; inference exception or missing output → segment blocked (`COVERAGE_INCOMPLETE`); never an empty result |
| Determinism | Compare source spans and ordered evidence against the previous build. Invalid shapes, nonfinite logits and failed futures block analysis, including on partial documents |
| Packaging | Program folder `privacyguard/models/<model>/`; per-file SHA-256 combined into one digest checked before loading; nothing downloaded; inference packages only in `installer/requirements.lock` (`onnxruntime` and `tokenizers`; spaCy only as a Presidio dependency and for the research adapter; never PyTorch, D-13); threads capped against the job executor |
| Privacy | No telemetry, no input logging; the artifact holds no training text |

### 7.5 Model lifecycle

Run the shared `evaluation/` pipeline under QR-13 and SR-16. Use workstation tools for transfer and product verification. The product lock contains inference dependencies only.

| Stage | Tool | Output |
| --- | --- | --- |
| Data admission & AI annotation | `datasets.json`, `annotation.py`, `annotate_run.py` | Pinned real datasets (`E1`, `E1-AI`, `R2`) with verified offsets and hashes |
| Leakage-safe preparation | `train_ner.py prepare`, `real_data.py --scan-only` | Prepared corpora with `provenance.json` and `contamination-scan.v3` audit |
| Training & tuning | `train_ner.py`, `train_transformer.py`, `train_cycle.py` | Checkpoints, exported ONNX artifacts, parity receipts |
| Application-path evaluation | `real_data.py --pipeline document`, `dev_sweep.py`, `load_app.py` | Scope-based quality, document privacy, and local resource receipts (`QR-07`) |
| Integration & verification | `detection_ner.py`, `provenance.py check`, `installer/install.ps1` | SHA-256 pinned model in `src/privacyguard/models/`, `POLICY_VERSION` bump, installed verification (`QR-09`) |

### 7.6 Model register and artifacts

[evaluation/models.json](../evaluation/models.json) lists every trained or measured model: family, parent checkpoint, status, exposure (training, development, and test parts), artifact locations and SHA-256, evidence, result, and reuse. A checkpoint may start further training (continued fine-tuning, a layer cut, specialization); its descendant inherits its exposure (`QR-14`). Artifacts live by kind:

| Artifact | Location |
| --- | --- |
| Production model | Repository `src/privacyguard/models/<model>/` and the program folder |
| Research inputs, runs and outputs | [Drive layout](#9-storage-and-data-lifecycle). Treat provider copies as temporary. |
| Annotation models (D-23) | Download pinned revisions inside the authorized runtime only. |

Provenance (D-19): `prepare` writes the corpus record; `train`, `export`, quantization, operator fusion and `package` embed their input's record in `provenance.json` inside the artifact, bound by the SHA-256 of its other files, so the lineage moves with the directory and breaks when a file changes. `train_ner.py package` into `src/privacyguard/models/` and promotion in `models.json` (`provenance.py check`, run by the test suite) accept only a lineage whose datasets, teachers and base model are deployable in the current registers. Shipped models packaged before embedded records carry a registered record bound to their digest. `real_data.py` skips test parts in a model's lineage exposure and marks a result without known lineage as not independent.

Replacement and rollback follow `QR-14`: a new artifact replaces the previous one only after `QR-07`; rollback is a Git revert of the model directory, its digest, and `POLICY_VERSION`, followed by the release gate.

## 8. Protection and Vault

- **Pseudonymization:** labels backed by a Vault scope (reversible). **Masking:** labels or redaction without a scope (irreversible). Neither is anonymization.
- The Vault stores values, projections, permissions, and metadata encrypted with AES-256-GCM (per-record 256-bit salt), an HMAC lookup index, and independent encryption, index, and authority keys in DPAPI envelopes bound to Vault ID and key version (`SR-07`, `SR-14`).
- Storage: `authority.db` and `data.db` on one volume, `DELETE` journal, `synchronous=EXTRA`, `secure_delete=ON`. Every operation verifies scope rights, epoch, document version, and expiry in the same transaction.
- Restoration resolves all labels of a request in one transaction; the lower-level Vault rejects the whole request on any invalid, foreign, forged, revoked, or expired reference (`SR-08`).

## 9. Storage and data lifecycle

| Data | Location | Lifetime |
| --- | --- | --- |
| Documents, extracted text, results | Trusted-process memory | Session: 30 min without activity; download or unfetched result: 15 min |
| Vault, keys | `%LOCALAPPDATA%\PrivacyGuard\data\vault` (`authority.db`, `data.db`, `keys\*.dpapi`) | Scope: 365 days or until deleted |
| History | `%LOCALAPPDATA%\PrivacyGuard\data\history.db` (SHA-256 and dates clear, rest DPAPI-sealed) | Same as its scope. The entry of an unpublished protection: until it is published or removed |
| Window profile | `%LOCALAPPDATA%\PrivacyGuard\window` | Edge manages the profile |
| Window settings, instance | `data\settings.json` (theme, language, profile), `data\instance.json` (port and launch token while running) | Until changed / until exit |
| Operations log | `data\audit.db` (chained, no content) | Policy `audit_days` (default 180) |
| Personal policy, administrator draft | `data\organization\policy.json` (digests), `data\organization\draft.sealed` (DPAPI) | Until removed |
| Managed policy | `%ProgramData%\PrivacyGuard\policy.json` or the `PolicyFile` value, administrators only | Until replaced |
| Maintainer download cache | `entries-v1/` under the configured local cache directory (256 MiB, 7 days) | Cleaned on write or with the [storage command](developer/api.md#7-research-storage-and-recovery) |

### Research storage

Use [developer procedures](developer/api.md#7-research-storage-and-recovery) for configuration and restore. Keep GitHub authoritative for source, configuration, schemas, compact registers, reviewed aggregate receipts, tests and release history. Keep eligible research bytes on private Drive under SR-15. Preserve historical paths and verify existing pins before reuse.

| Drive directory | Contract |
| --- | --- |
| `datasets/raw/` | Pinned original releases and source manifests. Resolve each through the dataset register. |
| `datasets/processed/<release>/` | Validated annotations, cleaned data, prepared corpora, transformation manifests and role-specific partitions. Restrict protected parts separately. |
| `models/checkpoints/` | Resumable states, immutable directory digest and lineage. |
| `models/artifacts/objects/<sha256>`, `models/artifacts/releases/<digest>.json` | Store shared bytes once. Publish a complete file map last. [Catalog](../evaluation/research_models.json) binds model IDs, permitted scope, directory and individual file pins including provenance. |
| `experiments/<run>/<attempt>/` | EDA, frozen configuration, environment, seeds, trials, portable journals, evaluation, terminal receipt, output manifest and decision. Keep SQLite outside Drive. |
| `manifest.json`, `datasets/registry.json`, `metadata/` | Layout, local index of stored datasets and migration history. Git registers govern eligibility. |

## 10. Failure handling

- Every failure raises `ProtectionError` (or a module error mapped to it) with a stable code and no document content; `messages.explain(code, language)` gives the plain text in Kazakh, Russian or English (`SR-11`).
- Failures stop the affected action and never degrade to a weaker mode: no unisolated parser, plaintext fallback, partial detection, or unverified release (security model preamble).
- The history insert is the commit point for reversible protection. Before it, any failed tokenization, render, write, verification or history insert attempts to tombstone the new scope. History and Vault remain separate databases. A pending entry, written before the scope, survives a crash: a start or History view at least one hour later tombstones that scope and purges its values (D-61). Cancellation is accepted until the insert and leaves neither a session nor a record. Start-up purges expired and tombstoned values.
- The window server finishes active jobs before idle shutdown and waits for the batch thread. It answers an unexpected failure with `INTERNAL` and no detail. A finished result is dropped only after it was sent.
- The folder command keeps the failure of one document with that document and ends the run on a failure that every later file would share: journal, policy, free space, or 16 failures of the computer in a row. A finished copy is never withdrawn or processed again (D-62).
- An unusable `audit.db` is tried again at every use. Until it works, restoration is refused and other operations count the failed entries (`SR-20`).

## 11. Deployment

- `installer/install.ps1` (per user, no admin rights) verifies Python, pip and the locked package hashes, stages the runtime and pinned models, grants the AppContainer read+execute access, and runs `privacyguard.doctor`. During the final rename it retains the previous installation and rolls back if the stage cannot replace it (`SR-13`).
- The Windows release wraps a committed payload in Authenticode-signed Setup. The offline archive verifier and Setup share the staged installer transaction, which recovers a previous application copy without modifying `%LOCALAPPDATA%\PrivacyGuard\data`. Operation: [admin/deployment.md](admin/deployment.md).
- The Docker worker image uses a digest-pinned base and [SHA-256-locked wheels](../containers/parser-requirements.lock). It starts by immutable image ID.

## 12. Resource limits

| Area | Limit |
| --- | --- |
| Window file / backend input / worker response | 16 MiB / 64 MiB / 128 MiB |
| Inventory entries / single value | 500,000 / 500,000 code points |
| ZIP / XML | 4,096 parts, 256 MiB uncompressed, 64 MiB per part, ratio ≤ 500:1 / depth 64, 2,000,000 nodes, 128 attributes |
| PDF / XLSX / formula | 2,048 pages, 120,000 xref slots / 1,024 sheets / 8,192 characters |
| Document worker | 768 MiB RAM (no swap), 1 process, 45 s CPU, 90 s wall time |
| Statistical recognizer | Process lifetime for verified model resources. Input caches are scoped to a document part (§7.4). Resource budget in `QR-07` criterion 4 |
| Regex / manual mark | 2 s per rule pass / 500 characters per range, 1,000 ranges per edit request and 500,000 manual occurrences per session; the window keeps the last 200 changes for undo |
| Window connections / jobs | 16 connections, 30 s per read or write and 30 s absolute I/O deadline / 2 workers and up to 8 combined running, queued and unfetched jobs |
| Window sessions / downloads | 8 sessions, 30 min without review activity (15 s ping renews active review). Latest 8 downloads within 512 MiB (the newest is always kept). Downloads and unfetched results expire after 15 min. |
| Window rendering | Review clears on close, expiry, successful protection, or when another document or page takes its place; leaving an edited review asks first. Comparison clears on exit or after 15 min. Restored text clears on navigation. A cancelled analysis that still finishes closes its session at once. |
| Window settings | One JSON file of at most 4 KiB (theme, language, profile); an unreadable or unknown value falls back to its default |
| Review preview / result comparison | 2,000 elements per page / first 400 changed elements, 4,000 characters each |
| Window server idle shutdown | 90 s after the last ping (600 s if never connected). A pause of over 30 s between checks (computer sleep) restarts the period |
| Restore records / Vault restore | Profile term, at most 365 days / 128 MiB restored text, 500,000 fragments, 5 s SQLite lock timeout |
| Organization policy | 32 MiB file, 32 profiles, 50,000 dictionary terms (8 words, 200 characters each), 64 patterns (500 characters, probe-tested), administrator draft 16 MiB |
| Batch / intake | 300 files and 256 MiB input per batch, 2 batches, one document at a time, results 15 min after last activity / 16 pending hand-overs, 64 paths, 50,000 folder entries listed, 15 min |
| Folder command | 100,000 documents, 400,000 entries, 128 path components, 1–16 workers, twice that many documents and 64 MiB of source bytes in flight; pauses below 256 MiB free on the disk of the destination or of the data folder, or after 16 failures of the computer without a saved copy |
| Audit | 100 entries per page. A CSV export holds the latest 100,000 and the window names the number left out |

## 13. Decisions

These entries describe decisions at adoption. Use §7.3 for current routing and §12 for active limits. D-24–D-28, D-34, D-35, D-41 and D-55 are shortened to what still holds: [full text](https://github.com/Nusultan11/PrivacyGuard/blob/bdf5a6c2db3f9d724ddb8164d3cfeee5f2835eda/docs/ARCHITECTURE.md#13-decisions).

| ID | Decision | Rationale |
| --- | --- | --- |
| D-01 | Microsoft Presidio as the detection and anonymization foundation | Registry, anonymizer, checksum recognizers, one extension point for models |
| D-02 | Evaluate third-party checkpoints on documented rights, exposure, fitness and qualification | Annotation provenance informs experiment design; `QR-07` and `QR-14` govern deployment |
| D-03 | AppContainer worker (Windows) and Docker worker (library, CI) | OS isolation without Docker or admin rights for users |
| D-04 | Loopback web UI in an Edge app window | One Python codebase without Electron or .NET |
| D-05 | Byte-level XML text patching plus independent re-extraction | Keeps Office markup while treating the writer as untrusted (`SR-04`) |
| D-06 | Single-transaction batch restoration | Per-label reads do not scale to large tables |
| D-07 | No outbound network code | Minimal attack surface; the external profile stays `BLOCK` |
| D-08 | Application data strictly local; persistent storage only for maintainer artifacts | DPAPI keys are machine-bound, and no Vault content may reach an external service |
| D-09 | `AnalyzerEngine.analyze`, Presidio Structured, and Image Redactor not used | `analyze` drops contained results and catches no timeouts before precedence (`PR-05`), inventory (`PR-07`), and fail-closed handling (`SR-12`); Structured adds pandas without a gain over cell detection; OCR output cannot prove an image clean (`SR-04`, `SR-05`) |
| D-10 | Framework-free window UI: one HTML page, one stylesheet and ES modules without a build step (1.39.1: `core.js` knows no view, each view imports it) | No build chain or third-party code in the trusted window; CSP `'self'` |
| D-11 | Presidio predefined recognizers run through a PrivacyGuard pattern pass | Presidio's `PatternRecognizer` logs a regex timeout and returns partial results, which would fail open; the pass reuses Presidio's patterns, checksums, and scores with the 2 s timeout |
| D-12 | Superseded by D-34 and D-35: script-gated spaCy name and organization recognizers, replaced by quantized ONNX encoders | A script gate still expresses a recognizer's qualified scope (§7.3) |
| D-13 | Transformers ship only as ONNX with `onnxruntime` and `tokenizers` | Training packages and GPUs stay in research runtimes. PyTorch would multiply the installed size. |
| D-14 | ML only for names and organizations in free text (T1); shared recognizer first, specialized ones only by evidence | Every other capability has exact semantics a score can only weaken; one recognizer keeps one artifact, one inference cost, and one qualification |
| D-15 | Excel formulas through a closed token grammar; only string-literal contents are written; stored results are removed and Excel recalculates on opening | A label inside a literal keeps the formula valid and is re-verified token by token; a stored result may repeat values protected elsewhere and cannot be recomputed without evaluation, which PrivacyGuard never performs |
| D-16 | PDF graphics limited to straight-line shapes and simple states; redaction boxes are drawn; the copy is always written anew without tags, XMP, earlier revisions, or unreferenced objects | Rectangles and rules cannot carry readable text the trace check misses, while curves can (outlined text, logos); tags and old revisions hold text a viewer does not show |
| D-17 | PresentationML and DrawingML walked as a whole: text only in `a:t` paragraphs, every other value scanned; preview pictures numbered apart and dropped | PowerPoint files mix many extension elements without text; a whole walk leaves nothing unaccounted, and a separate path keeps every other part's path stable after the picture is dropped |
| D-18 | Annotation intake uses immutable public document releases with role-specific annotation and rights metadata | Original segments and source groups support leakage checks and document evaluation. Incomplete labels go to auxiliary objectives; the product boundary stays in `SR-16` |
| D-19 | Model provenance travels inside each artifact and eligibility is recomputed from the registers | A record next to a work folder or in a receipt is lost or bypassed by moving, renaming or re-exporting a checkpoint; a file-bound record cannot follow foreign weights, and recomputation means a register correction (rights, exposure) reaches every descendant |
| D-20 | Kaggle and Colab execute the same evaluation scripts from one hash-verified source bundle; Colab runs one job per session (`colab_run.py job`) and exchanges explicit files through the workstation | Dataset pins, provenance and qualification rules are shared; a job folder resumes after a runtime is lost. The stage-snapshot workflow of the 2026-11-26 Colab cycle was retired when that cycle closed |
| D-21 | Bound concurrent window connections and retained work (§12). Reject new jobs or review sessions when full and keep the newest downloads. | The window reviews one document at a time. Time-to-live alone allows queued work and documents to accumulate faster than they expire. Refusing new work leaves running jobs and open reviews intact. |
| D-22 | Retired 2026-12-02: Modal is no longer a research runtime and its runners were removed (maintainer decision) | Kaggle and Colab cover the research workload under the same `SR-16` limits |
| D-23 | Research corpora can be labelled by an ensemble of registered open-weight annotation models in a research runtime (`evaluation/annotate_run.py`, `QR-15`): independent extraction, majority agreement, adjudication, repetition and omission checks, boundary validation and PERSON linking. The result is the `ai_documents_v1` release class with evidence R1, admitted for `training` and the new `reference` role, kept as a private release | Independent human annotators were unavailable for the Russian administrative cohort. A measured AI workflow makes the text usable for training and research measurement; separate evidence class, role and register fields keep it apart from human-verified E1 data and qualification |
| D-24 | Fail-closed leakage prevention across `evaluation/provenance.py`, `real_data.py`, `train_ner.py`, `train_transformer.py` and `heldout_cohort.py` (`QR-04`, `QR-14`): hash-bound protected fingerprint, Optuna study fingerprint, composed lineage. D-34 removed its external-custody Blind Test. | Contamination, stale corpora and silent bypasses are refused without another service |
| D-25 | `detection.v11`: a name found in one element is protected in every other element of the document (`document_names.propagate_names`, `doc.repeat.v1`) as an unconfirmed finding. Exact multi-word repeats first; D-54, D-55 and D-58 added long documents, inflected forms and short forms. In table structure only lower-case words and listed table words are dropped from model findings. | A value hidden in one element and left readable in another is a disclosure, whatever the recall. Repeats stay reviewable |
| D-26 | Leakage checking indexes the evaluated cohorts and streams the learning parts through once (`real_data.ContaminationScan`; D-30 owns the current policy). Incomplete sources are refused, research source archives are content-addressed, and `before_after.py` runs two `src/` trees under one harness. | An index of the growing learning side exhausted memory. Truncated streams used to report `complete`. One harness separates detector effects from parser and filtering changes |
| D-27 | The server saves window settings (theme, language, profile) in `data/settings.json` and writes the theme into the page before the first paint. An analysis job can be cancelled and releases its session if it finishes anyway. D-60 replaced the 1.9 layout. | Every launch has a new origin, so browser storage cannot keep a preference, and CSP `'self'` forbids inline script. A cancelled result never keeps a document in memory |
| D-28 | Protect and Restore share one intake (a drop zone, text on demand or by Ctrl+V); an explanation is shown only when it applies. D-60 replaced the 1.10 layout. | First-time users read controls, not paragraphs, and the document gets the width |
| D-29 | Window 1.11 visual system: ink-and-paper palette with one accent, protection teal, used for what is protected (labels in the result, the brand mark and app icon, primary actions, success); found values stay a yellow highlight, kept values a dashed outline, added values violet; the document is set as a page (serif, 72-character measure) on a neutral desk; file types carry their Office colours. Themes are explicit token blocks (`:root` light, `[data-theme="dark"]` and `[data-theme="system"]` under `prefers-color-scheme: dark`) instead of `light-dark()`; `tests/test_window_static.py` keeps both dark blocks identical and every token defined in both themes; `theme-color` follows the top bar. Flows, wording, server contracts and protection are unchanged (supersedes the colour mechanism of D-28) | Every colour has one meaning across screens, so the person reads state without text. Explicit blocks render in any Chromium the Edge window may run (`light-dark()` needs 123+, and `::backdrop` and gradients did not resolve it in all versions) |
| D-30 | Leakage policy `contamination-scan.v3` has one owner (`provenance.LEAKAGE_POLICY`) read by `real_data.py`; the protected fingerprint binds the policy and an `ast` digest of every parser and matching definition. Learning text is filtered strictly (no long-document relaxation); a long evaluated document is also excluded when a rare (`df ≤ 2`) shared line or shingle covers a mention of an evaluated category (`entity_context`); unknown decision kinds exclude; every registered parse is checked for completeness against a pinned `parsed_samples`. `real_data.py --scan-only` and `provenance.py inventory` are the reproducible audits; `kaggle_run.py --private-release` mounts a registered private release SHA-256-checked | v2 let a learning line of 100+ words that carried a 30-word protected sentence into corpora, and kept long evaluated documents that shared a name-bearing sentence with training text below the 20 % share. Thresholds duplicated in `provenance.py` could drift from the scanner without invalidating anything, unknown kinds were kept, and parse completeness was checked only in the scan. The entity rule keeps independent documents that share standard language or high-frequency formulas |
| D-31 | Mention-level independence: the streamed `ContaminationScan` also counts, for every evaluated mention surface (normalized words), the learning texts that contain it as a contiguous word sequence (`surface_exposure`, hashes only in receipts). `real_data.py` reports recall and fully protected rate of `unseen` and `seen` gold mentions for every scored part, and `--mention-level` additionally scores documents excluded only for shared entity context or cross-release document leakage, reporting only `mention_exposure.unseen` as independent evidence and never document-level independence (`independent_qualification` is false in such runs). Fresh Kazakh document cohorts are selected by `heldout_cohort.py kk-select` in two tiers against every Kazakh learning source, including the quarantined Adilet corpus | Under `contamination-scan.v3` 126/127 TAB ECHR test judgments and 115/120 Russian acts are excluded whole, so long legal documents could not be measured at all; one pass over the learning texts separates mentions a model could have learned from genuinely new ones without a second scan, and keeps the document-level exclusion intact for every independence claim |
| D-32 | `detection.v13`: Kazakh state bodies are a deterministic grammar (`detection_prose`: a place chain in the nominative or genitive, an optional level adjective, a head noun in any case — maslikhat, akimat and akim's apparatus, ministry, agency, committee, department, administration, division, inspection, prosecutor's office — and quoted state institutions with their form); initialled Cyrillic names (one or two initials, also glued to the previous word) are a rule; a finding of the Kazakh name model needs a capital letter (`MODEL_REQUIRE_UPPER`). The shipped models are unchanged | The measured failures on Kazakh administrative text (quality §28) were inflected multiword state bodies, initials-and-surname signatures and lower-case model findings: regular forms that a grammar covers exactly, while the statistical candidates trained on rule-projected legal text lost development precision (quality §29). Distant training text from the Kazakh Legal Text Chunks release was withdrawn: it repeats the acts of the only Kazakh reference cohort |
| D-33 | `detection.v14`: `RoutedNerModel` applies each composed model's own `require_upper` to that model's findings (`NerRecognizer` reads the router only). A learning source that shares a publisher with a protected cohort is admitted through a pinned learning selection (`heldout_cohort.py kk-learning-select`, `evaluation/kk_legal_selection.py` bound by SHA-256 in the register): every learning sentence is scanned with the register's `contamination-scan.v3` as its own owner, every owner of an excluding decision is excluded (not only the strongest), and whole acts that repeat a blocked document; admission needs a register-wide audit in which every protected part keeps its eligible count | detection.v13's capital-letter rule never reached the shipped Kazakh name model behind the router. Withdrawing a whole release because some acts repeat the reference cohort (quality §29) discarded 5,000 usable acts; per-sentence exclusion keeps them while the audit proves the reference cohort stays eligible |
| D-34 | `detection.v15` (1.13.0): local qualification by evidence scope (E1, calibrated E1-AI, R2) replaces the external-custody Blind Test. One quantized Kazakh ONNX encoder replaces the two spaCy models; D-56 and D-41 replaced its routes later. | Universal precision floors and external annotation blocked improvements with leakage-free evidence. [Quality record](quality/README.md) |
| D-35 | `detection.v16` (1.14.0): a separate non-Kazakh ORGANIZATION encoder `ner-org`, composed through `RoutedNerModel`. §7.3 names the current artifact. | Closed the Russian and English organization gap without regressing PERSON, Kazakh or the rules ([§37](quality/README.md#37-russian-and-english-organization-encoder-ner-org-integration-in-1140-detectionv16-d-35-2026-12-08)) |
| D-36 | Organization policy as data, enforced in `Workspace` (1.15.0): profiles with `mandatory` / `protect` / `optional` per category, reversible permission and retention; corporate dictionaries and patterns as Presidio recognizers (`corp.*`, organization-confirmed); managed file trusted only in an administrator-only location; deployable dictionaries as keyed BLAKE2b digests; `detection.v17` | Organizations need consistent, non-weakenable protection without retraining models. The registry and anonymizer stay the single path; a policy can only strengthen (`SR-18`). Digests keep the confidential vocabulary out of the file every employee's computer reads; exact and stem-intersection matching keep offsets on the original text |
| D-37 | Local hash-chained operations log without content (`audit.py`); restoration is released only after its entry | Accountability for protection and restoration without surveillance or data leakage; a chain detects edits; restoration is the privileged operation worth a strict write |
| D-38 | Batch queue on its own thread, one document at a time, in memory with expiry; Explorer verbs and Send To hand paths to the running window through `instance.json` and per-folder startup and lifetime locks | Folders of corporate documents become practical without a background service or a second engine; sequential processing bounds memory and worker load; the same `Workspace` path keeps isolation and verification identical to single documents |
| D-39 | Machine-scope installation into Program Files beside the per-user default; unattended Setup arguments, `QuietUninstallString`, detection script, exit codes 1618/1641, `-AllowDowngrade` rollback | Only an administrator-owned program folder makes policy enforcement a boundary against employees; Intune and Configuration Manager need silent install, detection and removal |
| D-40 | Window text in Kazakh, Russian and English from one dictionary file (`i18n.js`); server messages, categories, progress and file names follow the chosen language; labels such as `[ИМЯ-1]` stay unchanged | The labels are the restoration contract; every other word follows the person's language, defaulting to the Windows UI language |
| D-41 | `detection.v18` (1.16.0): one trilingual PERSON encoder `ner-person` (`e5-small-person-v5c-20261211`) replaces `ner-multi` and the PERSON route of `ner-kk`. The input view is part of the artifact (`labels.json` `"view"`, covered by the digest) and an unknown view is refused. | Recall on English and Kazakh legal names rose from 31 % and 46 % to 75 % and 73 %; one router branch and one model fewer. Kazakh text needs a second encoder pass for organizations |
| D-42 | Share verified tokenizers, interleave work across ONNX sessions and bound padded tokens (§7.3–7.4) | Reduces CPU contention and peak working set while keeping model-specific views, thresholds and evidence. No cross-document prediction cache |
| D-43 | Keep v5c on every language and add `e5-small-person-v6-expanded-20261213` only on segments with Kazakh letters (1.17.0, `detection.v19`) | Replacement regressed Russian and English recall. The additional route improves legal name coverage at the cost of extra CPU and occasional wider spans. D-42 shares resources across all four encoders. See [paired evidence](quality/ml/kk-person-v6-20261212/) |
| D-44 | Retain the four pinned encoders. Share compact input offset maps only for identical source strings within a document part. | [Reusing the PERSON encoder for Kazakh organizations](quality/ml/consolidation-20261213/) overmasked legal text. The two PERSON routes may share preprocessing without sharing predictions. |
| D-45 | Detect labelled case, application and complaint numbers behind Presidio, including lists and restricted registry citations. Require masking in the legal profile. | The previous rules missed all 336 TAB test codes. A bare fraction or a short number alone cannot distinguish a case from an ordinary quantity. [Scope and diagnostics](quality/ml/case-number-20261213/). |
| D-46 | Add high-precision English court and government record rules behind Presidio (firms of three or more partners, bodies and units with exclusions for corporate organs and functional departments, judge panels, citation parties) and propagate parenthetical short forms that abbreviate a found name. Keep the four encoders unchanged. | A source-independent US court development reference showed 47% organization coverage, mostly government bodies, firms and defined short forms the encoders split or miss. Retraining on unchanged supervision repeated earlier rejections. [Evidence](quality/ml/cap-us-court-20261214/). |
| D-47 | Reversible labels include a random 64-bit record marker. Skip markers already in the document or history. Require separate confirmation for unmarked labels outside an exact file match. | Prevent accidental cross-document substitution after edits. A marker selects a record and conveys no restoration rights. |
| D-48 | Labels number entities, not spellings (1.21, `linking.py`): within one document, spellings of the same person, organization, project, product, term or code share a number and differ by a variant (`[ИМЯ-1]`, `[ИМЯ-1.2]`). Words compare after case folding with one grammatical ending, legal forms and quotes ignored for organizations; a shorter personal name of two words or more joins a longer one only when exactly one fits. One label maps to one Vault reference. | A reader of the protected copy must see that «Иванова Анна Викторовна» and «Ивановой Анной Викторовной» are one person; a shared label would restore one spelling for another. Linking stays inside one document, so no identity crosses records. |
| D-49 | Review edits are manual ranges that replace the findings they touch while they exist (corrected boundaries, splits, merges, reclassification); removing an edit is the undo. `apply_review(replaced=…)` re-checks every replacement, and a locked or mandatory finding is replaced only by ranges of its own category covering it whole. | People must correct wrong boundaries («Жобаға Әлихан Нұрланұлы Сәрсенов») without accepting or rejecting a whole span; the backend keeps locked categories closed whatever the window sends. |
| D-50 | A copy without a restore record carries a fresh marker listed in `history.db` (`masked`, kept 365 days); labels whose markers are all masked never restore. | An irreversible copy of a text protected earlier with restoration could be restored through that record by manual choice and confirmation (BUG-008). Unmarked copies from before 1.21 stay indistinguishable from legacy reversible labels. |
| D-51 | A reversible record keeps the label-like texts its original held without a marker (`literals`, at most 4,096). Restoring the released file itself binds only labels with the record's marker; restoring edited copies or pasted text never binds a label that equals such a text, even after confirmation (1.22). Revoked and expired records are still found by their marker, so restoration reports that it ended. | «Подпись: [ИМЯ-1]» in a template was replaced by the first person's name on restoration, and labels of a revoked record were answered with a request to choose a document ([QA 1.22](quality/qa-1.22.md)). |
| D-52 | Vault start-up and restoration treat an authenticated projection whose detection policy is later than the running one as a record of that version: start-up verification skips it and restoring it is refused with `VAULT_RECORD_NEWER`; malformed or earlier unknown versions stay `VAULT_INTEGRITY` (1.22.1). | 1.19.0–1.22.0 refused the whole Vault after a rollback (`-AllowDowngrade`) once the newer version had protected one document, so every record became unreachable until the newer version was reinstalled ([lifecycle qualification](STATE.md#3-test-runs)). |
| D-53 | [Explicit resumable folder export](decisions/0053-folder-export.md) | A sealed recursive snapshot binds stable ordinals to input and policy. Recheck published bytes on resume (SR-07). |
| D-54 | Scale large-document limits, worker startup, repeat propagation, and ordered multi-worker bulk export (`detection.v28`) | Measured real documents and large spreadsheets exceeded 16 MiB / 150k items / 128 propagated entities; raising bounded worker limits (64 MiB input, 128 MiB IR, 500k items, 768 MiB / 45 s CPU / 90 s wall), caching AppContainer WinDLL/SID and bypassing `runpy` in worker launch, filtering bare email/URL/quantity cells in `scope="all"`, indexing up to 4,096 document repeats (including ALL-CAPS and trailing-legal-suffix cores), caching corporate `PolicyEngine` per policy digest, and running a bounded-memory ordered worker pool in `bulk.py` cut CSV CPU by 50.8% and lifted AppContainer bulk throughput ×5.56 (0.646 → 3.592 files/s) while keeping `SR-02`, `SR-04`, `SR-07`, and D-53 invariants intact. |
| D-55 | `detection.v30` (1.27.0): names split across neighbouring elements and labelled values are recovered (`document_names.recover_split_names`, `doc.fragment.v1`, `doc.context.v1`); repeats follow Russian and Kazakh stems, initials and acronyms; mixed-language cues route a segment to every applicable model. | Full-document error analysis exposed inflected repeats, split names and Russian organizations inside Kazakh segments. ORGANIZATION F1 rose by 0.6–2.5 points on three legal cohorts without a precision loss |
| D-56 | Replace the Kazakh ORGANIZATION encoder `ner-kk` by its ORGANIZATION-weighted continuation `e5-small-kk-org-v6f-20261217` (`detection.v32`, 1.29.0) instead of composing two Kazakh encoders | Earlier continuations with a higher non-entity loss weight lost recall on administrative acts. The weighted continuation lowered residual Kazakh organizations on development (120 → 103) and on the administrative references (46 → 43, 30 → 20) with no regression on isolated E1 news. The union of old and new encoders added only +0.79 pt protection on development at −1.46 pt precision and doubled Kazakh inference ([kk-org-v6](quality/ml/kk-org-v6-20261217/)) |
| D-57 | Resolve the Kazakh organization regressions of 1.29.0 in the document pipeline and the encoder's input view, not by retraining (`detection.v33`, 1.30.0) | The 1.29.0 precision and identity losses on the Adilet references came mostly from words glued by text extraction, model spans that took dates, formulas, titles and positions, and a linker that compared organization words one to one. Fresh 2026 Kazakh development and confirmation cohorts (acts, acts naming companies, official press releases, encyclopedia articles; R2 with organization identity numbers) were built disjoint from every Adilet release. Retraining on 997 newly AI-annotated documents (V7, V7b) lost E1 news protection and administrative precision because the KazNERD teacher ensemble agrees with the fresh reference less than the student itself; the shipped weights re-exported for `unglue-v1`, Kazakh-only span hygiene, defined acronyms and organization-aware linking passed every preregistered confirmation criterion (residual 75 → 74, precision 79.0 → 80.2 %, identity consistency 35.1 → 51.4 %, 0 linking merges) with English and Russian results unchanged ([kk-org-v7](quality/ml/kk-org-v7-20261217/)) |
| D-58 | Keep V6f and refine Kazakh organization boundaries and repeat matching in detection.v34 (1.31.0) | Extend organization names with bounded type and subunit patterns and exclude territorial references from one-word repeat propagation. Mask conflicting source labels during training. Group intake by source, publisher and shared context before assigning roles. The [V8 study](quality/ml/kk-org-v8-20261218/) found higher coverage with consensus training but excessive false positives on official news. No new inference dependency or trust boundary. |
| D-59 | Restore a long value with adjacent edits inside one label (1.31.1) | A 216-character organization exceeded the worker limit of 200 characters per edit. Keep that limit, require enough label positions before reversible release, count the label once and verify the entire restored element by fresh extraction. |
| D-60 | Window 1.32: the square brackets of a label are the one graphic motif (brand mark, current section, drop zone, progress), on a pine frame in both themes. Review and result fill the window with the document and one decision panel, and below 860 px the main action stays at the bottom edge. The reason of a finding has one fixed place under the list; an orange dot marks uncertain findings, and one filter (all, to check, kept) replaces two toggles. The protection choice appears only when there is one. A copy with nothing hidden is neither offered nor reported as protected and creates no restoration record. A file list with finished results no longer offers the mode switch that discarded them; after a check the same list can be protected. Rare History actions are named in a menu, and every administration action states its scope. Every page change moves focus to the heading. Server contracts and protection are unchanged (supersedes the layout of D-28 and the neutral frame of D-29) | Explanations that moved the list under the pointer, metadata on every row, two look-alike icons for irreversible actions and a success title for an unchanged file made people read or guess. The label is what the product makes, so its shape identifies the window without decoration |
| D-61 | Remember the sealed Vault scope of a protection in `history.db` before it is enrolled, and remove that entry in the transaction that publishes the record (1.33.0). Reviews and Vault transactions use separate locks. An unusable audit log refuses restoration only | History and Vault are separate databases, so a killed process could leave values that no record ends. The entry costs one durable transaction per restorable copy and lets a later start remove them. Earlier versions ignore the table, so rollback stays possible. [Defects and measurements](quality/backend-1.33.md) |
| D-62 | [Folder export](decisions/0053-folder-export.md#extension-of-1340-d-62) binds a job to its detection rules instead of the application version, keeps the failure of a document with that document, pauses on failures that every file would share, and accounts for every source that is missing, changed, in use, a link, unreadable or added later (1.34.0) | One damaged, deleted or added file could stop a job of 100,000 for good, and a full disk failed every remaining file one by one. A resume that depends on the application version loses verified work at every update. No new dependency, boundary or background service. [Defects and measurements](quality/bulk-1.34.md) |
| D-63 | Generate fresh names for protected and restored downloads. Assign a stable number on batch admission, shared by the local list, ZIP and report. Snapshot results under the batch lock. Browser handoff is a request, with retry until expiry (1.39.2). | Input names and folders may disclose values absent from the document. Flattening loses directory layout but prevents traversal and collisions. The browser does not report final disk writes to the page. |
| D-64 | Keep the default development server [Context Mode](developer/api.md#context-mode) outside the product. Run only text indexing and search in disposable, networkless Docker sessions (development only). | The upstream executor inherits host authority and the default database outlives the session. Isolation costs startup time and excludes direct file reads. |
| D-65 | Use GitHub for source recovery and private Drive for eligible research. Stage explicit files through maintainer tools between Drive and temporary compute. Keep legacy archives readable. | Separate retention, access and recovery domains. Local sync cannot attest server durability. Avoid duplicate source archives and shared runtime credentials. |
| D-66 | The window guards what exists only in it (1.41.0). `core.js` owns one job ticket, one navigation guard (`leaving[view]`: edits, a copy not yet taken, an unsaved draft), one drop handler and one toast. A job started on a page never opens its result over another one, lost polls are repeated, and files from Explorer wait while something is at stake. An edit redraws only the elements it touched, and every page of a long table is a table of its own with the column widths of the first, not painted while off screen. | Late answers opened documents over other pages, a finished copy was lost without a question, an edit cut a long document back to its first pages, and each view had its own partial guard. No change of the HTTP contract. [Defects and checks](quality/window-1.41.md) |

## 14. Glossary

| Term | Definition |
| --- | --- |
| Application window | Local web UI in Microsoft Edge (or the default browser) served by the window server |
| Window server | `privacyguard.app.server`: `127.0.0.1` HTTP server for the UI and `/api/*` |
| Trusted process | The PrivacyGuard Python process running the window server and `Workspace` under the user's account |
| Document worker | Isolated single-use process (AppContainer or Docker) that extracts or writes one file |
| DocumentIR | Typed extraction result: elements, structural paths, source coordinates, coverage report |
| Coverage | Required document inventory compared with processed elements; complete only with zero unsupported items |
| Finding / item | A detected span / all occurrences of one category and value in a session |
| Locked category | A category review cannot keep readable (`PR-09`) |
| Label | Replacement text in a protected copy, for example `[ИМЯ-1]` |
| Vault | Local encrypted SQLite store of original values and projections |
| Output verification | Re-extraction of a written file in a new worker and element-by-element comparison |
| Verified text export | TXT built from verified elements; the only output for incomplete coverage |
| Real / synthetic data | Original human-written source text / generated texts or fixtures |
| Checkpoint | Trained model weights kept for further training or export; a candidate until qualified |
| Annotation model | Registered open-weight language model that labels research corpora in a research runtime (`QR-15`); never part of the product |
| AI-verified dataset | Real text annotated by a calibrated AI workflow (`ai_documents_v1`, `QR-15`); evidence class E1-AI, admissible for training, development, isolated evaluation, and local-product qualification, always disclosed separately from human E1 |
