# PrivacyGuard Developer Guide

[README](../../README.md) · [Architecture](../ARCHITECTURE.md) · [Security model](../security-model.md) · [Lower-level library](core-api.md) · [Quality rules](../QUALITY.md)

Version 1.0 has one stable programming interface: `privacyguard.protection.Workspace`. The application window uses the same interface. Lower-level modules are described in [core-api.md](core-api.md).

## Setup

PrivacyGuard is a local Python 3.12 library. It has no network API by design: documents and keys never leave the trusted process.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test]"
```

Documents are extracted and written only in an isolated document worker ([`SR-02`](../security-model.md#sr-02-isolated-document-worker)). Use one of two options:

| Isolation | How to get it | Use |
| --- | --- | --- |
| Windows AppContainer | Install the program with the [installer](../admin/deployment.md), then set `PRIVACYGUARD_RUNTIME=%LOCALAPPDATA%\Programs\PrivacyGuard\runtime`, or run your code with the installed `runtime\python.exe -I` | Windows workstations |
| Linux Docker | Build `containers/parser.Dockerfile` and pass the image ID to `ParserSandbox` or `PRIVACYGUARD_PARSER_IMAGE` | Servers, CI with Docker |

`privacyguard.app.launch.find_sandbox()` returns `(sandbox, label)` for the available option and raises `LookupError` when none is available. Without a sandbox, documents cannot be analyzed; this is an enforced restriction, not a setting.

## End-to-end example

The working example is [examples/protect_file.py](../../examples/protect_file.py); `test_developer_example_runs` executes it.

```python
from pathlib import Path
from privacyguard.app.launch import find_sandbox
from privacyguard.protection import Workspace, ProtectionError

workspace = Workspace(Path(r"C:\path\to\private-data"), find_sandbox()[0])
session = workspace.analyze("contract.docx", Path("contract.docx").read_bytes())
for item in session.items.values():
    print(item.item_id, item.entity_type, item.confidence, item.locked, len(item.occurrences))

workspace.add_manual(session.session_id, "Жанар Ибраева", "PERSON")    # A miss found by the reviewer.
keep = frozenset(i.item_id for i in session.items.values() if i.entity_type == "ORGANIZATION")
output = workspace.protect(session.session_id, kept=keep, reversible=True)
Path(output.name).write_bytes(output.content)                         # "contract (защищено).docx"

restored = workspace.restore(output.name, output.content)              # Requires a history record.
text, count = workspace.restore_text("Позвоните [ИМЯ-1]", output.record_id)
```

`Workspace(home, sandbox)` uses `WindowsKeyStore` (DPAPI) and DPAPI-sealed history by default. Tests pass `key_store=` and `sealer=` replacements.

## Methods

| Method | Input | Result |
| --- | --- | --- |
| `analyze(name, blob)` | File name (the extension selects the format) and bytes up to 16 MiB | `Session`: `items` (unique category and value pairs with all occurrences), `complete`, `issues` (codes of unchecked parts), `notes` (`ENCODING_CP1251`, `DELIMITER_GUESSED`) |
| `analyze_text(text)` | Non-empty string | `Session` of format TXT |
| `preview(session_id, limit=3000)` | — | Readable elements with marked ranges, in document order |
| `add_manual(session_id, text, category)` | Exact fragment up to 500 characters and a category from `privacyguard.categories.CATEGORIES` | New `Item` with every occurrence that does not overlap an existing finding |
| `remove_manual(session_id, item_id)` | ID of a manual item | — |
| `protect(session_id, kept=..., reversible=..., text_only=...)` | `kept`: item IDs to keep readable | `Output(name, media_type, content, summary, record_id)`. Incomplete coverage always yields the verified TXT export; PDF is always irreversible |
| `restore(name, blob, record_id=None)` | Protected DOCX, XLSX, CSV, or TXT | `Output` with the original values. The record is found by the SHA-256 of the file or passed explicitly |
| `restore_text(text, record_id)` | Labeled text | `(text, number of restored labels)` |
| `history()`, `forget(record_id)`, `find_record(blob)` | — | Records with `active` flag; `forget` destroys the record's Vault scope; `find_record` looks up by SHA-256 |
| `session(session_id)`, `close(session_id)` | — | Access or discard an in-memory session (30-minute idle expiry) |

`Item.source` is `detector` (Presidio and PrivacyGuard rules), `column` (header suggestion; becomes protection only through review), or `manual`. `Item.locked=True` means the value cannot be kept readable ([`PR-09`](../policies.md#pr-09-locked-categories)). `Item.confidence` is `high`, `medium`, or `low`.

## Errors

Every failure raises `ProtectionError` with a stable `code` and no document content. `privacyguard.messages.explain(code)` returns the Russian title, explanation, and action shown in the window.

| Code | When |
| --- | --- |
| `FILE_TYPE_UNSUPPORTED`, `FORMAT_INVALID`, `INPUT_INVALID`, `OFFICE_ENCRYPTED_OR_LEGACY`, `PDF_ENCRYPTED` | The file cannot be accepted |
| `RESOURCE_LIMIT`, `PARSER_TIMEOUT` | Limits exceeded: 16 MiB, 150,000 elements, 384 MiB memory, or 12 s CPU of the worker |
| `SANDBOX_UNAVAILABLE`, `PARSER_FAILED`, `RESPONSE_INVALID` | The worker did not start, did not confirm its isolation, or returned an invalid response |
| `ENCODING_INVALID`, `CSV_DIALECT_AMBIGUOUS`, `CSV_STRUCTURE_INVALID` | Text or table is ambiguous |
| `DETECTION_TIMEOUT` and other detection codes | Detection failed closed ([`PR-07`](../policies.md#pr-07-detection-failure)) |
| `REVIEW_LOCKED`, `REVIEW_OVERLAP`, `REVIEW_INVALID`, `REVIEW_BLOCKED`, `MANUAL_NOT_FOUND` | A review decision violates the policy |
| `OUTPUT_UNSUPPORTED` | A finding is in an element the writer does not change. Use `text_only=True` |
| `OUTPUT_UNVERIFIED` | Re-extraction did not match. The file is withheld and the record's Vault scope is deleted |
| `RESTORE_NOT_FOUND`, `RESTORE_NO_LABELS`, `RESTORE_PDF`, `COVERAGE_INCOMPLETE`, `AUTH_SCOPE_INVALID`, `KEY_UNAVAILABLE` | Restoration is impossible |
| `VAULT_UNAVAILABLE`, `VAULT_INTEGRITY` | The Vault cannot be opened or verified |
| `SESSION_EXPIRED` | The session was idle for more than 30 minutes |

## Guarantees

The guarantees of `Workspace` are the security requirements [`SR-02`](../security-model.md#sr-02-isolated-document-worker) to [`SR-08`](../security-model.md#sr-08-restoration), [`SR-10`](../security-model.md#sr-10-review-boundaries), and [`SR-11`](../security-model.md#sr-11-errors-and-diagnostics). In short: parsing and writing only in the worker; every written file verified; incomplete coverage gives text only; reversible labels only through `Vault.tokenize`; no public Vault read method; no outbound route from `Workspace`.

## Application window

`python -m privacyguard.app` starts the window server on `127.0.0.1` with a random port and opens an Edge app window. Every `/api/*` request requires the header `X-PrivacyGuard-Token` with the per-launch key, delivered to the window in the URL fragment ([`SR-06`](../security-model.md#sr-06-window-server)). This is the internal interface of the window, not an integration API; it changes together with the window.

| Route | Purpose |
| --- | --- |
| `GET /api/status`, `GET /api/categories`, `POST /api/ping` | Readiness, category list, keep-alive |
| `POST /api/analyze` (body: file bytes; header `X-File-Name`), `POST /api/analyze-text` | Start an analysis job |
| `GET /api/jobs/<id>` | Job progress and result |
| `GET /api/sessions/<id>/preview` | Document preview with marks |
| `POST /api/sessions/<id>/protect`, `…/manual`, `…/unmark`, `…/close` | Protection job, manual mark, remove mark, close session |
| `POST /api/restore` (header `X-File-Name`, optional `X-Record`), `POST /api/restore-text` | Restoration |
| `GET /api/history`, `DELETE /api/history/<id>` | History list, delete keys |
| `GET /api/downloads/<id>` | Download a prepared output (kept 15 minutes) |
| `POST /api/selfcheck` | Self-check job |

## Extending detection

New identifier formats are added as a `privacyguard.detection_rules.Rule` with a validator, or as a Presidio recognizer in `detection.PRESIDIO_RULES`. Then:

1. Add the category with a plain user-facing name to `privacyguard/categories.py`. `test_every_detected_category_has_a_plain_name` checks this. Decide whether the category is locked ([`PR-09`](../policies.md#pr-09-locked-categories)).
2. Cover the rule with unit tests of form and checksum. They prove correctness, not quality (`QR-02`).
3. Measure quality on an admitted real dataset: register it in `evaluation/datasets.json` with licence, SHA-256, and role `held_out` ([`QR-01`](../QUALITY.md#qr-01-admissible-recognition-evidence)), then run `python evaluation/real_data.py`. Synthetic datasets are not admitted.
4. Compare with the previous `docs/quality/real-data.json`, update the [quality report](../quality/README.md), and record the change in [STATE](../STATE.md).

A change to decision behavior requires a new policy version ([`PR-10`](../policies.md#pr-10-policy-versions)).

## Tests

```powershell
python -m pytest -q -ra
```

| Variable | Enables |
| --- | --- |
| `PRIVACYGUARD_RUNTIME` | Tests with the real AppContainer worker (`tests/test_product.py`) |
| `PRIVACYGUARD_TEST_IMAGE` | Tests with the real Docker document worker |
| `PRIVACYGUARD_TEST_PROVIDER_IMAGE` | Tests with the real Docker mock provider (with `PRIVACYGUARD_TEST_IMAGE`) |

Without these variables the corresponding tests are skipped. A skip is not a pass ([`QUALITY.md §2`](../QUALITY.md#2-status-vocabulary)).

## Source backup

Each work cycle ends with a verified backup of the Git tree outside the working tree ([AGENTS.md §7](../../AGENTS.md#7-work-cycle-and-completion-criteria)). The backup contains tracked files only; it never contains Vault files, keys, environments, or dataset caches.

```powershell
$id = 'stage-NN-YYYYMMDD'
$dir = 'C:\path\outside\the\repository'
git archive --format=zip --output "$dir\$id.zip" HEAD
(Get-FileHash "$dir\$id.zip" -Algorithm SHA256).Hash.ToLower() + "  $id.zip" | Set-Content -Encoding ascii "$dir\$id.zip.sha256"
```

Verify restoration in a temporary folder: extract the archive, initialize a Git repository there, add all files, and compare `git write-tree` with `git rev-parse HEAD^{tree}` of the source repository. Record the identifier, commit, location, and the result of the check in [STATE §7](../STATE.md#7-backup).
