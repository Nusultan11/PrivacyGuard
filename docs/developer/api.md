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
| `analyze(name, blob)` / `analyze_text(text)` | Validates format/size (≤ 16 MiB; image files raise `IMAGE_UNSUPPORTED`), extracts in worker, runs `detection.v6` (rules plus the name model), returns `Session` (`items`, `complete`, `issues`, `notes`). |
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

## 5. Extending detection

Add a `detection_rules.Rule` (with validator) or Presidio recognizer in `detection.PRESIDIO_RULES`:
1. Register the category in `categories.py` (`test_every_detected_category_has_a_plain_name` enforces this) and decide its `locked` flag (`PR-09`).
2. Add unit tests for form/checksum (E2 correctness only, `QR-02`).
3. Measure on admitted real datasets in `evaluation/datasets.json` via `python evaluation/real_data.py`, update `docs/quality/README.md` and `docs/STATE.md`. Increment `POLICY_VERSION` on decision behavior changes (`PR-10`).

### Name model (`detection_ner.py`, D-12) and ML candidates (D-13)

Every ML step runs on Kaggle ([`QR-13`](../QUALITY.md#qr-13-ml-computation-and-experiment-records)) through `evaluation/kaggle_run.py JOB [--gpu] [--source JOB ...] [--pip name==version ...] -- COMMAND`. It uploads `src/`, `evaluation/` and `pyproject.toml` with a `SOURCE.json` as a private Kaggle dataset, runs COMMAND in a private kernel (`@OUT` = kernel output, `@IN/JOB` = output of an earlier job), waits, and downloads only aggregate files (`--fetch`, default JSON, logs, charts) plus `kaggle-receipt.json` into `%LOCALAPPDATA%\PrivacyGuard\kaggle\JOB`. `kaggle_run.py JOB --collect` waits for and downloads a job already pushed. Only a job that completed can be a `--source` (Kaggle mounts no failed kernel), so a job ends at its last step that must succeed. Requires the Kaggle CLI with a configured account; prepared corpora and checkpoints stay in the private kernel output.

| Step | Command (after `kaggle_run.py JOB [options] --`) |
| --- | --- |
| Audit and exploration | `python evaluation/data_audit.py --output @OUT/audit` |
| Corpora (dedup, leakage exclusion, 70/15/15 splits, 10,000-sample budget per role) | `python evaluation/train_ner.py prepare --work @OUT/corpus --cache /kaggle/temp/cache` |
| Baselines on development parts | `python evaluation/real_data.py --split development --language-mode mixed --ner none\|packaged --cache /kaggle/temp/cache --output @OUT/dev.json` |
| spaCy candidate (CPU) | `python evaluation/train_ner.py train --work @OUT --data @IN/<job>/corpus` |
| Transformer screen, Optuna, seeds, export (`--gpu`; export needs `--pip onnx==1.23.2 onnxruntime==1.32.0` on the GPU image) | `python evaluation/train_transformer.py screen\|tune\|train\|export --data @IN/<job>/corpus --out @OUT/...`; a model id `org/name@K` keeps only the first K pretrained layers; `export --quantization fp32 int8 ...` measures each variant (size, parity, development metrics) |
| Candidate on development parts | `python evaluation/real_data.py --split development --language-mode mixed --ner <model dir> [--ner-scope all\|cyrillic\|kazakh] [--ner-labels JSON] [--ner-threshold T]` |
| Inference-route parity of exported artifacts (thread counts, background prefetch; `--fuse` adds operator-fused copies) | `python evaluation/train_transformer.py parity --data @IN/<job>/corpus --out @OUT/parity --checkpoint-dirs <onnx dir> ...` |
| Test parts (once, frozen candidate) | `python evaluation/real_data.py --language-mode mixed --ner <model dir> ... --per-sample --output @OUT/test.json` for each system, then `python evaluation/paired_bootstrap.py <base>.json <candidate>.json --output @OUT/bootstrap.json` (per-sample counts only, no text; commit the reports without `per_sample`) |

`train_ner.py package --work <corpus> --source <model-best> --target src/privacyguard/models/ner` packages a qualified spaCy model (machine paths removed, string store reduced after proving identical entities) and prints the digest for `detection_ner.MODEL_SHA256`; prove unchanged rules with `evaluation/detection_snapshot.py --rules-only`. Replacement and rollback: [`QR-14`](../QUALITY.md#qr-14-model-lifecycle).

Load of a candidate on the workstation (`QR-07` criterion 4, `QR-10`): `evaluation/load_app.py [--kazakh | --prose] [--jobs 2] --candidate <onnx dir> [--threshold T] [--threads N] [--sync]` replaces the packaged model in the measuring process only; median of three runs interleaved with the same command without `--candidate`. Criterion 4 applies to every fixture: the CSV with and without Kazakh surnames, mixed-length prose (`--prose --rows 1000`) and two documents at once (`--jobs 2`).

`Detector(ner_model=None)` builds the rules-only detector for measurements and rule tests; the application always uses the packaged model. Model files are byte-hashed, so `.gitattributes` marks `src/privacyguard/models/**` binary.

## 6. Tests and verification

Use the project interpreter `.\.venv\Scripts\python.exe`. Skipped tests are not passed tests.

| Level | Command | Covers |
| --- | --- | --- |
| Source tree | `.\.venv\Scripts\python.exe -m pytest -q -ra` | Everything except real workers (13 skips) |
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

- **Real datasets & experiments:** `evaluation/real_data.py` automatically reads and persists pinned real datasets (`evaluation/datasets.json`) under `<storage_root>/datasets/raw/` with SHA-256 verification and zero duplicate local copies. Pass `--save-experiment` to archive reports under `experiments/`.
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

Optional agent tooling under the policy in [AGENTS.md §8](../../AGENTS.md#8-development-tooling-mcp); nothing here is installed with the product. Requirements: Node.js ≥ 20 (`npx`), `uv`, Microsoft Edge, and Docker Desktop for Structurizr. Claude Code reads [.mcp.json](../../.mcp.json) and starts the servers listed in [.claude/settings.json](../../.claude/settings.json) (`enabledMcpjsonServers`); approve Structurizr or Task Master only for the task that needs them. Codex uses an equivalent gitignored `.codex/config.toml` (`enabled = false` for on-demand servers, Serena limited by `enabled_tools`).

Measured on 2026-11-24 by MCP `initialize` + `tools/list` against the exact configuration (tool definition size ≈ characters / 4):

| Server | Pin | Tools | Definitions | Verified behavior |
|---|---|---:|---:|---|
| Serena | `oraios/serena@5e4f5cd` (v2.1.0) | 7 | ~2.9k tokens | `find_symbol CloudStorage` → `storage.py:346`; no edit, shell, or memory tools (project `read_only`) |
| Context7 | `@upstash/context7-mcp@4.7.3` | 2 | ~1.3k | `resolve-library-id presidio` → `/data-privacy-stack/presidio` |
| Playwright | `@playwright/mcp@0.0.86`, Edge | 25 (24 allowed) | ~5.6k | Loopback page opened; `https://example.com` blocked; `browser_run_code_unsafe` denied |
| Hugging Face | `https://huggingface.co/mcp` (anonymous) | 4 | ~5.3k | Read-only `hf_fs`, repo search/details |
| Structurizr | `structurizr/mcp@sha256:fc4ef98b…` | 3 | ~0.3k | `workspace.dsl` → `validate` OK; `inspect` reports only missing embedded docs/decisions (kept in ARCHITECTURE.md) |
| Task Master | `task-master-ai@0.43.1` | 12 | ~2.7k | Manual tasks, `validate_dependencies`, `next_task` work; AI tools fail without a provider; telemetry off |

Claude Code defers MCP tool definitions through tool search, so idle servers cost little context; Codex loads definitions upfront, hence the smaller default set there.

Start Structurizr only for architecture checks (DSL tools only, loopback port, read-only container, no capabilities):

```powershell
docker run -d --rm --name pg-structurizr-mcp -p 127.0.0.1:3790:3000 -e PORT=3000 --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges --memory 768m structurizr/mcp@sha256:fc4ef98b7da925d62b08c71a90eb995a527fae30e2c04b39e3041f253c135539 -dsl
```

```powershell
docker stop pg-structurizr-mcp
```

Task Master sends AI prompts and outputs to Sentry unless `.taskmaster/config.json` sets `"anonymousTelemetry": false`; keep that file and start the server only from the repository root.
