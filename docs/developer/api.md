# PrivacyGuard Developer Guide

[README](../../README.md) · [Architecture](../ARCHITECTURE.md) · [Security model](../security-model.md) · [Policy](../policies.md) · [Quality](../QUALITY.md)

The stable public Python interface is `privacyguard.protection.Workspace` (used by the desktop app). Lower-level `ingestion` and `vault` modules are also documented below for trusted local callers.

## 1. Setup

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test]"
```

Document extraction and writing require an isolated worker ([`SR-02`](../security-model.md#sr-02-isolated-document-worker)):
- **Windows AppContainer:** install with `installer/install.ps1` and set `PRIVACYGUARD_RUNTIME=%LOCALAPPDATA%\Programs\PrivacyGuard\runtime` (or run with `runtime\python.exe -I`).
- **Linux Docker:** build `containers/parser.Dockerfile` and set `PRIVACYGUARD_PARSER_IMAGE` to its immutable `sha256:...` ID (or pass `ParserSandbox(image_id)`).

`privacyguard.app.launch.find_sandbox()` returns `(sandbox, label)` or raises `LookupError`.

## 2. `Workspace` API

Working example: [examples/protect_file.py](../../examples/protect_file.py) (tested by `test_developer_example_runs`).

```python
from pathlib import Path
from privacyguard.app.launch import find_sandbox
from privacyguard.protection import Workspace

ws = Workspace(Path(r"C:\path\to\data"), find_sandbox()[0])
session = ws.analyze("contract.docx", Path("contract.docx").read_bytes())
ws.add_manual(session.session_id, "Жанар Ибраева", "PERSON")
keep = frozenset(i.item_id for i in session.items.values() if i.entity_type == "ORGANIZATION")
out = ws.protect(session.session_id, kept=keep, reversible=True)
restored = ws.restore(out.name, out.content)
text, count = ws.restore_text("Позвоните [ИМЯ-1]", out.record_id)
```

| Method | Summary |
| --- | --- |
| `analyze(name, blob)` / `analyze_text(text)` | Validates format/size (≤ 16 MiB; image files raise `IMAGE_UNSUPPORTED`), extracts in worker, runs `detection.v7` (rules plus the name and organization models), returns `Session` (`items`, `complete`, `issues`, `notes`). |
| `preview(session_id, offset=0, limit=2000)` | One page of readable elements with highlighted ranges: `{"elements": [...], "next": offset or None}`. |
| `add_manual(session_id, text, category)` / `remove_manual(session_id, item_id)` | Marks/removes non-overlapping exact occurrences (≤ 500 chars, category in `categories.CATEGORIES`). |
| `protect(session_id, kept=..., reversible=..., text_only=...)` | Applies review, renders via Presidio `AnonymizerEngine`, writes and re-verifies in worker, returns `Output`; `summary["changes"]` holds before/after pairs with replaced ranges. Incomplete coverage forces TXT; PDF is always irreversible. |
| `restore(name, blob, record_id=None)` / `restore_text(text, record_id)` | Restores labels in one Vault transaction; verifies restored files (`SR-04`). |
| `history()`, `forget(record_id)`, `find_record(blob)`, `session(id)`, `close(id)` | History inspection, permanent scope tombstoning (the record stays if the tombstone fails), SHA-256 lookup, session management (`session(id)` renews the 30-minute idle limit). |

All failures raise `ProtectionError(code, details)` with no document content; `privacyguard.messages.explain(code)` returns plain-language Russian text. Tests may pass custom `key_store=` and `sealer=` to `Workspace(...)`.

## 3. Lower-level `ingestion` and `vault`

- `ingestion.ingest_document(blob, format, *, sandbox, document_id=None, document_version=1, encoding=None, delimiter=None, first_row_header=False) -> DocumentIR`
- `ingestion.analyze_document(document, *, access_granted, profile, language="mixed", trusted_fields=None, ...) -> DocumentAnalysis`
- `ingestion.apply_review(analysis, *, keep, added, partial=False) -> DocumentAnalysis`
- `ingestion.write_document(blob, format, edits, *, sandbox, ...) -> bytes` (untrusted until re-extracted and verified per `SR-04`).
- `vault.VaultAuthority(authority_db, data_db, keys)`: `initialize()`, `enroll(scope, permissions, expires_at=...)`, `set_access(scope, epoch, permissions)`, `delete(scope, epoch)`, `purge_expired()`, `rotate_keys()`, `backup_data(dest)`, `restore_data_offline(snapshot)`, `verify_data()`.
- `vault.Vault(authority_db, data_db, keys)`: `tokenize(scope, context, analysis)`, `restore_document(scope, context, projection_id)`, `restore_fragments(scope, context, projection_id, fragments)`.
- Storage: two SQLite files on one volume (`authority.db`, `data.db`, `DELETE` journal, `synchronous=EXTRA`, `secure_delete=ON`), AES-256-GCM with per-record 256-bit salt, HMAC lookup index, `WindowsKeyStore` (user DPAPI). Rights: `Permission.TOKENIZE`, `Permission.RESTORE`.

## 4. Window HTTP API (internal)

`python -m privacyguard.app [--no-window] [--port N] [--home DIR]` binds `127.0.0.1` and requires `X-PrivacyGuard-Token` on all `/api/*` routes (`SR-06`):
- `GET /api/status`, `GET /api/categories`, `POST /api/selfcheck`
- `POST /api/ping` (optional body `{"session": id}`, sent only after keyboard or mouse activity in the review; answers `"session": "active"` or `"expired"` with a plain-language error)
- `POST /api/analyze` (`X-File-Name`), `POST /api/analyze-text`, `GET /api/jobs/<id>`
- `GET /api/sessions/<id>/preview[?offset=N]`, `POST /api/sessions/<id>/{protect,manual,unmark,close}`
- `POST /api/restore` (`X-File-Name`, optional `X-Record`), `POST /api/restore-text`
- `GET /api/history`, `DELETE /api/history/<id>`, `GET /api/downloads/<id>` (downloads and unfetched job results expire after 15 minutes)

## 5. Extending detection and ML

Add a `detection_rules.Rule` (with validator) or a Presidio recognizer in `detection.PRESIDIO_RULES`:
1. Register the category in `categories.py` (`test_every_detected_category_has_a_plain_name` enforces this) and decide its `locked` flag (`PR-09`).
2. Add E2 tests for form and checksum (`QR-02`).
3. Measure on admitted datasets with `evaluation/real_data.py` on Kaggle; update `docs/quality/README.md` and STATE. Increment `POLICY_VERSION` on decision changes (`PR-10`).

### ML jobs (Kaggle only, `QR-13`)

`evaluation/kaggle_run.py JOB [--gpu] [--source JOB ...] [--pip name==version ...] [--replace] -- COMMAND` uploads tracked product source, evaluation Python scripts and allowlisted configuration with `SOURCE.json` as a private Kaggle dataset, runs COMMAND in a private kernel (`@OUT` = this job's output, `@IN/JOB` = output of an earlier job), waits, and downloads aggregate files (`--fetch`, default JSON, logs, charts) plus `kaggle-receipt.json` into `%LOCALAPPDATA%\PrivacyGuard\kaggle\JOB`. An existing job name is refused unless `--replace` is given, because a new push replaces the job's output (checkpoints, studies). `--collect` waits for and downloads a job already pushed. Only a completed job can be a `--source`. The default `--fetch` skips `model-best`, `model-last` and `vocab` folders (a spaCy string store lists training tokens). Download a packaged model with an explicit `--fetch 'package/.*|.*\.(json|log|txt)$'`. Requires the Kaggle CLI with a configured account. If its OAuth session lapses, `$env:KAGGLE_API_TOKEN = kaggle auth print-access-token` renews it for the shell.

| Stage ([ARCHITECTURE §7.5](../ARCHITECTURE.md#75-model-lifecycle)) | Command after `kaggle_run.py JOB [options] --` |
| --- | --- |
| Audit and exploration (integrity of all parts, exploration of learning parts) | `python evaluation/data_audit.py --output @OUT/audit` |
| Preparation (dedup, leakage exclusion, 70/15/15, register budget) | `python evaluation/train_ner.py prepare --work @OUT/corpus --cache /kaggle/temp/cache [--training-budget kk=50000]` (a controlled scaling step, `QR-03`; give every later `real_data.py` run of that experiment the same `--training-budget`) |
| Post-preprocessing validation | `python evaluation/data_audit.py --output @OUT/corpus-audit --corpus @IN/<job>/corpus` |
| Baselines on development parts | `python evaluation/real_data.py --split development --language-mode mixed --ner none\|packaged --cache /kaggle/temp/cache --output @OUT/dev.json` |
| spaCy training (CPU), from scratch or continued | `python evaluation/train_ner.py train --work @OUT --data @IN/<job>/corpus [--init <spaCy pipeline dir>]` |
| Transformer screen, Optuna, seeds, export (`--gpu`; export needs `--pip onnx==1.23.2 onnxruntime==1.32.0`) | `python evaluation/train_transformer.py screen\|tune\|train\|export --data @IN/<job>/corpus --out @OUT/...`; `--model` takes a hub ID or a checkpoint directory (continued fine-tuning, for example `@IN/train-2b-k2/train/checkpoint-seed0`); `ID@K` keeps the first K layers; `export --quantization fp32 int8 ...` measures each variant |
| Development error analysis (misses, boundaries, type confusion, seen versus unseen surfaces per language and category) | `python evaluation/error_analysis.py --corpus @IN/<job>/corpus --ner none\|packaged\|<spaCy dir> [--ner-scope kazakh\|all] [--ner-labels JSON] --output @OUT/errors.json` |
| Candidate on development parts | `python evaluation/real_data.py --split development --language-mode mixed --ner <model dir> [--ner-scope all\|cyrillic\|kazakh] [--ner-labels JSON] [--ner-threshold T]` |
| Inference-route parity of exported artifacts | `python evaluation/train_transformer.py parity --data @IN/<job>/corpus --out @OUT/parity --checkpoint-dirs <onnx dir> ... [--fuse]` |
| Test parts (once, frozen candidate) | `python evaluation/real_data.py --language-mode mixed --ner <model dir> ... --per-sample --exclude-seen-by <shipped digest> --output @OUT/test.json` per system (`--exclude-seen-by` gives every system the same samples where the shipped model is scorable), then `python evaluation/paired_bootstrap.py <base>.json <candidate>.json --output @OUT/bootstrap.json`; commit reports without `per_sample` |

A registered checkpoint ([models.json](../../evaluation/models.json)) is mounted on Kaggle through the job output that produced it (`--source JOB`). If that output is gone, upload the copy from persistent storage as a private Kaggle dataset and mount it the same way.

Packaging and load:
- `train_ner.py package --work <corpus> --source <model-best> --target src/privacyguard/models/ner` packages a qualified spaCy model (machine paths removed, string store reduced after proving identical entities) and prints the digest for `detection_ner.MODEL_SHA256`; prove unchanged rules with `evaluation/detection_snapshot.py --rules-only`. Replacement and rollback: [`QR-14`](../QUALITY.md#qr-14-model-lifecycle-and-reuse).
- `evaluation/load_app.py [--kazakh | --prose] [--jobs 2] --candidate <onnx dir> [--threshold T] [--threads N] [--sync]` replaces the packaged model in the measuring process only (`QR-07` criterion 4); median of three runs interleaved with the same command without `--candidate`.
- `Detector(ner_model=None)` builds the rules-only detector for measurements and rule tests. Model files are byte-hashed, so `.gitattributes` marks `src/privacyguard/models/**` binary.

### Human annotation and admission

1. **Collect.** Start with `acquisition_candidates` in [datasets.json](../../evaluation/datasets.json). Predeclare language, domain, targets, source families and reserve. Sample complete documents, including ordinary negatives. In a local off-repository manifest record publisher URL, edition, retrieval date, original language, original SHA-256, extraction method and item-level rights decision. Verify original content and annotation rights separately, including redistribution, Kaggle processing and, for learning, shipment of weights. A copyright exception alone gives no permission to process personal data or redistribute third-party attachments. Exclude translated, generated and automatically labelled material. Store each original under `raw/<source_record>`. Prefer traceable publisher text. Use the isolated worker for file extraction. Keep originals and review files on authorized non-synced storage.
2. **Freeze.** Write UTF-8 `inventory.json` with keys `format` (`human_documents_v1`), `categories` (IDs in [categories.py](../../src/privacyguard/categories.py)), and `documents`. Each document has `document_id`, `source_group`, `source_record`, `source_sha256` (original bytes), `domain`, `language` (`kk`, `ru`, `en`, or `mixed`), and `segments` (ordered array of exact source strings). Use opaque lowercase ASCII slugs for IDs and domain. Group related editions, alternate language versions and source series consistently across releases. Freeze headings, paragraphs, cells and notes in reading order where applicable. Use sentence-only snippets in the sentence pipeline. Mixed means naturally mixed in the source. Use a separate release for each language and domain.
3. **Annotate twice.** Two independent reviewers read all segments and label every in-scope occurrence. A mention is `[segment_index, start, end, category, entity_id_or_null, exact_surface]`. Indices are zero-based Unicode code points and end is exclusive. `locate` reads a surface from stdin and prints offsets for all exact occurrences in a segment. Keep inflected forms, initials, internal punctuation and legal forms when integral to a name. Exclude titles, field labels, surrounding punctuation and whitespace. Mark identifiers as printed, with internal separators. Assign a specific category only with evidence of its type. Record genuine nested spans separately and refer ambiguity to adjudication. For `PERSON`, assign one positive document-local number to proven aliases and inflected forms of a person. Homonyms stay distinct unless context establishes identity. Other categories use `null`. Explicitly set `complete: true` even for reviewed documents with zero mentions.
4. **Resolve.** Compare both reviews. A third reviewer consults the complete document and both reviews, then supplies the full corrected annotation for each disputed document. Differences in span, type, completeness and identity grouping trigger adjudication. Keep decisions in a local review log. If a document remains unresolved, freeze a new inventory without it and redo affected attestations. The coordinator confirms human authorship and reviewer independence. The tool checks agreement and structure.
5. **Assemble and register.** The rights JSON binds `inventory_sha256` (the inventory byte hash) to `status: "approved_public_redistribution"` and three HTTPS references (`content_terms`, `annotation_terms`, `review_record`). Assembly verifies source hashes and writes an immutable local JSONL plus its SHA-256 on stdout. Authorized publication is a separate operation. Once public, register the immutable HTTPS URL and digest with `format: "human_documents_v1"`, identity `labels`, `domain`, `language`, `licence_url` (annotation), `content_licence_url`, `rights_review_url`, `public_redistribution: true` and the usual [QR-01](../QUALITY.md#qr-01-admissible-recognition-evidence) fields. Training additionally needs `deployable_training: true` and supports only monolingual PERSON/ORGANIZATION cohorts. The normal cache and `datasets/raw/` store only the approved pinned release. Keep originals, reviewer files and JSONL out of Git, MCP and uploaded Kaggle job inputs. Kaggle fetches a registered public release by digest.
6. **Audit and qualify.** Use the Kaggle commands above. Preserve official splits as separate immutable register entries. Use 70/15/15 grouped by source and near duplicates for unsplit learning cohorts. The audit counts cross-entry source-group, exact-text and shingle conflicts, including matches against registered historical samples. Independently review provenance and the [model register](../../evaluation/models.json) for known exposure. Text matching cannot establish independence from unregistered work or pretraining. Reserve entire source series or publishers where needed. Preassign distinct development, baseline and untouched qualification cohorts. Use rules-only and packaged baselines in mixed mode on the baseline cohort. Use a fresh qualification cohort once per frozen plan. Move any test used to drive changes to `reported_before`. Document metrics preserve segment boundaries and report coverage of repeated names. Wilson intervals over mentions are descriptive when mentions correlate. Paired bootstrap samples source groups for document releases. Publish aggregate support, exclusions and limitations in receipts.

```powershell
python evaluation/annotation.py <inventory> review-template reviewer-a <review-a>
python evaluation/annotation.py <inventory> review-template reviewer-b <review-b>
python evaluation/annotation.py <inventory> locate <document-id> <segment-index>
python evaluation/annotation.py <inventory> compare <review-a> <review-b> <adjudication>
python evaluation/annotation.py <inventory> assemble <review-a> <review-b> <public-release.jsonl> --adjudication <adjudication> --rights <rights> --raw <raw-folder>
```

Omit `--adjudication` if the two complete reviews agree. Use an existing local directory on a hard-link-capable filesystem (NTFS on Windows). The tool refuses to overwrite output. These commands administer human annotation and validate structure. Research computation remains in Kaggle. Contractual data remains outside the register, persistent storage and Kaggle pending [ROADMAP item 3](../ROADMAP.md).

## 6. Tests and verification

Use the project interpreter `.\.venv\Scripts\python.exe`. Skipped tests are not passed tests.

| Level | Command | Covers |
| --- | --- | --- |
| Source tree | `.\.venv\Scripts\python.exe -m pytest -q -ra` | Everything except real workers (those tests skip) |
| Linux worker | `docker build -f containers/parser.Dockerfile -t privacyguard-parser:test .`, then `$env:PRIVACYGUARD_TEST_IMAGE = docker image inspect privacyguard-parser:test --format '{{.Id}}'` | `tests/test_documents.py`, `tests/test_vault.py` |
| Windows worker | `powershell -ExecutionPolicy Bypass -File installer\install.ps1 -InstallDir <test>\PrivacyGuard -NoShortcuts -NoLaunch`, then `$env:PRIVACYGUARD_RUNTIME = "<test>\PrivacyGuard\runtime"` | `tests/test_product.py` AppContainer tests |
| Release gate | Both variables set, full suite | 0 failures, 0 skips |

Installed window check (`QR-09`): start `<test>\PrivacyGuard\runtime\python.exe -I -m privacyguard.app --no-window --port 8766 --home <test>\home`, open the printed URL (the token is in the `#` fragment), exercise each affected flow, and read the console for errors. Shortcuts and the «Apps & features» entry are verified only by an install without `-NoShortcuts`.

Regression and load tools (synthetic inputs, never quality evidence):
- `evaluation/detection_snapshot.py [--rules-only] <out.json>` — detector output snapshot; a refactor must give a byte-identical file against the previous commit (instructions in the script). `--rules-only` proves unchanged rules when the model changes.
- `evaluation/load_app.py [--rows N] [--kazakh | --prose] [--jobs N]` — analyze, preview, protect, restore timings and RSS on a generated CSV (or mixed-length multilingual TXT; N documents at once) in the configured worker; compare with the previous commit on the same host and store the receipt in `docs/quality/`.

## 7. Persistent storage and source backup

Persistent storage is a maintainer tool; the application never uses it ([`SR-15`](../security-model.md#sr-15-persistent-storage-development-only)). Configure it on a development machine via `PRIVACYGUARD_STORAGE_ROOT` or the repository's gitignored `.privacyguard-storage.json` (there is no per-user pointer):

```powershell
python -m privacyguard.storage configure "G:\Мой диск\PrivacyGuard"
python -m privacyguard.storage init
python -m privacyguard.storage status
```

- **Datasets and receipts:** `evaluation/real_data.py` reads and persists pinned datasets under `<storage_root>/datasets/raw/` with SHA-256 verification; `--save-experiment` archives the report under `experiments/`.
- **Checkpoints:** `python -m privacyguard.storage migrate <file> models/checkpoints --name <family>-<variant>-<digest8>/<file>` copies with SHA-256 verification; record the path and hash in [models.json](../../evaluation/models.json).
- **Vault and history stay local:** storage refuses keys, secrets and every SQLite database, including encrypted Vault and history files. For a local Vault backup use `VaultAuthority.backup_data(dest)` and `restore_data_offline(snapshot)` on the same volume.
- **Bounded local cache:** `python -m privacyguard.storage prune-cache` cleans temporary and expired local cache files.

### Source backup

At the end of each work cycle, create and verify a Git archive of `HEAD` in persistent storage (tree-hash check against `HEAD^{tree}` runs automatically):

```powershell
python -m privacyguard.storage backup-source cycle-YYYYMMDD
```

To restore and verify a source archive:

```powershell
python -m privacyguard.storage restore-source cycle-YYYYMMDD C:\path\to\restore
```

Record the identifier, commit, location, and tree-hash verification in [STATE.md](../STATE.md).

## 8. Development MCP servers

Usage policy: [AGENTS.md §6](../../AGENTS.md#6-mcp-policy). [.mcp.json](../../.mcp.json) defines commands, endpoints and pinned package versions for both clients. Requirements: Node.js ≥ 20 (`npx`), `uv`, Microsoft Edge, and Docker Desktop for Structurizr. Nothing here is installed with the product.

- **Claude Code** reads [.mcp.json](../../.mcp.json) and starts the servers listed in `enabledMcpjsonServers` of [.claude/settings.json](../../.claude/settings.json) (Serena, Context7). Approve an on-demand server only for the session that needs it (the approval prompt, or the gitignored `.claude/settings.local.json`), and withdraw it afterwards.
- **Codex** uses the generated, gitignored `.codex/config.toml`. Run the sync after editing server definitions or project approvals, then reopen the client in the trusted project. The sync preserves unrelated project settings and limits Serena and Playwright tools according to project policy.
- Claude Code defers tool definitions through tool search; Codex loads them upfront.

```powershell
.\.venv\Scripts\python.exe tools\sync_mcp.py
.\.venv\Scripts\python.exe tools\sync_mcp.py --check
```

For an on-demand Codex server, run the sync with `--enable <server>` before opening the session. Run it without that option afterwards to restore the project defaults. Use `codex mcp list` and Claude Code's `/mcp` to inspect client status.

Structurizr (DSL tools only, loopback port, read-only container, no capabilities):

```powershell
docker run -d --rm --name pg-structurizr-mcp -p 127.0.0.1:3790:3000 -e PORT=3000 --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges --memory 768m structurizr/mcp@sha256:fc4ef98b7da925d62b08c71a90eb995a527fae30e2c04b39e3041f253c135539 -dsl
```

```powershell
docker stop pg-structurizr-mcp
```

`structurizr/cli:latest` accepts invalid files and is not evidence. Task Master sends prompts to Sentry unless `.taskmaster/config.json` sets `"anonymousTelemetry": false`; keep that file and start the server only from the repository root.
