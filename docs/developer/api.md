# PrivacyGuard Developer Guide

[README](../../README.md) · [Architecture](../ARCHITECTURE.md) · [Security model](../security-model.md) · [Policy](../policies.md) · [Quality](../QUALITY.md)

The stable public Python interface is `privacyguard.protection.Workspace` (used by the desktop app). Lower-level `ingestion` and `vault` modules are also documented below for trusted local callers.

[Workspace](#2-workspace-api) · [HTTP](#4-window-http-api-internal) · [ML](#5-extending-detection-and-ml) · [Leakage](#leakage-audit-qr-04-qr-14) · [Tests](#6-tests-and-verification) · [Backup](#source-backup) · [MCP](#8-development-mcp-servers)

## 1. Setup

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes --only-binary=:all: --no-deps -r installer/requirements.lock -r tests/requirements.lock
.\.venv\Scripts\python.exe -m pip install --no-build-isolation --no-deps --no-index -e .
.\.venv\Scripts\python.exe -m pip check
```

Use a fresh Windows environment. Full PyMuPDF and `pymupdf-lite` install overlapping modules.
Keep research dependencies in a separate environment. The installed program uses only the runtime lock.

Document extraction and writing require an isolated worker ([`SR-02`](../security-model.md#sr-02-isolated-document-worker)):
- **Windows AppContainer:** install with `installer/install.ps1` and set `PRIVACYGUARD_RUNTIME=%LOCALAPPDATA%\Programs\PrivacyGuard\runtime` (or run with `runtime\python.exe -I`).
- **Linux Docker:** build `containers/parser.Dockerfile` and set `PRIVACYGUARD_PARSER_IMAGE` to its immutable `sha256:...` ID (or pass `ParserSandbox(image_id)`).

For Docker development on Windows, start Docker Desktop before processing. After Resource Saver suspends WSL, `docker system df --format '{{.Type}}'` wakes the daemon without running a container. Image inspection alone can return cached data. The Windows Docker test fixture checks readiness once per session (25 s, failure stops setup). Worker creation still has an 8 s control deadline. Installed Windows processing uses AppContainer.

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
| `analyze(name, blob)` / `analyze_text(text)` | Validates format/size (≤ 64 MiB backend, 16 MiB in the window; image files raise `IMAGE_UNSUPPORTED`), extracts in the worker, runs the configured detector, and returns `Session` (`items`, `complete`, `issues`, `notes`). |
| `preview(session_id, offset=0, limit=2000)` | One page of readable elements with highlighted ranges: `{"elements": [...], "next": offset or None}`. |
| `add_manual(session_id, text, category)` / `remove_manual(session_id, item_id)` | Marks every exact occurrence of typed text (≤ 500 chars, category in `categories.CATEGORIES`); an occurrence inside a finding is skipped, one overlapping findings grows over them. Removing an edit brings back what it replaced (undo). |
| `mark(session_id, category, [[index, start, end], …], everywhere=False)` | Marks exact ranges of preview elements (`index` from `preview`), replacing the findings they touch: corrected boundaries, splits, merges, another category. A locked or mandatory finding is replaced only by a range of its own category covering it whole; such an edit is itself locked. `effective_items(session)` lists items without replaced occurrences. |
| `protect(session_id, kept=..., reversible=..., text_only=...)` | Applies review, renders via Presidio `AnonymizerEngine`, writes and re-verifies in worker, returns `Output`; `summary["changes"]` holds before/after pairs with replaced ranges. Incomplete coverage forces TXT; PDF is always irreversible. |
| `restore(name, blob, record_id=None)` / `restore_text(text, record_id)` | Restores labels in one Vault transaction; verifies restored files (`SR-04`). |
| `history()`, `forget(record_id)`, `revoke(record_id)`, `find_record(blob)`, `session(id)`, `close(id)` | History with `state` (`active`, `revoked`, `expired`), permanent scope tombstoning (the record stays if the tombstone fails), revocation that keeps the record, SHA-256 lookup, session management (`session(id)` renews the 30-minute idle limit). |
| `policy`, `set_policy(active)`, `restore_allowed()`, `enforce_retention()`, `audit` | Active organization policy (`organization.ActivePolicy`), restoration rights, expiry of records past their term, operations log (`audit.AuditLog`). `analyze(..., profile=...)` chooses a profile; `protect(..., language=...)` names outputs in `ru`, `kk` or `en`. |

All failures raise `ProtectionError(code, details)` with no document content; `privacyguard.messages.explain(code, language)` returns plain-language text in Russian, Kazakh or English. Tests may pass custom `key_store=`, `sealer=`, `policy=` and `audit=` to `Workspace(...)`.

Organization policies: `organization.template_source()` gives an administrator source; `compile_source(source)` returns the deployable document (dictionary terms as digests); `parse_policy(raw, source)` validates and compiles it; `load_active_policy(home)` finds the policy in force (`SR-18`).

## 3. Lower-level `ingestion` and `vault`

- `ingestion.ingest_document(blob, format, *, sandbox, document_id=None, document_version=1, encoding=None, delimiter=None, first_row_header=False) -> DocumentIR`
- `ingestion.analyze_document(document, *, access_granted, profile, language="mixed", trusted_fields=None, ...) -> DocumentAnalysis`
- `ingestion.apply_review(analysis, *, keep, added, partial=False) -> DocumentAnalysis`
- `ingestion.write_document(blob, format, edits, *, sandbox, ...) -> bytes` (untrusted until re-extracted and verified per `SR-04`).
- `vault.VaultAuthority(authority_db, data_db, keys)`: `initialize()`, `enroll(scope, permissions, expires_at=...)`, `set_access(scope, epoch, permissions)`, `delete(scope, epoch)`, `purge_expired()`, `rotate_keys()`, `backup_data(dest)`, `restore_data_offline(snapshot)`, `verify_data()`.
- `vault.Vault(authority_db, data_db, keys)`: `tokenize(scope, context, analysis)`, `restore_document(scope, context, projection_id)`, `restore_fragments(scope, context, projection_id, fragments)`.
- Storage: two SQLite files on one volume (`authority.db`, `data.db`, `DELETE` journal, `synchronous=EXTRA`, `secure_delete=ON`), AES-256-GCM with per-record 256-bit salt, HMAC lookup index, `WindowsKeyStore` (user DPAPI). Rights: `Permission.TOKENIZE`, `Permission.RESTORE`.

## 4. Window HTTP API (internal)

`python -m privacyguard.app [--no-window] [--port N] [--home DIR] [--intake protect|inspect|restore PATH...]` binds `127.0.0.1` and requires `X-PrivacyGuard-Token` on all `/api/*` routes (`SR-06`). With `--intake` a running window of the same account receives the paths through `<home>/instance.json`:
- `GET /api/status`, `GET /api/categories` (localized names and tags), `POST /api/selfcheck`, `GET /api/organization`
- `GET /api/settings`, `POST /api/settings` (any of `{"theme": "system" | "light" | "dark", "language": "ru" | "kk" | "en", "profile": id | null}`, saved in `<home>/settings.json`; the served page carries the saved theme and language; a profile must be one the policy lets the person choose)
- `POST /api/ping` (optional body `{"session": id}`, sent only after keyboard or mouse activity in the review; answers `"session": "active"` or `"expired"` with a plain-language error)
- `POST /api/analyze` (`X-File-Name`), `POST /api/analyze-text`, `GET /api/jobs/<id>`, `POST /api/jobs/<id>/cancel` (analysis only; a result that still arrives closes its session)
- `GET /api/sessions/<id>/preview[?offset=N]` (elements carry `index`), `POST /api/sessions/<id>/{protect,manual,mark,unmark,close}`; `mark` takes `{"spans": [[index, start, end]], "category", "everywhere"}`, and `manual`, `mark` and `unmark` answer with the edit's own `spans` and `category` for undo and redo
- `POST /api/restore` (`X-File-Name`, optional `X-Record`), `POST /api/restore-text`
- `GET /api/history`, `DELETE /api/history/<id>`, `POST /api/history/<id>/revoke`, `GET /api/downloads/<id>` (downloads and unfetched job results expire after 15 minutes)
- Batch: `POST /api/batch` (`{"mode": "protect" | "inspect", "reversible": bool}`), `GET|DELETE /api/batch/<id>`, `POST /api/batch/<id>/{files,configure,start,retry,cancel,export}` (`files`: body bytes, `X-File-Name`, optional `X-Relative-Path`), `POST /api/batch/<id>/remove` (`{"items": [ids]}`; a running item stops, files on disk are untouched), `POST /api/batch/<id>/items/<item>/{review,download}`. A review opened through `review` is bound to that item on the server (`"batch": [batch, item]` in its view): its protection replaces the item's result, or returns `"batch": "gone"` when the list expired. Every other session stands alone. `reference` matches the local list to flat ZIP entries and CSV rows without exporting source names or paths. A file whose content is already listed is listed as `duplicate` with `BATCH_DUPLICATE` and `duplicate_of`
- Intake: `POST /api/intake` (`{"mode", "paths"}`), `GET /api/intake`, `POST /api/intake/<id>/open`; `POST /api/ping` answers `"intake": N`
- Audit: `GET /api/audit[?from&to&event&outcome&offset]`, `GET /api/audit/report[?from&to]`, `GET /api/audit/verify`, `POST /api/audit/export`
- Administration: `GET /api/admin`, `POST /api/admin/{draft,reset,terms,test,import,export,apply,remove-local,install,group}`

## 5. Extending detection and ML

Add a `detection_rules.Rule` (with validator) or a Presidio recognizer in `detection.PRESIDIO_RULES`:
1. Register the category in `categories.py` (`test_every_detected_category_has_a_plain_name` enforces this) and decide its `locked` flag (`PR-09`).
2. Add E2 tests for form and checksum (`QR-02`).
3. Measure on admitted datasets with `evaluation/real_data.py` locally or in an authorized SR-16 runtime (rules-only diagnostics on non-name categories: `evaluation/eval_deterministic.py`; commercial clauses: `evaluation/eval_commercial_cuad.py`). Update `docs/quality/README.md` and STATE. Increment `POLICY_VERSION` on decision changes (`PR-10`).

### ML jobs (Kaggle, `QR-13`)

`evaluation/kaggle_run.py JOB [--gpu] [--source JOB ...] [--baseline REF] [--pip name==version ...] [--replace] -- COMMAND` packs tracked product source, evaluation Python scripts and allowlisted configuration with `SOURCE.json`, publishes the archive as its own private dataset named by its SHA-256 (`pg-src-<20 hex>`, reused when it already exists, never versioned, so concurrent jobs cannot mount each other's source), runs COMMAND in a private kernel (`@OUT` = this job's output, `@IN/JOB` = output of an earlier job), waits, and downloads aggregate files (`--fetch`, default JSON, logs, charts) plus `kaggle-receipt.json` into `%LOCALAPPDATA%\PrivacyGuard\kaggle\JOB`. An existing job name is refused unless `--replace` is given, because a new push replaces the job's output (checkpoints, studies). `--collect` waits for and downloads the recorded kernel version. For earlier submissions whose metadata lacks a version, use `--collect --version N` after identifying the exact version. A successful receipt requires an environment record whose source SHA-256 matches the submission. Only a completed job can be a `--source`. The default `--fetch` skips `model-best`, `model-last` and `vocab` folders (a spaCy string store lists training tokens). Download a packaged model with an explicit `--fetch 'package/.*|.*\.(json|log|txt)$'`. `--baseline REF` also ships `src/` of a committed baseline (without packaged models) as `baseline/src` for `before_after.py`. The kernel installs the product's pinned detection and ONNX inference packages from `installer/requirements.lock`. Requires the Kaggle CLI with a configured account. If its OAuth session lapses, `$env:KAGGLE_API_TOKEN = kaggle auth print-access-token` renews it for the shell.

| Stage ([ARCHITECTURE §7.5](../ARCHITECTURE.md#75-model-lifecycle)) | Command after `kaggle_run.py JOB [options] --` |
| --- | --- |
| Audit and exploration (integrity of all parts, exploration of learning parts) | `python evaluation/data_audit.py --output @OUT/audit` |
| Preparation (grouped splits, deduplication and optional training limits) | `python evaluation/train_ner.py prepare --work @OUT/corpus --cache /kaggle/temp/cache [--training-budget kk=50000 ru=120000] [--purpose research] [--training-dataset ID] [--positive-auxiliary-only] [--jsonl-only]` (`--jsonl-only` writes the JSONL files a transformer reads and no spaCy DocBins, which fits a 13 GB runtime) |
| Post-preprocessing validation | `python evaluation/data_audit.py --output @OUT/corpus-audit --corpus @IN/<job>/corpus` |
| Baselines on development parts | `python evaluation/real_data.py --split development --language-mode mixed --ner none\|packaged --cache /kaggle/temp/cache --output @OUT/dev.json` |
| spaCy training (CPU), from scratch or continued | `python evaluation/train_ner.py train --work @OUT --data @IN/<job>/corpus [--init <spaCy pipeline dir>] [--include-partial]` (`--include-partial` adds `auxiliary.spacy`, whose unannotated tokens are missing values) |
| Transformer screen, Optuna, seeds, export (`--gpu`; export needs `--pip onnx==1.23.2 onnxruntime==1.32.0`) | `python evaluation/train_transformer.py screen\|tune\|train\|export --data @IN/<job>/corpus --out @OUT/...`; `--model` takes a hub ID or a checkpoint directory (continued fine-tuning, for example `@IN/train-2b-k2/train/checkpoint-seed0`); `ID@K` keeps the first K layers; `export --quantization fp32 int8 ...` measures each variant |
| Development error analysis (misses, boundaries, type confusion, seen versus unseen surfaces per language and category) | `python evaluation/error_analysis.py --corpus @IN/<job>/corpus --ner none\|packaged\|<spaCy dir> [--ner-scope kazakh\|all] [--ner-labels JSON] --output @OUT/errors.json` |
| Candidate on development parts | `python evaluation/real_data.py --split development --language-mode mixed --ner <model dir> [--ner-scope all\|cyrillic\|kazakh] [--ner-labels JSON] [--ner-threshold T]` |
| Transformer cycle (fixed `--params` or Optuna, one seed per runtime session, export and parity of `--export-seed`) | `python evaluation/train_cycle.py --data <corpus> --out @OUT/cycle --model ID@K --revision SHA [--init-checkpoint DIR] [--params JSON] [--seeds N ...]` |
| Pre-registered threshold grid on development, then the selection rule | `python evaluation/dev_sweep.py --candidate <onnx dir> --output @OUT --grid PERSON=0.8,0.9/ORGANIZATION=0.9,0.95 --pipeline document -- --cache <cache> --language-mode mixed`; locally `python evaluation/dev_sweep.py --select <folder> --parity <share>` writes `selection.json` |
| Inference-route parity of exported artifacts | `python evaluation/train_transformer.py parity --data @IN/<job>/corpus --out @OUT/parity --checkpoint-dirs <onnx dir> ... [--fuse]` |
| Detector before/after (same harness, register, parsers and leakage decisions; `--baseline <commit>` before `--`) | `python evaluation/before_after.py --baseline-src baseline/src --baseline-label <name> --output @OUT/ba --pipelines detector document --splits test development -- --cache /kaggle/temp/cache --language-mode mixed --ner packaged` |
| Marginal value of distant labels (share already hidden by rules and the shipped detector) | `python evaluation/distant_label_audit.py --cache /kaggle/temp/cache --output @OUT/distant-label-audit.json` |
| Test parts (once, frozen candidate) | `python evaluation/real_data.py --language-mode mixed --ner <model dir> ... --per-sample --exclude-seen-by <shipped digest> --output @OUT/test.json` per system (freeze any optional `--sample-limit` for every paired system), then `python evaluation/paired_bootstrap.py <base>.json <candidate>.json --output @OUT/bootstrap.json`; commit reports without `per_sample` |

For paired comparisons use the same harness on both sides. Part keys, categories, source hashes, scored positions, language, pipeline and bootstrap units must match. Linked documents are drawn together by source group. Each document still contributes separately to the zero-leakage rate. The NumPy PCG64 seed and linear percentile method are recorded. Earlier group-indicator receipts require the original harness for replay. A corrupt or outdated contamination cache triggers a new scan. Reserve shard reads require temporary disk space for one verified shard per active reader.

To replace the shipped non-Kazakh ORGANIZATION model, use `--ner-labels '{"ORGANIZATION":"ORGANIZATION"}'`
with `--ner-replace-organization` in `real_data.py` (`--replace-organization` in `dev_sweep.py` and `load_app.py`). To score
the shipped system or rules only on the candidate's cohort for a paired test, add `--paired-with <candidate>`. The
Kazakh organization and PERSON models stay shipped, and the replaced model's exposure and contamination
apply so that both systems are scored on the same samples. For an ORGANIZATION-only candidate added to
the shipped models instead, use `--ner-beside-packaged` in `real_data.py` and `error_analysis.py`. This preserves the shipped
multilingual PERSON route and the Kazakh models. Sweeps whose candidates predict PERSON retain
their existing non-Kazakh PERSON replacement behavior. Exposure checks for both configurations
include the three shipped models so the comparison can use the same evaluation samples.

`train_transformer.py` supports a development objective restricted by `--objective-category`
and averaged over the languages named by `--objective-languages`. The objective can penalize
precision below `--precision-floor` and give weight to full same-category span coverage with
`--privacy-weight`. Optuna binds these options to its journal fingerprint. Run the selected
candidate through the full detector and apply the established QR-07 gates before qualification.

For data audit and preparation, pass `--data-only` before `--`; the source archive then omits packaged model files.

Test and reference scoring (`real_data.py --split test|reference`) checks every evaluated sample against every training, development and model-contaminated text with one streamed `ContaminationScan`: the evaluated cohorts are indexed and the learning parts are read once, so memory follows the evaluated samples, not the learning corpus. `--contamination DIR` keeps the scan receipt; a complete receipt with the same fingerprint (evaluated texts, learning parts and SHA-256, parser and scan code, thresholds) is reused and an interrupted scan leaves none. `--pipeline document` scores the application path (production text extractor, `analyze_document` with the Workspace profile and D-25 repeat propagation); `--pipeline detector` scores `Detector.detect` per sample. To prepare a T1 corpus for the existing spaCy and transformer NER objectives, use `prepare --positive-auxiliary-only`. It drops auxiliary rows without a known PERSON or ORGANIZATION span before deduplication. These objectives use only positive spans and leave all other tokens unknown. LOCATION spans remain available alongside the target labels. Omit this option for auxiliary objectives that use unlabeled or LOCATION-only rows. The preparation receipt counts the excluded rows. The post-preparation audit reports dataset, language and domain groups, including remaining span integrity issues.

A registered checkpoint ([models.json](../../evaluation/models.json)) is mounted on Kaggle through the job output that produced it (`--source JOB`). If that output is gone, upload the copy from persistent storage as a private Kaggle dataset and mount it the same way.

### ML jobs (Google Colab, `QR-13`)

Use Colab when Kaggle's weekly GPU quota is spent. Single jobs use the [Google Colab CLI](https://github.com/googlecolab/google-colab-cli) (Linux or macOS; on Windows run it in WSL). Build the source bundle from a clean checkout on the workstation:

```powershell
.\.venv\Scripts\python.exe evaluation/colab_run.py bundle .tmp-colab/bundle
Get-FileHash .tmp-colab/bundle/privacyguard-code.bin, .tmp-colab/bundle/bundle.json
```

```bash
colab new -s JOB [--gpu T4]
colab upload -s JOB .tmp-colab/bundle/privacyguard-code.bin /content/privacyguard-code.bin
```

In the runtime verify the archive SHA-256, extract it to `/content/privacyguard`, install the pinned packages of [colab-requirements.txt](../../evaluation/colab-requirements.txt) with `--no-deps` (Colab's CUDA PyTorch stays), and run `python evaluation/colab_run.py job NAME -- COMMAND` (`@OUT`, `@ROOT`, `@CACHE`; see the module docstring). Free runtimes have 2 CPUs and 13 GB RAM and lose their state when they stop: prepare the corpus in the session with `train_ner.py prepare --jsonl-only` and train one or two seeds per session (`train_cycle.py --params JSON --seeds N`). Download `environment.json`, `run.log` and the stage receipts with `colab download`, then `colab stop`. Never mount Google Drive in the runtime (`SR-16`); upload a parent checkpoint from persistent storage with `colab upload` after checking its directory digest. Archive kept checkpoints with `python -m privacyguard.storage migrate` ([§7](#7-persistent-storage-and-source-backup)).

Packaging and load:
- Provenance (D-19): every prepared corpus and every trained, exported, quantized, fused or packaged artifact holds `provenance.json`, bound to its files. `python evaluation/provenance.py show <dir>` prints the verified lineage and recomputed eligibility (exit 1 when not deployable); `python evaluation/provenance.py check` verifies every production entry of `models.json` (also run by `tests/test_provenance.py`). Register a promoted model with the record of its package, `artifact_licence` and `notices` its obligations require. Moving or renaming an artifact keeps its record; changing any file invalidates it; a missing record means not deployable.
- `train_ner.py package --work <corpus> --source <model-best> --target src/privacyguard/models/ner` packages a qualified spaCy model; into `src/privacyguard/models/` it requires a deployable source lineage (machine paths removed, string store reduced after proving identical entities) and prints the digest for `detection_ner.MODEL_SHA256`; prove unchanged rules with `evaluation/detection_snapshot.py --rules-only`. Replacement and rollback: [`QR-14`](../QUALITY.md#qr-14-model-lifecycle).
- `evaluation/load_app.py [--rows N] [--kazakh | --prose] [--jobs N]` — synthetic CSV or multilingual TXT. Use the same script for both source trees with their respective `PYTHONPATH` and `PRIVACYGUARD_RUNTIME`. Interleave at least three runs per tree. Compare fixture and decision hashes, restoration, model load, import-to-model startup, wall times, process CPU and Windows peak working set (`psutil` in the measurement environment). Worker CPU and memory are separate. The research-only `--candidate DIR` mode accepts an ONNX or spaCy directory. For Kazakh organization research, use `--replace-kazakh-organization --labels '{"ORGANIZATION":"ORGANIZATION"}' --threshold 0.70` with an ONNX candidate. For a qualification comparison, alternate with the packaged configuration on the same host and use identical inputs.
- `python evaluation/load_metrics.py <tree-root>` measures interval queries, annotation scoring, paired bootstrap and a synthetic Parquet workload in a fresh research process with NumPy, PyArrow and psutil. Use the same script and environment for both trees. Check input and output hashes before comparing medians.
- `Detector(ner_model=None)` builds the rules-only detector for measurements and rule tests. Model files are byte-hashed, so `.gitattributes` marks `src/privacyguard/models/**` binary.

### Human annotation and admission

1. **Admit the source for its intended use.** Review the original text and annotation terms, privacy, coverage and quality under [QR-01–QR-04](../QUALITY.md#qr-01-admissible-recognition-data). Pin the public bytes by HTTPS URL and SHA-256, record roles and exposure, and retain official splits. Leave unresolved rights in the candidate register. For new documents, keep a local provenance inventory and group revisions and related originals under the same source group. Extract files with the isolated worker.
2. **Freeze original text and labels.** An inventory has `format: "human_documents_v1"`, `categories` (IDs in [categories.py](../../src/privacyguard/categories.py)) and `documents`. Each document has `document_id`, `source_group`, `source_record`, `source_sha256`, `domain`, `language` and ordered original `segments`. IDs and domains are lowercase ASCII slugs. Use a language tag or `mixed`. Store the original bytes at `raw/<source_record>`. Mention records are `[segment_index, start, end, category, entity_id_or_null, exact_surface]` with zero-based Unicode code-point offsets and exclusive end. `locate` prints offsets for one exact surface. Link known PERSON aliases with a document-local positive number for document scoring.
3. **Choose the annotation method for the role.** The human workflow below validates two complete reviews and any adjudication. Other reliable human-verified releases can enter development or test through a supported parser. For training-only documents, `assemble-learning` accepts an object with `inventory_sha256` and `documents`, mapping every document ID to a mention array. Entity links are optional in this route. An unlabeled document has an empty array. Record the actual method and coverage for the release.
4. **Pin the release.** Both assembly commands validate offsets, exact surfaces and raw-source SHA-256. The rights record binds `inventory_sha256` to `status: "approved_public_redistribution"` plus HTTPS `content_terms`, `annotation_terms` and `review_record`. Authorized publication is separate. Register the immutable digest and URL, format (`human_documents_v1` or training-only `research_documents_v1`), identity `labels`, language, domain, terms URLs and `public_redistribution: true`. The register requires `annotation.method`, `coverage` (`complete`, `partial` or `unlabeled`) and `human_verified`. Set `deployable_training` from the intended use and record applicable obligations before any promotion. Keep raw, review and release text outside Git and MCP. Kaggle fetches the approved public release by digest.
5. **Audit and prepare locally or in an authorized SR-16 runtime.** The default uses all eligible rows after cleaning. `--training-dataset` selects training sources while the leakage checks retain access to all reserves. `--training-budget` limits supervised rows in the named languages only. `--purpose research` permits research-only weights. Complete annotations feed both trainers. Partial and unlabeled rows enter `auxiliary.jsonl` in the runtime. Transformer `screen`, `tune` and `train` accept `--include-partial` for positive spans with unannotated tokens masked. Use unlabeled rows with a suitable auxiliary objective. Review the preparation receipt and post-preprocessing audit before experiments. For authoritative evaluation keep an untouched, representative human-verified cohort.

```powershell
python evaluation/annotation.py <inventory> review-template reviewer-a <review-a>
python evaluation/annotation.py <inventory> review-template reviewer-b <review-b>
python evaluation/annotation.py <inventory> locate <document-id> <segment-index>
python evaluation/annotation.py <inventory> compare <review-a> <review-b> <adjudication>
python evaluation/annotation.py <inventory> assemble <review-a> <review-b> <public-release.jsonl> --adjudication <adjudication> --rights <rights> --raw <raw-folder>
python evaluation/annotation.py <inventory> assemble-learning <annotations.json> <training-release.jsonl> --rights <rights> --raw <raw-folder>
```

For the held-out Russian administrative and legal reserve, `evaluation/heldout_cohort.py select --shards @DATA --out @OUT` runs in a research runtime with the datasets `ruslawod-official-acts,ruslawod-09-business,ruslawod-10,ruslawod-11`. It selects documents by publisher metadata, headings and the corporate legal-form pattern, never by a detector. It returns `selection.json` with counts and public act identifiers. On the workstation, `python evaluation/heldout_cohort.py inventory --shards <verified shard folder> --selection selection.json --out <empty folder>` writes `inventory.json` and `raw/` for the two reviews above. Keep the reviewers' files, the adjudication and the inventory outside Git. Neither the detector nor its output may be shown to reviewers.

Reviewers without JSON skills work on plain-text sheets ([reviewer guide, RU](annotation-guide.ru.md)): one file per document, one numbered line per segment, marks `[[ИМЯ-n:…]]` (PERSON with its document-local person number) and `[[ОРГ:…]]`, and a status line. `import-sheets` refuses any change to the text or line structure (it names the document and line, never the text) and, with `--output`, writes the review JSON; without it, it reports progress. `compare` also prints exact-span agreement counts per family and category. `adjudication-sheets` gives the adjudicator each disputed document with agreed marks applied and both versions of every disputed line as `# A:` / `# Б:` comments.

```powershell
python evaluation/annotation.py <inventory> sheets <sheets-a>
python evaluation/annotation.py <inventory> import-sheets <sheets-a> --reviewer reviewer-a --output <review-a>
python evaluation/annotation.py <inventory> compare <review-a> <review-b> <disputed>
python evaluation/annotation.py <inventory> adjudication-sheets <review-a> <review-b> <disputed> <sheets-c>
python evaluation/annotation.py <inventory> import-sheets <sheets-c> --reviewer reviewer-c --only <disputed> --output <adjudication>
```

A document release may span several document families: the register entry then lists them in `domains` beside its `domain`, and `real_data.py` reports `document_privacy.by_family` and `detection_and_protection` (detection misses, mentions the application path leaves open, blocked documents) for it. The prepared Russian administrative package and its frozen measurement are described in [the evaluation plan](../quality/ml/ru-admin-reselect-20261202/evaluation-plan.json).

Omit `--adjudication` if the two complete reviews agree. Use an existing local directory on a hard-link-capable filesystem (NTFS on Windows). The tool refuses to overwrite output. These commands assemble and validate annotation releases. Split exceptionally large document releases into independently pinned artifacts. Contractual data remains outside the register, persistent storage and cloud research pending [ROADMAP item 3](../ROADMAP.md).

### AI-assisted annotation (`QR-15`)

When human annotators are unavailable, `evaluation/annotate_run.py` labels PERSON and ORGANIZATION in approved public research documents with the registered annotation models (`evaluation/models.json` `annotation_models`). Each model lists the runtime profiles it runs in; the `kaggle` profile runs one local vLLM server at a time on the kernel's two T4 GPUs. Roles are frozen per profile in `annotate_run.ROLES`. Stage new scripts with `git add` first: the runner bundles tracked files only.

```powershell
.\.venv\Scripts\python.exe evaluation/kaggle_run.py <job> --gpu --data-only --pip vllm==0.11.0 transformers==4.57.1 -- python evaluation/annotate_run.py pilot --out /kaggle/working
```

1. **Smoke and pilot:** `smoke` loads every model of the profile on one synthetic line. `pilot` runs every model alone and the whole workflow on the FactRuEval training and development parts against their human labels. Choose the extractors, adjudicator and verifier from this result and freeze them with the guidelines before any target corpus is labelled.
2. **Annotate:** rebuild the cohort and extension inventories from the pinned shards (`heldout_cohort.py download` on Kaggle) and the registered selection. The selection content and the cohort inventory must match their registered SHA-256 commitments. On Kaggle, `heldout_cohort.py select` reproduces the selection; mount that job with `--source`. One run labels both corpora and the independent human parts (FactRuEval `reported_before`, Universal NER Russian PUD) with the same roles. It performs three independent extraction passes, majority agreement, adjudication of non-majority clusters and of unlabeled repetitions, an omission review confirmed by the verifier, boundary trimming, flat spans and PERSON linking. Releases (`ai_documents_v1`) are validated by `annotation.release_rows`. They stay in the private job output (`private/*.jsonl`) with the response cache (`*.resp`). Only `report.json`, `run.log` and receipts return. Rerun with the previous job as `--source` and `--resume <cache>` to reuse completed responses.
3. **Admit:** download the release from the private runtime, place it under persistent storage `datasets/processed/<cohort>/` with `python -m privacyguard.storage migrate`, and verify its SHA-256. Register it with `private_release` (`storage` path), `format: "ai_documents_v1"`, `annotation.ai_verified: true`, `human_verified: false`, `teacher_models` and `annotation.quality_report`. Calibrated `ai_documents_v1` releases may serve `training`, `development`, `held_out`, `reported_before`, or `reference` (`QR-03`, `QR-15`).
4. **Use:** `real_data.py --split test|development|reference` scores registered parts with their evidence class (`E1`, `E1-AI`, or `R2`). `train_ner.py prepare` treats evaluation/reference parts as protected text and AI-verified `training` parts as complete annotations. The workstation reads private releases from persistent storage; a research runtime reads them from the folder named by `PRIVACYGUARD_PRIVATE_RELEASES`, which mirrors the storage layout.

The Kazakh research profile uses batch inference in a separate GPU process for each annotator. Install
`vllm==0.11.0`, `transformers==4.57.1` and `bitsandbytes==0.48.2` into an isolated Python environment
with access to the research image's dependencies. Its Transformers tokenizer requirements conflict with
the product lock. Run `annotate_run.py smoke --profile kazakh` for transport, or
`annotate_run.py full --profile kazakh --legal-acts 48` for the benchmark and a gated small legal release.
`screen --profile kazakh --model <id>` measures an individual annotator on the fixed learning-side sample.
Supply separate `--out`, `--cache` and `--data-cache` paths when using `colab_run.py job`.
The benchmark and release are described in [quality §31](../quality/README.md#31-kazakh-legal-annotation-research).

#### Schema-aligned Russian teachers (`russian-ft`, protocol `ai-annotation-v3`)

`evaluation/teacher_ft.py` replaces generative adjudication for Russian with fine-tuned encoder teachers ([quality §38](../quality/README.md#38-schema-aligned-russian-annotation-teachers-and-the-v3-corpus-2026-12-09)):

```powershell
# 1. Fit: 5-fold document-grouped cross-fitting on FactRuEval training, every ensemble rule and teacher subset scored out of fold; final teachers saved privately
.\.venv\Scripts\python.exe evaluation/kaggle_run.py <fit-job> --gpu --data-only -- python evaluation/teacher_ft.py fit --teachers <id> ... --out @OUT/fit --cache /kaggle/temp/cache
# 2. Register each saved teacher in models.json annotation_models (backend local_teacher, revision = directory digest), then calibrate on FactRuEval development (frozen gate RU_GATE) and annotate
.\.venv\Scripts\python.exe evaluation/kaggle_run.py <job> --gpu --data-only --source <fit-job> -- bash -c 'python evaluation/teacher_ft.py calibrate --teacher-root @IN/<fit-job>/fit/teachers --teachers <ids> --need 2 --out @OUT/cal --cache /kaggle/temp/cache && python evaluation/teacher_ft.py annotate --calibration @OUT/cal/report.json --teacher-root @IN/<fit-job>/fit/teachers --teachers <ids> --need 2 --sources <ru ids> --limit <n> --out @OUT/ann --cache /kaggle/temp/cache'
```

`annotate` accepts only a passing calibration with the same teachers, digests and rule. Releases carry `uncertain` regions (`[segment, start, end]`): candidates proposed by a minority of teachers and contradicted by no majority. `train_ner.py prepare` keeps them as `unknown` character ranges of `training` rows and `train_transformer.py` masks their tokens (`-100`). Cross-line fragments and discarded overlap tails are also masked in new corpora. The former negative-label ablation has been removed (QR-02). Uncertain regions are never evaluation gold. `--match-release` and `--subset-sentences` write controlled same-text and equal-budget domain subsets.

Kazakh organizations use the calibrated consensus teacher `evaluation/kk_org_teacher.py` (protocol `kk-org-consensus-v1`): the KazNERD encoder ensemble and the shipped application path annotate the same documents, a rule fixed before annotation keeps spans, and spans one annotator proposes alone become uncertain regions. The rule is chosen on a development R2 reference by a pre-declared gate; `annotate` refuses a failed calibration or a changed `POLICY_VERSION`. Passes and releases stay in private storage:

```powershell
# ensemble passes need torch (research environment); the pipeline pass runs in .venv
.\.venv\Scripts\python.exe evaluation/kk_org_teacher.py passes --documents kk-fresh-dev-r2-20261217 --out <private>\dev.passes.jsonl
.\.venv\Scripts\python.exe evaluation/kk_org_teacher.py calibrate --passes <private>\dev.passes.jsonl --reference kk-fresh-dev-r2-20261217 --receipt docs/quality/ml/<study>/teacher-calibration.json
.\.venv\Scripts\python.exe evaluation/kk_org_teacher.py passes --documents <raw ensemble release> --expect-sha256 <digest> --out <private>\train.passes.jsonl
.\.venv\Scripts\python.exe evaluation/kk_org_teacher.py annotate --passes <private>\train.passes.jsonl --calibration docs/quality/ml/<study>/teacher-calibration.json --out <private>\release.jsonl --receipt docs/quality/ml/<study>/teacher-annotation.json
```

Fresh Kazakh intake (`evaluation/kk_fresh_intake.py`, `kk-fresh-intake.v2`) keeps documents independent before any annotation: a rare line or shingle shared with a registered Kazakh document release excludes a document, publishers, near duplicates and rare shared context join documents into one group, learned publishers stay in training and evaluated ones out of it. After annotation, `kk_fresh_intake.py verify-releases --candidate <release> <format> <role> ...` runs the register's own `real_data.document_leakage` over every registered entry plus the candidates; register a release only when its receipt says `admissible`.

#### Direct single-agent self-verified annotation (R2, `QR-15`)

When producing an R2 diagnostic reference directly on approved public research documents without external annotation models or human reviewers:

```powershell
# Round-trip verify Pass 2 plain-text sheets and assemble a raw-hash-verified R2 release
.\.venv\Scripts\python.exe evaluation/annotation.py <inventory> import-sheets <sheets-pass2> --reviewer <slug> --output <review-pass2.json>
.\.venv\Scripts\python.exe evaluation/annotation.py <inventory> assemble-agent <review-pass2.json> <cohort.agent.jsonl> --raw <raw-folder>

# Score the registered R2 reference (diagnostic evidence R2 only) and run content-free error analysis
.\.venv\Scripts\python.exe evaluation/real_data.py --split reference --only <cohort-id> --language-mode mixed --ner packaged --pipeline document --output <out.json>
.\.venv\Scripts\python.exe evaluation/error_analysis.py --release <cohort.agent.jsonl> --release-format agent_documents_v1 --ner packaged --output <errors.json>
```

Before annotating a new language, check the annotator blindly on an admitted human-labelled part of that language (the sheet is ranked by text hash, gold labels stay unread; the receipt is aggregate-only):

```powershell
.\.venv\Scripts\python.exe evaluation/agent_validation.py sheet --dataset kaznerd-valid --sample 700 --seed <seed> --out <private folder>
.\.venv\Scripts\python.exe evaluation/agent_validation.py score --dataset kaznerd-valid --sample 700 --seed <seed> --annotations <rows.tsv> --labels '{"PERSON":"PERSON","ORGANISATION":"ORGANIZATION"}' --annotator <slug> --output <receipt.json>
```

Kazakh local normative acts come from the pinned Kazakh Legal Text Chunks release: `heldout_cohort.py kk-select --cache /kaggle/temp/cache --out @OUT/kk-select` on Kaggle (two tiers against every Kazakh learning source), then `heldout_cohort.py kk-inventory --data <pinned release> --selection selection.json --out <empty folder>` on the workstation; the inventory's domains carry family and tier.

Register the pinned release in `evaluation/datasets.json` with `format: "agent_documents_v1"`, `role: "reference"`, `private_release.storage`, `annotation.self_verified: true`, `human_verified: false`, `ai_verified: false`, `annotator`, and `quality_report` linking the blind human-benchmark validation and self-verification receipt. R2 releases serve as protected `reference` cohorts (never used for training or misrepresented as human E1).

### Leakage audit (`QR-04`, `QR-14`)

```powershell
# Model-independent scan of every protected part (inventory with parsed counts, exclusions by kind,
# eligible counts); private releases are mounted SHA-256-checked
.\.venv\Scripts\python.exe evaluation/kaggle_run.py <job> --data-only --private-release ru-admin-reselect-20261202 -- python evaluation/real_data.py --scan-only --cache /kaggle/temp/cache --output @OUT/scan-audit.json

# Lineage of every registered model and storage checkpoint (reads records and hashes on the workstation)
.\.venv\Scripts\python.exe evaluation/provenance.py inventory --output <lineage-inventory.json>

# Mention-level scoring of long documents (D-31): also scores documents excluded only for shared entity
# context or document leakage; only mention_exposure.unseen is independent evidence
.\.venv\Scripts\python.exe evaluation/kaggle_run.py <job> --private-release ru-admin-reselect-20261202 -- python evaluation/real_data.py --split test --only tab-echr-test --mention-level --pipeline document --ner packaged --language-mode mixed --cache /kaggle/temp/cache --output @OUT/mention.json
```

### Evaluation safeguards and training weights

The frozen allocation of a consumed test release can remain `held_out` for hash stability. Set `reported_in` to the published aggregate receipt in the dataset entry. The scorer discloses both allocation and prior use. Only `lineage.independent_datasets` can support an independent result. A previously measured part, known shared teacher, shared source family, absent gold or stale verification disqualifies it. Correlated measurements still support diagnostics. Include the source family and teacher revisions in any interpretation.

Use `train_transformer.py train --params FILE` with `hard_negative_weight` above 1 to increase the loss only for complete human-labeled outside tokens currently predicted as PERSON or ORGANIZATION. The default is 1. Masked tokens, partial rows and machine-labeled negatives never receive this multiplier. Counts are training token events across overlapping windows. All multilingual legal release stages require matching roles, model revisions, input view, retries, majority fallback, protocol and annotation guidelines from calibration.

## 6. Tests and verification

Choose the required levels by [change risk](../../AGENTS.md#4-engineering-autonomy-and-workflow).

Use the project interpreter `.\.venv\Scripts\python.exe`. Skipped tests are not passed tests.

Optional for a checkout with unused default Git hooks, copy [pre-commit](../../tools/pre-commit) to `.git/hooks/pre-commit` without overwriting an existing hook. It checks staged whitespace and conflict markers once across clients, without loading Python.

| Level | Command | Covers |
| --- | --- | --- |
| Agent tooling only | `.\.venv\Scripts\python.exe -m pytest -q -ra --noconftest tests/test_agent_skills.py tests/test_sync_mcp.py` | Standalone checks without product imports. Never use this flag for product or release tests. |
| Source tree | `.\.venv\Scripts\python.exe -m pytest -q -ra` | Everything except real workers (those tests skip) |
| Linux worker | `docker build -f containers/parser.Dockerfile -t privacyguard-parser:test .`, then `$env:PRIVACYGUARD_TEST_IMAGE = docker image inspect privacyguard-parser:test --format '{{.Id}}'` | `tests/test_documents.py`, `tests/test_vault.py` |
| Windows worker | `powershell -ExecutionPolicy Bypass -File installer\install.ps1 -InstallDir <test>\PrivacyGuard -NoShortcuts -NoLaunch`, then `$env:PRIVACYGUARD_RUNTIME = "<test>\PrivacyGuard\runtime"` | `tests/test_product.py` AppContainer tests |
| Release gate | Both variables set, full suite with `--require-no-skips` | 0 failures, 0 skips |

[GitHub Actions](../../.github/workflows/verify.yml) runs on pull requests, pushes to `main`, and manual dispatch. Windows checks provenance, the independently rebuilt unsigned ZIP and Setup, development-signature verification, and unsigned Setup refusal. It installs from the verified development payload, runs `-m 'not docker_worker'` with AppContainer, and tests uninstall and data retention. Ubuntu builds the worker and runs `-m docker_worker`. Each job fails on any skip among its selected tests. The workflow publishes no packages and uses no production credentials. Installed window, production signing and backup checks remain in the release procedure.

The Windows job installs [runtime](../../installer/requirements.lock) and [test](../../tests/requirements.lock) locks in its test interpreter and runs `pip check`. Linux uses its own [wheel hashes](../../tests/requirements-linux.lock). To update the Linux lock, download x64 wheels with Python 3.12 for `installer/runtime-requirements.in` and the pinned pytest version, using the Windows lock's versions as constraints with the hash arguments removed. Run `python installer/lock.py <wheel-dir> --linux-tests`. Keep the [parser lock](../../containers/parser-requirements.lock) on the runtime versions and include its Linux platform wheels.

[Qualify lifecycle](../../.github/workflows/qualify.yml) runs on pushes to `main` and manual dispatch on a disposable, elevated Windows runner. It builds and development-signs the candidate and the 1.19.0 release, prepares an offline wheel folder and runs [`tests/lifecycle/qualify.ps1`](../../tests/lifecycle/qualify.ps1): per-user upgrade with fictional data ([`scenario.py`](../../tests/lifecycle/scenario.py)), interruption, concurrent setup, failed update, repair, verified archive updates and refusals, rollback, shortcuts, Explorer verbs, Send To, hand-over, offline use, the folder command on a volume that fills up, and both removal choices; then machine scope with a managed policy, `detect.ps1`, ACLs, a standard employee account, policy replacement and untrusted locations, diagnostics, Setup refusals, rollback and `QuietUninstallString`. The receipt (step names, exit codes, durations) is printed at the end of the job. Never run `qualify.ps1` on a workstation: it installs and removes PrivacyGuard for the account and the machine and creates a local account.

With `PRIVACYGUARD_RUNTIME` pointing to the scratch runtime, run [node tools/check_window.cjs](../../tools/check_window.cjs) with locally installed Playwright and axe-core available to Node. This development check uses Edge and a temporary home per language. It includes a simulated refusal of batch deletion after the normal console checks. See [1.40 checks](../quality/window-1.40.md) for coverage and limitations.

Installed window check (`QR-09`): start `<test>\PrivacyGuard\runtime\python.exe -I -m privacyguard.app --no-window --port 8766 --home <test>\home`, open the printed URL (the token is in the `#` fragment), exercise each affected flow, and read the console for errors. Shortcuts and the «Apps & features» entry are verified only by an install without `-NoShortcuts`.

Regression and load tools (synthetic inputs, never quality evidence):
- `evaluation/detection_snapshot.py [--rules-only] <out.json>` — detector output snapshot; a refactor must give a byte-identical file against the previous commit (instructions in the script). `--rules-only` proves unchanged rules when the model changes.
- `evaluation/load_app.py [--rows N] [--kazakh | --prose] [--jobs N]` — analyze, preview, protect, restore timings and RSS on a generated CSV (or mixed-length multilingual TXT; N documents at once) in the configured worker; compare with the previous commit on the same host and store the receipt in `docs/quality/`.
- `evaluation/load_enterprise.py --out <json> [--runtime <runtime>]` — dictionary compilation, policy load, detector time with and without 1,000–50,000 terms, and batch throughput in the AppContainer worker.
- `evaluation/load_bulk.py <new private lab> [--count N] [--stops 8,30000] [--note TEXT] [--receipt <json>] [--resume]` — the installed folder command (`PRIVACYGUARD_RUNTIME`) on N distinct TXT and CSV files: kills the process after each stop, resumes, rechecks, compares every copy with its source, and records throughput, memory and workers. The lab must be on a private local NTFS folder. `--resume` continues a lab whose harness was itself ended, from its receipt.

Administrator command line: `python -m privacyguard.admin {install-policy --file F [--sha256 H] | remove-policy | validate --file F | show-policy | diagnostics [--output F]}` (exit codes 0, 1, 2 invalid policy, 5 not elevated). `tests/test_enterprise.py` covers policies, dictionaries, restoration rights, retention, audit, batch, intake and administration.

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
- **Bounded local cache:** `python -m privacyguard.storage prune-cache --dry-run` reports count and bytes before applying. Omit `--dry-run` to prune. Use `--cache-dir` for a custom local cache. Only managed `entries-v1/` files are candidates. Old-format downloads can be read by verified digest, and files beside the managed directory are preserved. Inspect storage with `status` before cleanup. Remove registered artifacts only after confirming the recorded backup and recovery path.

### Source backup

For release qualification ([QR-12](../QUALITY.md#qr-12-release-criteria)), create and verify a Git archive of `HEAD` in persistent storage (tree-hash check against `HEAD^{tree}` runs automatically):

```powershell
python -m privacyguard.storage backup-source cycle-YYYYMMDD
```

To restore and verify a source archive:

```powershell
python -m privacyguard.storage restore-source cycle-YYYYMMDD C:\path\to\restore
```

Record the identifier, commit, location, and tree-hash verification in [STATE.md](../STATE.md).

## 8. Development MCP servers

Usage policy: [AGENTS.md §6](../../AGENTS.md#6-mcp-policy). [.mcp.json](../../.mcp.json) defines commands, endpoints and pinned package versions for all three clients. Requirements: Node.js ≥ 20 (`npx`), `uv`, Microsoft Edge, and Docker Desktop for Structurizr. Nothing here is installed with the product.

- **Claude Code** imports [AGENTS.md](../../AGENTS.md) through [CLAUDE.md](../../CLAUDE.md). Preserve [shared approvals](../../.claude/settings.json). Claude discovers the manifest automatically and requires persistent local approval for context-mode in a trusted workspace. Use `claude --strict-mcp-config` without MCP. Check `claude mcp list` for persistent local approvals. For a single invocation in PowerShell 7.3+, use `claude --settings '{"enabledMcpjsonServers":["serena"]}' mcp list` and omit `mcp list` to start the session.
- **Antigravity** uses [workspace rules](https://antigravity.google/docs/rules/) from `AGENTS.md` and the same skills. Run `.\.venv\Scripts\python.exe tools\sync_mcp.py --client antigravity` for the ignored [workspace configuration](https://antigravity.google/docs/mcp/) in `.agents/mcp_config.json`. Add `--enable serena` only when needed and repeat without it afterwards. Use `--check` with the same flags. Inspect effective servers in Customizations in a trusted workspace. Global and plugin servers are separate and must follow the same project policy.
  - The generated file contains Context Mode and any explicitly requested servers. ACP 1.6.0 started disabled processes during discovery; Antigravity App `44.9.1` (`hub-2.43.1`) loads workspace `.agents/mcp_config.json` directly on new sessions without modifying global `~/.gemini/config/mcp_config.json`. In local checks `agy mcp list` showed the profile file alone. Verify the active workspace separately and keep unrelated entries out of the active profile.
- **Codex** uses ignored `.codex/config.toml`. Run `.\.venv\Scripts\python.exe tools\sync_mcp.py` once in a trusted checkout and after manifest changes. It owns project MCP tables and enables only Context Mode by default. Check drift with `--check`. Claude approvals never enable Codex tools.
- Prefer `codex -c mcp_servers.serena.enabled=true` for one session (repeat `-c` per server). Inspect with the same options and `mcp list`. For Desktop coordinate shared checkout changes, sync with `--enable serena`, reopen, then sync without flags to restore defaults. Running sessions retain their tools.
- If sync refuses a file, keep a private copy outside Git, resolve invalid or unmanaged entries and retry with the same flags. Preserve unrelated Codex settings. Run without `--enable` and then with `--check` to verify the default state.
- Use available models with Codex `-m` or Claude `--model` and supported effort levels (Codex `-c model_reasoning_effort=...`, Claude `--effort`). Keep automatic compaction enabled. Use `/compact` at phase boundaries if needed.
- Benchmark the standalone checks with and without `--noconftest` in at least three alternating pairs on one checkout. Compare median wall time including startup, peak process memory, exit codes and counts. Match model, effort and cache state for agent comparisons. Include retries and calls. Use only aggregate token counters. Never export transcripts.

### Context Mode

The [Context Mode skill](../../.agents/skills/context-mode/SKILL.md) covers automatic retrieval. For a persistent Codex profile, mirror only the generated `context-mode` Docker table in `~/.codex/config.toml` without the checkout-specific `cwd`, and copy the skill to `~/.codex/skills/context-mode/SKILL.md`. Refresh both copies after changes. Start Docker Desktop before Codex and verify `codex mcp get context-mode` outside the checkout. The profile uses the same isolated image and requires no host installation of Context Mode.

[D-64](../ARCHITECTURE.md#13-decisions) applies only to developer tools. [Upstream](https://github.com/mksglu/context-mode/tree/v2.2.25) ships the stdio server under Elastic License 2.0 with bundled dependencies and their own notices. Its normal installation can execute host commands, fetch URLs and retain a project database. Use only the local Docker Desktop Linux engine and this reviewed image. No global install, gateway, plugin, hooks, session capture or auto-update.

```powershell
.\.venv\Scripts\python.exe tools/context-mode/build.py
.\.venv\Scripts\python.exe tools/sync_mcp.py
.\.venv\Scripts\python.exe tools/context-mode/check.py
```

The [builder](../../tools/context-mode/build.py) checks the Windows development environment against [locked versions](../../installer/requirements.lock) and exact METADATA hashes. It sends Docker only the Dockerfile, gate and numbered public text. The two source ranges cover regex 2026.11.19 description lines 1–1036 and tqdm 4.70.1 lines 158–1399, excluding links, Windows paths, handles and environment references. Count lines after the first blank line in METADATA. Public text remains in the local image and build cache. Never package logs, datasets or private files. Re-review ranges and digests on dependency changes.

After building the image, sync both generated configurations as described above. Reopen trusted sessions. Use `--no-context-mode` on unsupported hosts for both sync and drift checks. Claude Code reads the manifest directly and retains its own approval boundary. Leave global approvals unchanged. New sessions start with an empty index (Antigravity's Language Server may reuse a running stdio container across sessions until timeout or re-sync; stopping a pooled container externally returns exit status 137 until `.agents/mcp_config.json` is re-synced). The first `ctx_search` with an enumerated `reference` lazily indexes that public source, then searches it. Omit the reference for session content. Clients see only read-only search and session-local text indexing (`enabledTools: ["ctx_index", "ctx_search"]` in Antigravity). Upstream `context-mode` lists Antigravity in `UNSUPPORTED_HOSTS` for its host-hook installer; PrivacyGuard's `gate.mjs` stdio filter isolates clients from upstream hooks and works over standard MCP stdio. The client launches stdio directly. The sandboxed shell does not need the Docker named pipe. Follow [AGENTS.md §6](../../AGENTS.md#6-mcp-policy) for automatic selection and fallback.

Only in PowerShell sessions with existing Docker access, [search.ps1](../../tools/context-mode/search.ps1) accepts reviewed public text or safe aggregates. Keep each record together, including its source line number. Separate independent records with blank lines. Never put sensitive values in arguments. In Claude Code add `-Client claude-code`; in Antigravity add `-Client antigravity`.

```powershell
$safeRows | ./tools/context-mode/search.ps1 -Queries 'warning','regression'
```

The [stdio filter](../../tools/context-mode/gate.mjs) accepts up to 4 MiB per text and 12 queries of 256 characters each. Pattern checks catch common mistakes only. Apply [§6](../../AGENTS.md#6-mcp-policy) before input. No host mounts, network or Docker logs. SQLite lives in a 96 MiB tmpfs. EOF, a 30 s request timeout or a 30 min lifetime ends the container. After a disconnected client check `docker ps --filter ancestor=pg-context-mode:2.2.25` and stop only your own orphan by ID. Client histories remain subject to client policy.

End the session and restore defaults as above to disable. To uninstall, remove the local image with `docker image rm pg-context-mode:2.2.25`. Runtime pulls are disabled. For upgrades review the official package, license, bundled dependencies, adapters and security changes, verify npm integrity, update the [Dockerfile](../../tools/context-mode/Dockerfile) digests, image tag in the manifest and commands here, rebuild, sync and repeat checks. Keep the previous image until verified.

#### Development measurements

See [default routing trials](../quality/window-1.40.md#development-tools) for 1.40. Earlier trials below used explicit enablement. To reproduce their disabled arm now use `--no-context-mode` or the per-session Codex override.

**Autonomous trials, Windows, 2026-12-28.** Codex CLI 0.144.0, `gpt-5.6-luna`, low effort, `exec --ephemeral --json --sandbox read-only -c features.apps=false`. In a detached `0e943d6` worktree use the current AGENTS.md and image. Write each full numbered value from `build.py` function `references` as UTF-8 `<label>.txt` in the worktree root for both arms. Sync defaults. Vary only `-c mcp_servers.context-mode.enabled=false` or `true`. Fresh sessions used matching Russian requests within each pair, no tool names or search results. Include startup, discovery, verification and final answer. Count input once including its cached subset, plus output including reasoning. No direct compaction events observed in JSONL. Provider cache varied. These counts do not measure billing, quota or compaction frequency.

- Small task asked whether the Structurizr manifest specifies a memory limit. Both correctly reported it absent.
- Detector review asked for best fuzzy match, error count order, timeout unit and scope, and safe concurrent matching. Check BESTMATCH (39 or 592), substitutions/insertions/deletions (604), seconds across the operation (1016), unchanged string (19).
- ML progress logging asked about alternating iteration speeds, non-terminal output, bar cleanup and minimum update interval. Check miniters=1 (424 or 928–929), disable=None (430), leave=False (396–398 or 554/827) and mininterval=0.1 seconds (411). Both reviews required original description line numbers.

| Task | MCP | Runs | Input | Cached | Output | Total | Wall s | Shell / search calls |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| regex | off | 3 | 426562 | 351402 | 3002 | 429564 | 94.7 | 14 / 0 |
| regex | on | 3 | 249932 | 188875 | 1853 | 251785 | 62.2 | 1 / 10 |
| tqdm | off | 3 | 406275 | 365337 | 3006 | 409281 | 93.4 | 14 / 0 |
| tqdm | on | 3 | 303243 | 238649 | 1737 | 304980 | 60.0 | 4 / 5 |
| small | off | 1 | 37004 | 18166 | 111 | 37115 | 8.2 | 1 / 0 |
| small | on | 1 | 37003 | 18166 | 106 | 37109 | 9.7 | 1 / 0 |

The two larger tasks ran in alternating pairs (regex on/off, tqdm off/on, small on/off, regex off/on, tqdm on/off, tqdm off/on, regex on/off). With MCP, all six reviews started with successful reference searches. All 24 facts and line references checked out. Native controls got the facts right, though one omitted the literal timeout keyword and two shell commands exited 1 before recovery. Counts include failed calls. No raw transcripts were retained. Small tasks stayed native.

Across those six pairs, total tokens fell 33.6% (838845 to 556765), elapsed time fell from 188.1 to 122.2 seconds. One tqdm run with four follow-up shell reads cost 161381 vs 125258 tokens. Uncached input plus output **increased** 5.8% (122106 to 129241). This is evidence for two specific documentation workloads only. No measured benefit for small lookups or private logs.

**Antigravity autonomous trials, Windows, 2026-12-28.** Antigravity App `44.9.1` (`hub-2.43.1`), `gemini-4-hydrogen-tiered-high` (`flash`), fresh conversations created via local `ConversationService` and deleted after collecting aggregate telemetry from `transcript.jsonl` (`input_tokens` = uncached input, `cache_read_tokens` = cached input, `output_tokens` = output). Both arms used identical Russian prompts (same four `regex` and `tqdm` facts/lines and `small` Structurizr check as above) with local numbered copies in `.tmp-cm-eval/`, varying only `.agents/mcp_config.json` via `sync_mcp.py --client antigravity` (off vs `--enable context-mode`). Alternating order: `regex` on/off, `tqdm` off/on, `small` on/off, `regex` off/on, `tqdm` on/off, `regex` on/off, `tqdm` off/on.

| Task | MCP | Runs | Input (total) | Cached | Uncached | Output | Total | Wall s | Shell / read calls |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| regex | off | 3 | 308799 | 201382 | 107417 | 12127 | 320926 | 85.5 | 7 / 9 |
| regex | on | 3 | 284956 | 196395 | 88561 | 10454 | 295410 | 76.4 | 0 / 15 |
| tqdm | off | 3 | 418191 | 296815 | 121376 | 13020 | 431211 | 94.6 | 7 / 14 |
| tqdm | on | 3 | 541822 | 428565 | 113257 | 12948 | 554770 | 100.8 | 0 / 23 |
| small | off | 1 | 34893 | 14895 | 19998 | 457 | 35350 | 8.2 | 0 / 1 |
| small | on | 1 | 34866 | 14908 | 19958 | 395 | 35261 | 8.2 | 0 / 1 |

All 14 runs answered accurately (all 24 facts and exact line numbers verified across the 6 `regex`/`tqdm` pairs; both `small` runs correctly reported `--memory` absent and stayed native with 1 `read_file` and 0 MCP calls). With MCP enabled, all 6 `regex`/`tqdm` runs autonomously invoked `call_mcp_tool` on `context-mode` with 0 shell calls (vs 14 shell calls when disabled). Across those 6 pairs, uncached input plus output fell 11.3% (253940 to 225220; `regex` total tokens fell 8.0% and wall time fell 10.6%), while combined total tokens including cached re-reads increased 13.0% (752137 to 850180) because `tqdm` made 23 follow-up `read_file` verification calls across extra turns. No billing, quota or compaction claims are made from these counts. Separate live Antigravity checks verified `ctx_index` + `ctx_search` on session text (`L42 WARNING failed=test_example exit=1 score=0.012345`), `-32602` rejection on `password=forbiddenprobe`, immediate deactivation via the then-default Antigravity sync, and `./tools/context-mode/search.ps1 -Client antigravity` on 200 joined Git commits (15650 to 109 B, 6065 ms), `v20-qualification-audit.json` (3509 to 1114 B, 1288 ms) and 21 standalone pytest results (644 to 178 B, 3654 ms) with exit code 0 and 0 orphan containers afterwards.

**Failure analysis.** Earlier pilots with the helper or generic discovery instructions often selected shell reads, and one gave the wrong miniters setting. The Windows shell could not open the Docker engine pipe. Direct stdio connected, but the filter dropped search metadata and a non-interactive search was cancelled. Marking only search read-only and closed-world, then naming the deferred function in AGENTS.md, enabled autonomous selection. No changes to approvals or sandbox. Smoke checks covered both client adapters, isolation, rejection, missing image (125), warning/error preservation and cleanup. Claude Code 2.1.337 connected but both the instruction check and real task failed before inference with `OAuth session expired and could not be refreshed`. Its rule inheritance, routing and token consumption are NOT_VERIFIED. No Desktop reload test.

**Agent trials, 2026-12-28.** Codex CLI 0.144.0, `gpt-5.6-luna`, low effort, ephemeral read-only sessions on detached `232fab7`. The task asked for four documented regex behaviors with line numbers. Use the public description from the pinned `regex` 2026.11.19 METADATA starting at Introduction, numbered from 1, omitting URLs and path examples while preserving line numbers. No task prompt named the tool.

| Three runs per configuration | Input (cached subset) | Output | Successful automatic searches |
| --- | ---: | ---: | ---: |
| Native control without routing instruction | 226709 (156916) | 2142 | 0 |
| With routing instruction and helper | 246827 (173946) | 2504 | 0 |

Both earlier groups used native commands. Totals include repeated prompt context. The difference measures run variability and routing overhead together. A separate four-topic overview with the document size specified triggered the helper automatically, but Docker access was denied and native search completed the task. One earlier attempt received HTTP 429 without usage.

**Controlled retrieval only.** One paired Codex run with the same model and effort, no tool calls by the model and zero cached tokens. Full numbered paragraphs used 32467 input + 210 output tokens. Supplying Context Mode results for `timeout`, `concurrent`, `BESTMATCH` and `fuzzy_counts` used 18622 + 193. Both answers identified the four facts and cited lines 1016, 19, 39 and 604. The 13862-token reduction (42.4%) excludes query selection and retrieval by an agent. Contiguous input had omitted line 604 in an earlier search. No quota or compaction conclusions.

**Output volume only.** Windows, detached `1f7cd05`, three alternating trials per method, median wall ms including producer and startup, stdout bytes. Each case used one shell invocation. Exact filtering selected the known row locally. Context Mode added one container and three protocol requests (initialize, index, search). No model calls.

| Projection and query | Full B / ms | Exact B / ms | Context Mode B / ms |
| --- | ---: | ---: | ---: |
| Git, 2 records | 125 / 82 | 58 / 115 | 157 / 1467 |
| Git, 200 records | 12052 / 6622 | 58 / 6073 | 828 / 7482 |
| 18 standalone tests | 330 / 1398 | 18 / 1413 | 48 / 2384 |

Git used `git log --format=%ct --shortstat -N`, joining each timestamp and counts on one line, searching for `1798440755`. Tests used §6 standalone files with `-v`, projecting only ordinal, outcome and progress, searching for `case17`. All producers exited 0 and target values survived. An earlier unjoined 505-record trial returned only the timestamp (43 of 31192 bytes), losing the counts. Keep records together and check the original. Prefer direct filtering for known fields.

### Structurizr

DSL tools only, loopback port, read-only container, no capabilities:

```powershell
docker run -d --rm --name pg-structurizr-mcp -p 127.0.0.1:3790:3000 -e PORT=3000 --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges --memory 768m structurizr/mcp@sha256:fc4ef98b7da925d62b08c71a90eb995a527fae30e2c04b39e3041f253c135539 -dsl
```

```powershell
docker stop pg-structurizr-mcp
```

`structurizr/cli:latest` accepts invalid files and is not evidence.
