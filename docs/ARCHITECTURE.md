# PrivacyGuard Architecture

Type: descriptive. This document describes the architecture of version 1.0.0 as implemented. It does not create requirements; requirements are in [security-model.md](security-model.md), [policies.md](policies.md), and [QUALITY.md](QUALITY.md). The C4 model is [workspace.dsl](workspace.dsl). Proposed changes are listed separately in [section 11](#11-proposed-architecture).

## 1. System context

PrivacyGuard is a modular Python 3.12 monolith that runs on one Windows computer under the user's account. It has no server component and no outbound network interface.

| Actor or system | Relation |
| --- | --- |
| User | Selects a document or pastes text, reviews findings, chooses the protection method, saves, restores, and manages history in the application window. |
| Developer | Calls the `Workspace` Python interface or the lower-level library. |
| Operator | Runs the lower-level console `privacyguard-chat` in a trusted Windows session. |
| Microsoft Edge | Renders the application window in app mode. The default browser is used when Edge is absent. |
| Windows | Provides AppContainer, Job Objects, and DPAPI. |
| Docker Engine (optional) | Runs Linux document workers and the mock provider worker for the library and console profiles. |
| python.org, PyPI | Serve pinned installation files. Used only by the installer. |
| Claude Code, Codex | Produce a public operation plan for the operator. They have no interface to PrivacyGuard. |
| External LLM provider | Not connected. The route is closed (`SR-09`). |

## 2. Deployment profiles

| Profile | Components | Document worker | Status |
| --- | --- | --- | --- |
| Desktop application | Edge window, window server, `Workspace`, Vault, history | Windows AppContainer | Product profile |
| Library | `Workspace` or lower-level modules in a developer process | AppContainer of an installed runtime, or Linux Docker | Supported for developers |
| Operator console | `privacyguard-chat`, `LLMGateway`, Security Gate, Vault, mock provider | Linux Docker | Lower-level profile from releases 0.7–0.10, kept and tested |
| Batch | `LocalBatch` over Vault and a sandbox | AppContainer or Docker | Lower-level profile for up to 100,000 records |

### 2.1 Desktop application

```
 Edge app window                       Trusted process (user's Windows account)
 ┌──────────────────────────┐  HTTP   ┌──────────────────────────────────────────────────────┐
 │ HTML/JS, no external     │127.0.0.1│ app.server: launch token, Host/Origin checks, CSP     │
 │ resources; token in the  ├────────►│ protection.Workspace: analyze, review, protect,       │
 │ URL fragment             │         │   verify, restore, history                            │
 └──────────────────────────┘         │   detection: Presidio RecognizerRegistry + NoOpNlp    │
                                      │   policies detection.v5 → ingestion.apply_review      │
                                      │   Presidio AnonymizerEngine → labeled text            │
                                      │   vault: SQLite + AES-256-GCM + DPAPI; history        │
                                      └──────────────┬───────────────────────────────────────┘
                                                     │ anonymous pipes, one request
                                      ┌──────────────▼───────────────────────────────────────┐
                                      │ Document worker: AppContainer, 0 capabilities, Job   │
                                      │ Object (or Linux Docker): extract or write one file  │
                                      └──────────────────────────────────────────────────────┘
```

The installer places the runtime in `%LOCALAPPDATA%\Programs\PrivacyGuard\runtime` and writes the marker `privacyguard-runtime.json`. `privacyguard.app.launch.find_sandbox()` selects the AppContainer worker when the marker reports a granted runtime. It falls back to Docker only when `PRIVACYGUARD_PARSER_IMAGE` is set. Without a sandbox the window starts in an error state and no document can be analyzed.

## 3. Components

| Module (`src/privacyguard/`) | Responsibility |
| --- | --- |
| `app/__main__.py`, `app/launch.py` | Start the trusted process, select the sandbox, open the Edge app window. |
| `app/server.py`, `app/static/` | Window server and window UI. Runs operations as background jobs (2 threads), keeps downloads in memory, stops when the window is gone. |
| `protection.py` | `Workspace`: sessions, items, manual marks, column suggestions, protection, label rendering, output verification, restoration, history. |
| `ingestion.py` | `ingest_document`, `write_document` (worker calls), `analyze_document` (policy over every element), `apply_review`. |
| `_sandbox.py`, `_win_sandbox.py` | Start and verify document workers: `WindowsSandbox` (AppContainer) and `ParserSandbox` (Docker). |
| `_parser_worker.py`, `_parser_isolation.py`, `_extract_*.py`, `_ooxml.py`, `_document_extract.py`, `_write_document.py` | Worker side: isolation self-check, format extractors, inventory, writer. |
| `document_ir.py`, `segments.py` | DocumentIR, coverage report, issue codes, source-text coordinate contract. |
| `detection.py`, `detection_rules.py`, `detection_context.py`, `detection_prose.py`, `detection_text.py`, `validation.py` | Presidio-based detection, rule configuration, field and header grammars, free-text cues, search normalization, validators. |
| `policies.py`, `categories.py` | Protection decisions (`PR-*`) and the category registry. |
| `tokenization.py` | Typed projection fragments: `Text`, `TokenRef`, `Mask`. |
| `vault.py`, `_vault_store.py`, `vault_keys.py` | Scoped pseudonymization, authorization, restoration, encryption, DPAPI key store. |
| `computation.py` | `SecureComputation` over registered table cells. |
| `batch.py` | `LocalBatch`: sequential processing of a manifest. |
| `llm_gate.py`, `llm_gateway.py`, `_llm_jobs.py`, `_llm_protocol.py`, `_provider_worker.py`, `_provider_https.py`, `_provider_routes.py` | Security Gate, job orchestration, durable job journal, wire protocol, provider worker, restricted HTTPS adapter, route registry (empty). |
| `cli.py`, `agent_plan.py`, `skills/privacyguard-local/SKILL.md` | Operator console, public agent plan, shipped skill. |
| `doctor.py`, `messages.py` | Self-check and plain-language messages for error codes. |

Component rules:

- Workers return only the DocumentIR schema. The trusted process assigns identifiers, scopes, and versions.
- The window, the API, and the computation broker have no general Vault read interface.
- Domain modules do not import provider SDKs. Runtime code does not use development MCP tools.

## 4. Data flows

### 4.1 Analysis

1. The window posts the file bytes and name, or pasted text, to `/api/analyze` or `/api/analyze-text`. The server starts a background job.
2. `detect_format` checks the extension, size (16 MiB), and file signature.
3. `ingest_document` sends the bytes to a new worker, which returns DocumentIR with a coverage report. CSV and TXT are tried as UTF-8 and then Windows-1251. For an ambiguous CSV delimiter, the most frequent delimiter of the first line is tried and the user is told.
4. `analyze_document` runs `PolicyEngine.evaluate` on every element with profile `financial_analysis` in the local channel. Incomplete coverage produces a decision with reason `COVERAGE_INCOMPLETE`; the analysis continues for the verified text export.
5. `Workspace` groups findings into items (one item per category and exact value) with confidence `high`, `medium`, or `low`, and adds column suggestions ([`PR-11`](policies.md#pr-11-column-header-suggestions)).
6. The session (document, analysis, items) is kept in memory. It expires after 30 minutes without use.

### 4.2 Review and protection

1. The user keeps items readable, adds manual marks, and chooses reversible or irreversible protection. The window sends `kept`, `reversible`, and `text_only`.
2. `apply_review` turns the decisions into review evidence ([`PR-08`](policies.md#pr-08-human-review)).
3. Reversible protection (complete coverage, not PDF): the Workspace enrolls a new Vault scope with `TOKENIZE | RESTORE` and a 365-day term, `Vault.tokenize` stores the values and the projection, and labels are assigned per reference. Irreversible protection assigns labels without storing values.
4. Labels have the form `[TAG-N]`, with tags from `categories.py`. When the document already contains label-shaped text, a random suffix `#xxxx` is added to every label.
5. Presidio `AnonymizerEngine` renders the protected text of each element. The workspace compares the result with direct span replacement; a difference fails with `OUTPUT_UNVERIFIED`.
6. Author and organization fields of DOCX and XLSX are cleared; PDF metadata is removed.
7. The worker writes the copy (section 6). The trusted process verifies it (section 4.3). Incomplete coverage or `text_only` produces the verified text export instead.
8. For reversible protection, the history record (sealed name, options, projection ID, scope, label map; clear SHA-256 of the released file) is written after verification. The output is kept for download for 15 minutes.

### 4.3 Output verification

A new worker extracts the written file. The trusted process compares paths, texts, and value kinds of every element with the expected result, or, for PDF, checks pages, metadata, and the absence of replaced fragments ([`SR-04`](security-model.md#sr-04-output-verification)). On mismatch the file is withheld and the new Vault scope is deleted.

### 4.4 Restoration

1. File: the Workspace finds the history record by the SHA-256 of the file or by an explicit record ID, extracts the file in a worker (complete coverage required), and collects the labels.
2. Text: the user selects the record; labels are collected from the text.
3. All known labels are resolved in one `Vault.restore_fragments` transaction.
4. File restoration writes the values through the worker and verifies the result. Text restoration returns the text and the count of restored labels. The window asks for confirmation before showing values.

### 4.5 History deletion and expiry

`forget` tombstones the scope through `VaultAuthority.delete` and removes the history record. At start, `Workspace` verifies the Vault and purges expired scopes. Restoration after deletion or expiry fails with `RESTORE_NOT_FOUND` or a Vault code.

### 4.6 Lower-level gateway flow

`LLMGateway` (`submit`, `run`, `status`, `cancel`, `result`) extracts a document in a Docker worker, analyzes it, tokenizes it in the Vault, builds a closed projection, asks the Security Gate for a one-time permit, commits a durable reservation, and exchanges the approved bytes with the provider worker. Only the offline mock is enabled; the HTTPS route registry is empty, so `--https` fails with `ROUTE_UNQUALIFIED` before the document or Vault is opened. The response is validated against the reference registry of the round. A preselected computation runs after the last round. Job states: `RECEIVED`, `EXTRACTING`, `PROTECTING`, `WAITING_PROVIDER`, `COMPUTING`; terminal: `SUCCEEDED`, `BLOCKED`, `FAILED`, `CANCELLED`. Contract details: [core-api.md](developer/core-api.md#llm-gateway-and-console).

### 4.7 Batch flow

`LocalBatch.run` consumes ordered, non-overlapping parts of up to 100,000 records, one part at a time. For each part it checks scope, extracts, reconciles the declared record count with DocumentIR, applies the policy, commits a Vault projection, optionally runs an approved computation, and emits a receipt. Rejected parts produce receipts with codes; a general failure leaves the current and later parts unprocessed. Contract details: [core-api.md](developer/core-api.md#localbatch).

## 5. Detection and Presidio integration

- `Detector` builds a Presidio `RecognizerRegistry` for `kk`, `ru`, and `en` with an explicit `NoOpNlpEngine`. No NLP model is loaded and no network access occurs.
- PrivacyGuard rules (`detection_rules.py`, `detection_context.py`, `detection_prose.py`) run as Presidio `EntityRecognizer` adapters. Presidio predefined recognizers add checksum-validated credit cards (Luhn), IBAN of any country (mod 97), crypto wallets, and IP addresses.
- PrivacyGuard keeps the functions Presidio does not provide: KZ and RU validators (IIN, BIN, document numbers, SNILS), search normalization with a map back to original Unicode coordinates (`DetectionText`, including canonical composition), merging of overlapping findings without unprotected tails, and the inventory of executed rules for fail-closed checks.
- Built-in patterns are skipped when a required feature is absent (for example a digit for numbers or `@` for e-mail); the rule still counts as executed. Custom rules receive the original text.
- Each rule pass has a 2-second regular-expression timeout. A timeout or recognizer failure blocks the segment.
- Context labels come only from a trusted schema (`DetectionContext`) keyed by structural path. Table headers read from a document are used only for suggestions.
- Offsets are half-open Unicode code-point ranges in one segment.

## 6. Documents, coverage, and writing

| Format | Extraction | Incomplete coverage or rejection | Protected copy |
| --- | --- | --- | --- |
| PDF | Text blocks in PyMuPDF order, line boundaries, block bounding boxes; inventory of xref objects, page content, visible and invisible drawing; text matched to the glyph trace | Images and scans, forms, annotations, attachments, actions, vector or unknown content, layers, unconfirmed fonts, and text mismatches give partial coverage. Encryption, damage, and limits reject the file | `apply_redactions` removes the text; metadata removed; irreversible only |
| DOCX | Transitional OOXML after ZIP, content-type, and relationship checks: paragraphs, headings, run ranges, nested tables, headers, footers, metadata | Fields, tracked changes, comments, footnotes, drawings, objects, macros, external relationships, and unknown parts give partial coverage. Manifest, ZIP, or XML errors reject the file | Byte-level patch of `w:t` text nodes; markup and styles unchanged; author fields cleared |
| XLSX | Sheets, rows, cells, shared and inline strings, headers, footers, regular comments, hidden sheets, rows, and columns; numbers kept as the exact OOXML lexeme | Formulas are `FORMULA_UNVERIFIED`; external links, macros, drawings, VML, and unknown parts block completeness. Damaged coordinates or numbers reject the file | Byte-level patch of text nodes; a replaced number becomes a string; author fields cleared |
| CSV | Strict UTF-8, UTF-8 or UTF-16 with BOM, or explicit `utf-16-le`, `utf-16-be`, `cp1251`, `cp1252`; explicit or single multi-column delimiter among `,` `;` tab `|`; quotes and in-field line breaks preserved | Ambiguous dialect, broken quotes, uneven rows, decoding errors, and control characters reject the file | Span replacement in the decoded text; encoding, quoting, and delimiter preserved |
| TXT | Strictly decoded lines (UTF-8 or Windows-1251 in the application) | Decoding errors reject the file | Span replacement with the original encoding |

Every ZIP entry is checked against its local and central records, CRC, and limits. Macros, OLE, unknown XML parts, and Strict OOXML block completeness or reject the file. ZIP64, archive comments, and extra ZIP fields are outside the profile. A missing XLSX cell differs from an explicitly empty one.

## 7. Resource limits

Values are taken from the code (`document_ir.py`, `_parser_protocol.py`, `_ooxml.py`, `_extract_*.py`, `protection.py`, `app/server.py`, `computation.py`, `_llm_*.py`, `batch.py`).

| Area | Limit |
| --- | --- |
| Input file | 16 MiB |
| Worker response | 32 MiB |
| Inventory entries / one value | 150,000 / 250,000 code points |
| ZIP | 2,048 parts; 64 MiB uncompressed; 16 MiB per part; ratio ≤ 500:1 |
| XML | depth 64; 500,000 nodes per part; 128 attributes per node |
| PDF / XLSX | 512 pages, 40,000 xref slots / 512 sheets |
| Document worker | 384 MiB memory, no swap, 1 process, 12 s CPU, 25 s wall time (AppContainer: Job Object limits, kill on close, UI restrictions; Docker: 1 CPU, PIDs 1) |
| Regular expression | 2 s per rule pass |
| Session / download / manual mark | 30 min idle / 15 min / 500 characters |
| Window server shutdown | 90 s after the last window ping; 600 s if the window never connected; running jobs complete first |
| Restore records | 365 days |
| Vault restoration | 32 MiB of restored text; 150,000 fragments; SQLite lock wait 5 s |
| Computation | 10,000 operands per table; 64 tables and 192 results per scope epoch; 48-character input lexeme; permit 60 s; result 300 s; 32 calls per user per 60 s |
| Gateway | 64 KiB request, 16 KiB response, 256 projection fields, 128 answer nodes per round; job TTL 300 s; 100 s run deadline; 64 queued and 4 active jobs per Core; 256 live journal records |
| Batch | 1 to 100,000 records per run |

## 8. Interfaces

| Interface | Stability | Reference |
| --- | --- | --- |
| `privacyguard.protection.Workspace` | Stable public Python interface | [developer/api.md](developer/api.md) |
| Lower-level library (`ingestion`, `vault`, `computation`, `batch`, `llm_gateway`) | Supported, versioned with the package | [developer/core-api.md](developer/core-api.md) |
| Window HTTP API (`/api/*`) | Internal; changes with the window | [developer/api.md](developer/api.md#application-window) |
| `privacyguard` (GUI entry point) / `python -m privacyguard.app [--no-window] [--port N] [--home DIR]` | Stable | [admin/deployment.md](admin/deployment.md) |
| `privacyguard-doctor [--quiet]` | Stable; exit code 0 means ready | [admin/deployment.md](admin/deployment.md#diagnostics) |
| `privacyguard-chat` | Lower-level operator console | [developer/core-api.md](developer/core-api.md#llm-gateway-and-console) |
| `privacyguard-agent skill \| plan {summary,sum}` | Public plan helper | [agent-integration.md](agent-integration.md) |

Environment variables: `PRIVACYGUARD_RUNTIME` (installed AppContainer runtime), `PRIVACYGUARD_PARSER_IMAGE` (Docker image for the application and library), `PRIVACYGUARD_TEST_IMAGE` and `PRIVACYGUARD_TEST_PROVIDER_IMAGE` (images for tests).

## 9. Failure behavior

| Failure | Behavior | User message (title) |
| --- | --- | --- |
| No sandbox at start | Window opens in error state; analysis disabled | «Защищённая среда обработки недоступна» |
| Worker isolation not confirmed, crash, or timeout | Operation stops (`SANDBOX_UNAVAILABLE`, `PARSER_FAILED`, `PARSER_TIMEOUT`) | «Защищённая среда обработки недоступна», «Не удалось разобрать документ», «Обработка заняла слишком много времени» |
| Invalid, encrypted, legacy, or oversized file | Rejected before analysis | Specific message per code |
| Incomplete coverage | Verified text export only | «Документ проверен не полностью» |
| Finding in an element the writer cannot change | `OUTPUT_UNSUPPORTED`; text export offered | «Этот документ нельзя сохранить в исходном формате» |
| Verification mismatch | File withheld, Vault scope deleted (`OUTPUT_UNVERIFIED`) | «Защищённый файл не прошёл проверку» |
| Detection timeout or recognizer failure | Analysis blocked (`DETECTION_TIMEOUT` or another detection code) | «Проверка текста заняла слишком много времени» or «Не удалось завершить операцию» |
| Vault or key error | Operation stops; no plaintext fallback | «Хранилище PrivacyGuard недоступно», «Ключ защиты недоступен» |
| Session expired | `SESSION_EXPIRED` | «Документ больше не открыт» |
| Unexpected exception | `INTERNAL`; no exception text returned | «Не удалось завершить операцию» |

Messages and actions for every code are in `src/privacyguard/messages.py`; the user-facing list is in the [user guide](user/guide.md#messages).

## 10. Design decisions

| ID | Decision | Rationale |
| --- | --- | --- |
| D-01 | Presidio is the detection and anonymization engine | Proven registry and anonymizer; predefined checksum recognizers; one extension point for future models |
| D-02 | No NLP model in 1.0 | No admitted real kk/ru training corpus; available ru and multilingual models were trained on automatically labeled data; see [quality report](quality/README.md#training-and-model-decision) |
| D-03 | AppContainer worker for the desktop; Docker kept for the library | Isolation without Docker or administrator rights for ordinary users |
| D-04 | Local web window served on loopback | No Electron or .NET runtime; one Python codebase |
| D-05 | Byte-level editing of XML text nodes | Keeps styles, tables, and unknown markup unchanged |
| D-06 | Verification by re-extraction in a new worker | The writer is untrusted; only an independent extraction proves the result |
| D-07 | One Vault transaction for all labels of a restoration | Per-label reads did not finish within 12 minutes on a 112,004-cell table |
| D-08 | One trusted process, one document per request, no external OCR, RAG, or heavy infrastructure | Small attack surface and deployment without administration |
| D-09 | Cloud profile closed | Formal-identifier thresholds are not proven on admitted data; provider and egress isolation not qualified |

## 11. Proposed architecture

These items are not implemented. Their status and exit criteria are in the [ROADMAP](ROADMAP.md).

- A local statistical recognizer for `PERSON` and `ORGANIZATION` added to the Presidio registry (for example through `SpacyNlpEngine`), as an additional evidence source under the same policy and review.
- Local OCR for images and scans, Excel formula handling, PDF redaction graphics, and PPTX, each with write verification.
- A signed installer with verified automatic updates.
- A qualified HTTPS provider route (`SR-09`). The adapter supports one JSON POST to a static IPv4 address, TLS name, and path over a pre-opened TLS channel, without redirects, proxies, DNS from the request, reconnection, compression, or chunked responses.

Enterprise identity, multi-user tenancy, and a REST service appeared in earlier designs. They have no roadmap item and are not part of the planned architecture.
