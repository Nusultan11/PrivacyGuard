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
| `analyze(name, blob)` / `analyze_text(text)` | Validates format/size (≤ 16 MiB), extracts in worker, runs `detection.v5`, returns `Session` (`items`, `complete`, `issues`, `notes`). |
| `preview(session_id, limit=3000)` | Ordered readable elements with highlighted ranges. |
| `add_manual(session_id, text, category)` / `remove_manual(session_id, item_id)` | Marks/removes non-overlapping exact occurrences (≤ 500 chars, category in `categories.CATEGORIES`). |
| `protect(session_id, kept=..., reversible=..., text_only=...)` | Applies review, renders via Presidio `AnonymizerEngine`, writes and re-verifies in worker, returns `Output`. Incomplete coverage forces TXT; PDF is always irreversible. |
| `restore(name, blob, record_id=None)` / `restore_text(text, record_id)` | Restores labels in one Vault transaction; verifies restored files (`SR-04`). |
| `history()`, `forget(record_id)`, `find_record(blob)`, `session(id)`, `close(id)` | History inspection, permanent scope tombstoning, SHA-256 lookup, session management. |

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
- `GET /api/status`, `GET /api/categories`, `POST /api/ping`, `POST /api/selfcheck`
- `POST /api/analyze` (`X-File-Name`), `POST /api/analyze-text`, `GET /api/jobs/<id>`
- `GET /api/sessions/<id>/preview`, `POST /api/sessions/<id>/{protect,manual,unmark,close}`
- `POST /api/restore` (`X-File-Name`, optional `X-Record`), `POST /api/restore-text`
- `GET /api/history`, `DELETE /api/history/<id>`, `GET /api/downloads/<id>`

## 5. Extending detection

Add a `detection_rules.Rule` (with validator) or Presidio recognizer in `detection.PRESIDIO_RULES`:
1. Register the category in `categories.py` (`test_every_detected_category_has_a_plain_name` enforces this) and decide its `locked` flag (`PR-09`).
2. Add unit tests for form/checksum (E2 correctness only, `QR-02`).
3. Measure on admitted real datasets in `evaluation/datasets.json` via `python evaluation/real_data.py`, update `docs/quality/README.md` and `docs/STATE.md`. Increment `POLICY_VERSION` on decision behavior changes (`PR-10`).

## 6. Tests

```powershell
python -m pytest -q -ra
```

Set `PRIVACYGUARD_RUNTIME` to enable AppContainer worker tests (`tests/test_product.py`), and `PRIVACYGUARD_TEST_IMAGE` to enable Linux Docker worker tests (`tests/test_documents.py`, `tests/test_vault.py`). Skipped tests are not passed tests.

## 7. Source backup

At the end of each work cycle, archive `HEAD` outside the working tree and verify its Git tree hash:

```powershell
$id = 'cycle-YYYYMMDD'
$dir = 'C:\Users\nurs\backups\privacyguard'
git archive --format=zip --output "$dir\$id.zip" HEAD
(Get-FileHash "$dir\$id.zip" -Algorithm SHA256).Hash.ToLower() + "  $id.zip" | Set-Content -Encoding ascii "$dir\$id.zip.sha256"
```

Extract to a temporary folder, run `git init; git add -A; git write-tree`, and confirm equality with `git rev-parse HEAD^{tree}`. Record the identifier, commit, location, and check in [STATE.md](../STATE.md).
