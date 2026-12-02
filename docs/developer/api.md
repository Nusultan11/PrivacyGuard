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
| `analyze(name, blob)` / `analyze_text(text)` | Validates format/size (≤ 16 MiB; image files raise `IMAGE_UNSUPPORTED`), extracts in the worker, runs the configured detector, and returns `Session` (`items`, `complete`, `issues`, `notes`). |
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
3. Measure on admitted datasets with `evaluation/real_data.py` in an authorized cloud runtime. Update `docs/quality/README.md` and STATE. Increment `POLICY_VERSION` on decision changes (`PR-10`).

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

For data audit and preparation, pass `--data-only` before `--`; the source archive then omits packaged model files.

Test and reference scoring (`real_data.py --split test|reference`) checks every evaluated sample against every training, development and model-contaminated text with one streamed `ContaminationScan`: the evaluated cohorts are indexed and the learning parts are read once, so memory follows the evaluated samples, not the learning corpus. `--contamination DIR` keeps the scan receipt; a complete receipt with the same fingerprint (evaluated texts, learning parts and SHA-256, parser and scan code, thresholds) is reused and an interrupted scan leaves none. `--pipeline document` scores the application path (production text extractor, `analyze_document` with the Workspace profile and D-25 repeat propagation); `--pipeline detector` scores `Detector.detect` per sample. To prepare a T1 corpus for the existing spaCy and transformer NER objectives, use `prepare --positive-auxiliary-only`. It drops auxiliary rows without a known PERSON or ORGANIZATION span before deduplication. These objectives use only positive spans and leave all other tokens unknown. LOCATION spans remain available alongside the target labels. Omit this option for auxiliary objectives that use unlabeled or LOCATION-only rows. The preparation receipt counts the excluded rows. The post-preparation audit reports dataset, language and domain groups, including remaining span integrity issues.

A registered checkpoint ([models.json](../../evaluation/models.json)) is mounted on Kaggle through the job output that produced it (`--source JOB`). If that output is gone, upload the copy from persistent storage as a private Kaggle dataset and mount it the same way.

### ML jobs (Modal, `QR-13`)

`modal run evaluation/modal_run.py --job JOB --datasets ID[,ID...] --command "COMMAND"` packs the same source bundle as `kaggle_run.py --data-only` and runs COMMAND in the private Modal app `privacyguard-research` (4 CPUs, 32 GiB). The container verifies the bundle's SHA-256 and downloads only the files pinned for the named register entries: an admitted dataset's `url` and `sha256`, or an acquisition candidate's `reserve_shards` when its `approved_runtime_use` names Modal. Inputs are cached in the private volume `privacyguard-public-datasets`. `@DATA` is that folder and `@OUT` is `privacyguard-runs/JOB`, which must be new. Only `*.json`, `*.log` and `*.txt` files of at most 4 MiB are returned to `%LOCALAPPDATA%\PrivacyGuard\research\modal\JOB` with `modal-receipt.json` (source commit, bundle and input hashes, returned file hashes). `@RUNS/JOB` reads the output of an earlier job in that volume. `--gpu` runs on one NVIDIA L4 with the training packages of the verified Colab profile (transformer tuning, training, export); use it when Kaggle's weekly GPU quota is exhausted. The Modal CLI must be authenticated. Run it from PowerShell (pass `--datasets ","` for none: Windows PowerShell drops an empty argument), or prefix `MSYS_NO_PATHCONV=1` in Git Bash.

### ML jobs (Google Colab, `QR-13`)

Open [the private Colab notebook](../../evaluation/colab_ru_ner.ipynb) on a hosted GPU runtime. On the workstation create the source bundle from a clean checkout. Use the checkout named by the bundle for the entire run.

```powershell
.\.venv\Scripts\python.exe evaluation/colab_run.py bundle .tmp-colab/bundle
Get-FileHash .tmp-colab/bundle/privacyguard-code.bin, .tmp-colab/bundle/bundle.json
```

Set both SHA-256 values in the first code cell. Transfer only the indicated source bundle and manifest to the private runtime using notebook upload or the official Colab CLI. The notebook checks both hashes and verifies the Python version and pinned dependency closure in [colab-requirements.txt](../../evaluation/colab-requirements.txt). It expects Colab's CUDA-enabled PyTorch wheel. The dataset register and upstream model revisions are inside the hashed source bundle. Stage receipts record the Python version, NVIDIA device and driver, pip environment digest, commands, exit status, timings and artifact hashes. Private source transfer requires approval for the actual payload. [SR-16](../security-model.md#sr-16-ml-research-computation-development-only), [Colab resource limits](https://research.google.com/colaboratory/faq.html).

After each stage or trial, transfer the printed snapshot file to the workstation and archive it under the existing PrivacyGuard storage root. Record its printed SHA-256 before download. This uses `CloudStorage` for verified writes to `experiments/colab-ru-ner/<commit>/`. Keep the most recent snapshot per stage available for recovery and retain older receipts as evidence.

```powershell
colab download <runtime-snapshot> .tmp-colab/stage.tar.gz -s <session>
.\.venv\Scripts\python.exe evaluation/colab_run.py persist <stage> .tmp-colab/stage.tar.gz <sha256>
```

Single research jobs use the [Google Colab CLI](https://github.com/googlecolab/google-colab-cli) (Linux or macOS; on Windows run it in WSL) instead of the notebook. Build the bundle as above, then:

```bash
colab new -s JOB [--gpu T4]
colab upload -s JOB .tmp-colab/bundle/privacyguard-code.bin /content/privacyguard-code.bin
```

In the runtime verify the archive SHA-256, extract it to `/content/privacyguard`, install the bundle's pinned packages with `--no-deps` (Colab's CUDA PyTorch stays), and run `python evaluation/colab_run.py job NAME -- COMMAND` (`@OUT`, `@ROOT`, `@CACHE`; see the module docstring). `train_cycle.py --params JSON --seeds N` trains one seed per session within the runtime limits. Download `environment.json`, `run.log` and the stage receipts with `colab download`, then `colab stop`. Never mount Google Drive in the runtime: the CLI account and the storage account can differ, and the mount needs full Drive scope. Upload a parent checkpoint from persistent storage with `colab upload` after checking its directory digest.

Use the restore cell on a replacement runtime. Stage recovery recreates the transient corpus and verifies its hashes. Optuna uses a JSONL journal with one trial per stage invocation. Persist it after every trial. Rerun a seed if its training process was interrupted before a completed stage was preserved. Raw datasets and unsanitized spaCy checkpoints stay in the runtime. The shared persistent dataset layout and pinned raw releases are described in [§7](#7-persistent-storage-and-source-backup).

The frozen plan audits the register and each prepared corpus before training. It compares FactRuEval only, FactRuEval plus WikiNER, FactRuEval plus RusLawOD, and the full Russian mixture. Each arm uses the same capped non-Russian learning pool and the same development rows. spaCy, MiniLM at two depths, and multilingual DistilBERT provide resource and development comparisons. Existing checkpoints whose selection or training exposure overlaps FactRuEval provide historical context. Require a disjoint cohort for a scored checkpoint reuse comparison. The export stage checks lineage and ONNX parity and reports aggregate integrated development results. Shortlist by macro fully protected rate on FactRuEval after a Russian gain, at least 99% artifact parity, at most a five-point precision loss against rules and at most a one-point F1 or protection loss on parts comparable with the shipped system. Ties favor smaller artifacts. Promotion still requires the independent gates in `QR-07` and `QR-14`.


Packaging and load:
- Provenance (D-19): every prepared corpus and every trained, exported, quantized, fused or packaged artifact holds `provenance.json`, bound to its files. `python evaluation/provenance.py show <dir>` prints the verified lineage and recomputed eligibility (exit 1 when not deployable); `python evaluation/provenance.py check` verifies every production entry of `models.json` (also run by `tests/test_provenance.py`). Register a promoted model with the record of its package, `artifact_licence` and `notices` its obligations require. Moving or renaming an artifact keeps its record; changing any file invalidates it; a missing record means not deployable.
- `train_ner.py package --work <corpus> --source <model-best> --target src/privacyguard/models/ner` packages a qualified spaCy model; into `src/privacyguard/models/` it requires a deployable source lineage (machine paths removed, string store reduced after proving identical entities) and prints the digest for `detection_ner.MODEL_SHA256`; prove unchanged rules with `evaluation/detection_snapshot.py --rules-only`. Replacement and rollback: [`QR-14`](../QUALITY.md#qr-14-model-lifecycle-and-reuse).
- `evaluation/load_app.py [--kazakh | --prose] [--jobs 2] --candidate <onnx dir> [--threshold T] [--threads N] [--sync]` replaces the packaged model in the measuring process only (`QR-07` criterion 4); median of three runs interleaved with the same command without `--candidate`.
- `Detector(ner_model=None)` builds the rules-only detector for measurements and rule tests. Model files are byte-hashed, so `.gitattributes` marks `src/privacyguard/models/**` binary.

### Human annotation and admission

1. **Admit the source for its intended use.** Review the original text and annotation terms, privacy, coverage and quality under [QR-01–QR-04](../QUALITY.md#qr-01-admissible-recognition-evidence). Pin the public bytes by HTTPS URL and SHA-256, record roles and exposure, and retain official splits. Leave unresolved rights in the candidate register. For new documents, keep a local provenance inventory and group revisions and related originals under the same source group. Extract files with the isolated worker.
2. **Freeze original text and labels.** An inventory has `format: "human_documents_v1"`, `categories` (IDs in [categories.py](../../src/privacyguard/categories.py)) and `documents`. Each document has `document_id`, `source_group`, `source_record`, `source_sha256`, `domain`, `language` and ordered original `segments`. IDs and domains are lowercase ASCII slugs. Use a language tag or `mixed`. Store the original bytes at `raw/<source_record>`. Mention records are `[segment_index, start, end, category, entity_id_or_null, exact_surface]` with zero-based Unicode code-point offsets and exclusive end. `locate` prints offsets for one exact surface. Link known PERSON aliases with a document-local positive number for document scoring.
3. **Choose the annotation method for the role.** The human workflow below validates two complete reviews and any adjudication. Other reliable human-verified releases can enter development or test through a supported parser. For training-only documents, `assemble-learning` accepts an object with `inventory_sha256` and `documents`, mapping every document ID to a mention array. Entity links are optional in this route. An unlabeled document has an empty array. Record the actual method and coverage for the release.
4. **Pin the release.** Both assembly commands validate offsets, exact surfaces and raw-source SHA-256. The rights record binds `inventory_sha256` to `status: "approved_public_redistribution"` plus HTTPS `content_terms`, `annotation_terms` and `review_record`. Authorized publication is separate. Register the immutable digest and URL, format (`human_documents_v1` or training-only `research_documents_v1`), identity `labels`, language, domain, terms URLs and `public_redistribution: true`. The register requires `annotation.method`, `coverage` (`complete`, `partial` or `unlabeled`) and `human_verified`. Set `deployable_training` from the intended use and record applicable obligations before any promotion. Keep raw, review and release text outside Git and MCP. Kaggle fetches the approved public release by digest.
5. **Audit and prepare in an authorized cloud runtime.** The default uses all eligible rows after cleaning. `--training-dataset` selects training sources while the leakage checks retain access to all reserves. `--training-budget` limits supervised rows in the named languages only. `--purpose research` permits research-only weights. Complete annotations feed both trainers. Partial and unlabeled rows enter `auxiliary.jsonl` in the runtime. Transformer `screen`, `tune` and `train` accept `--include-partial` for positive spans with unannotated tokens masked. Use unlabeled rows with a suitable auxiliary objective. Review the preparation receipt and post-preprocessing audit before experiments. For authoritative evaluation keep an untouched, representative human-verified cohort.

```powershell
python evaluation/annotation.py <inventory> review-template reviewer-a <review-a>
python evaluation/annotation.py <inventory> review-template reviewer-b <review-b>
python evaluation/annotation.py <inventory> locate <document-id> <segment-index>
python evaluation/annotation.py <inventory> compare <review-a> <review-b> <adjudication>
python evaluation/annotation.py <inventory> assemble <review-a> <review-b> <public-release.jsonl> --adjudication <adjudication> --rights <rights> --raw <raw-folder>
python evaluation/annotation.py <inventory> assemble-learning <annotations.json> <training-release.jsonl> --rights <rights> --raw <raw-folder>
```

For the held-out Russian administrative and legal reserve, `evaluation/heldout_cohort.py select --shards @DATA --out @OUT` runs in a research runtime with the datasets `ruslawod-official-acts,ruslawod-09-business,ruslawod-10,ruslawod-11`. It selects documents by publisher metadata, headings and the corporate legal-form pattern, never by a detector. It returns `selection.json` with counts and public act identifiers. On the workstation, `python evaluation/heldout_cohort.py inventory --shards <verified shard folder> --selection selection.json --out <empty folder>` writes `inventory.json` and `raw/` for the two reviews above. Keep the reviewers' files, the adjudication and the inventory outside Git. Neither the detector nor its output may be shown to reviewers.

Omit `--adjudication` if the two complete reviews agree. Use an existing local directory on a hard-link-capable filesystem (NTFS on Windows). The tool refuses to overwrite output. These commands assemble and validate annotation releases. Split exceptionally large document releases into independently pinned artifacts. Contractual data remains outside the register, persistent storage and cloud research pending [ROADMAP item 3](../ROADMAP.md).

### AI-assisted annotation (`QR-15`)

When human annotators are unavailable, `evaluation/annotate_run.py` labels PERSON and ORGANIZATION in approved public research documents with the registered annotation models (`evaluation/models.json` `annotation_models`). Each model lists the runtime profiles it runs in. `modal` uses `evaluation/modal_annotate.py` (one GPU class per model with fallback GPU types; weights are fetched on CPU into the private volume first). `kaggle` runs one local vLLM server at a time on the kernel's two T4 GPUs. Roles are frozen per profile in `annotate_run.ROLES`. Stage new scripts with `git add` first: both runners bundle tracked files only.

```powershell
modal run --detach evaluation/modal_annotate.py --job <job> --stage smoke|pilot|annotate
.\.venv\Scripts\python.exe evaluation/kaggle_run.py <job> --gpu --data-only --pip vllm==0.11.0 transformers==4.57.1 -- python evaluation/annotate_run.py pilot --out /kaggle/working
```

1. **Smoke and pilot:** `smoke` loads every model of the profile on one synthetic line. `pilot` runs every model alone and the whole workflow on the FactRuEval training and development parts against their human labels. Choose the extractors, adjudicator and verifier from this result and freeze them with the guidelines before any target corpus is labelled.
2. **Annotate:** rebuild the cohort and extension inventories from the pinned shards (`heldout_cohort.py download` on Kaggle) and the registered selection. The selection content and the cohort inventory must match their registered SHA-256 commitments. On Kaggle, `heldout_cohort.py select` reproduces the selection; mount that job with `--source`. One run labels both corpora and the independent human parts (FactRuEval `reported_before`, Universal NER Russian PUD) with the same roles. It performs three independent extraction passes, majority agreement, adjudication of non-majority clusters and of unlabeled repetitions, an omission review confirmed by the verifier, boundary trimming, flat spans and PERSON linking. Releases (`ai_documents_v1`) are validated by `annotation.release_rows`. They stay in the private job output (`private/*.jsonl`) with the response cache (`*.resp`). Only `report.json`, `run.log` and receipts return. Rerun with the previous job as `--source` and `--resume <cache>` to reuse completed responses.
3. **Admit:** download the release from the private runtime, place it under persistent storage `datasets/processed/<cohort>/` with `python -m privacyguard.storage migrate`, and verify its SHA-256. Register it with `private_release` (`storage` and `modal_volume` paths), `format: "ai_documents_v1"`, `annotation.ai_verified: true`, `human_verified: false`, `teacher_models` and `annotation.quality_report`. Use the `training` role. Add `reference` only when the `QR-15` gate passes.
4. **Use:** `real_data.py --split reference` scores reference parts (evidence R1, never qualification). `train_ner.py prepare` treats `reference` as protected text and AI-verified `training` parts as complete annotations. Modal jobs read private releases from the mounted runs volume (`PRIVACYGUARD_PRIVATE_RELEASES`). The workstation reads them from persistent storage.

### Leakage audit and Independent Blind Test (`QR-04`, `QR-14`)

```powershell
# Full cross-dataset, near-duplicate, semantic (GPU), historical-corpus, and RusLawOD audit on Kaggle
.\.venv\Scripts\python.exe evaluation/kaggle_run.py <job> --gpu --data-only --pip pyarrow==23.0.1 -- python evaluation/data_audit.py --leakage-audit --output @OUT --semantic-model intfloat/multilingual-e5-small --semantic-revision 614241f622f53c4eeff9890bdc4f31cfecc418b3

# Fail-closed independent qualification gate
.\.venv\Scripts\python.exe evaluation/real_data.py --ner <dir> --ner-beside-packaged --require-independent --output <out.json>

# Development side: freeze candidate & acceptance criteria into a Blind Test submission bundle
.\.venv\Scripts\python.exe evaluation/real_data.py --ner <dir> --blind-submit --candidate-id <id> --criteria '{"PERSON":{"min_precision":0.85,"min_f1":0.80,"min_protected_fully":0.80}}' --output submission.json

# Independent evaluator side (external custody outside repository and PRIVACYGUARD_STORAGE_ROOT):
.\.venv\Scripts\python.exe evaluation/real_data.py --ner <dir> --blind-evaluate --submission submission.json --blind-manifest <external>\blind-manifest.json --ledger <external>\blind-ledger.json --output attestation.json

# Development side: verify aggregate-only attestation integrity and quota compliance
.\.venv\Scripts\python.exe evaluation/provenance.py blind-verify --submission submission.json --attestation attestation.json
```

## 6. Tests and verification

Use the project interpreter `.\.venv\Scripts\python.exe`. Skipped tests are not passed tests.

| Level | Command | Covers |
| --- | --- | --- |
| Source tree | `.\.venv\Scripts\python.exe -m pytest -q -ra` | Everything except real workers (those tests skip) |
| Linux worker | `docker build -f containers/parser.Dockerfile -t privacyguard-parser:test .`, then `$env:PRIVACYGUARD_TEST_IMAGE = docker image inspect privacyguard-parser:test --format '{{.Id}}'` | `tests/test_documents.py`, `tests/test_vault.py` |
| Windows worker | `powershell -ExecutionPolicy Bypass -File installer\install.ps1 -InstallDir <test>\PrivacyGuard -NoShortcuts -NoLaunch`, then `$env:PRIVACYGUARD_RUNTIME = "<test>\PrivacyGuard\runtime"` | `tests/test_product.py` AppContainer tests |
| Release gate | Both variables set, full suite with `--require-no-skips` | 0 failures, 0 skips |

[GitHub Actions](../../.github/workflows/verify.yml) runs on pull requests, pushes to `main`, and manual dispatch. Windows checks provenance, the independently rebuilt unsigned ZIP and Setup, development-signature verification, and unsigned Setup refusal. It installs from the verified development payload, runs `-m 'not docker_worker'` with AppContainer, and tests uninstall and data retention. Ubuntu builds the worker and runs `-m docker_worker`. Each job fails on any skip among its selected tests. The workflow publishes no packages and uses no production credentials. Installed window, production signing and backup checks remain in the release procedure.

The Windows job installs [runtime](../../installer/requirements.lock) and [test](../../tests/requirements.lock) locks in its test interpreter and runs `pip check`. Linux uses its own [wheel hashes](../../tests/requirements-linux.lock). To update the Linux lock, download x64 wheels with Python 3.12 for `installer/runtime-requirements.in` and the pinned pytest version, using the Windows lock's versions as constraints with the hash arguments removed. Run `python installer/lock.py <wheel-dir> --linux-tests`. Keep the [parser lock](../../containers/parser-requirements.lock) on the runtime versions and include its Linux platform wheels.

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
- **Bounded local cache:** `python -m privacyguard.storage prune-cache --dry-run` reports count and bytes before applying. Omit `--dry-run` to prune. Use `--cache-dir` for a custom local cache. Only managed `entries-v1/` files are candidates. Old-format downloads can be read by verified digest, and files beside the managed directory are preserved. Inspect storage with `status` before cleanup. Remove registered artifacts only after confirming the recorded backup and recovery path.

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

- **Claude Code** reads [.mcp.json](../../.mcp.json). [Project settings](../../.claude/settings.json) start with an empty approval list. Approve a server for the session that needs it through the approval prompt or the gitignored `.claude/settings.local.json`.
- **Codex** uses the generated, gitignored `.codex/config.toml`. Run the sync after editing server definitions or project approvals, then reopen the client in the trusted project. The sync preserves unrelated project settings and limits Serena and Playwright tools according to project policy.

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

`structurizr/cli:latest` accepts invalid files and is not evidence.
