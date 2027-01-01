# Runtime Performance and Resource Optimization for 1.40.1

Scope: end-to-end runtime performance, memory, CPU, and handle optimization on `1.40.1` (`detection.v40`) without changing detection behavior, thresholds, production models, SR-02 worker isolation, SR-04 output verification, SR-05 coverage gating, or Vault/restore semantics. No ML recognition-quality claim follows from these E4 measurements.

## Measured Bottlenecks and Implemented Optimizations

| Area | Measured bottleneck | Resolution |
| --- | --- | --- |
| Default `PolicyEngine` construction | `analyze_document(..., engine=None)` constructed a fresh `PolicyEngine()` / `Detector()` (~169.3 ms) on every document, recompiling ~100 regex rules and Presidio recognizers per file. | Cached the immutable default `PolicyEngine` in `src/privacyguard/ingestion.py` keyed on `(detection.packaged_model, packaged_model())` so test mocks and `--candidate` overrides still invalidate cleanly; `NerModelError` maps to `DetectionError("NER_MODEL_UNAVAILABLE")`. |
| Cross-chunk element repetition | `analyze_document()` cleared its cell reuse cache every 1,024 elements, causing XLSX shared strings and repeated worksheet cells or metadata (`visibility`) to be re-scanned by both rules and ONNX NER. | Scoped the reuse cache to the single `analyze_document()` call keyed on `(structured, text)` with strict caps (16,384 entries, 8 MiB text, cleared in `finally`) and filtered already-cached segments out of `policy.prefetch()`. |
| Rule prefiltering & normalization | 53–85 rules ran on short table cells (e.g., all English prose rules on pure Cyrillic cells, all Presidio checksum recognizers on 14-char cells). | Added provably sound script (`needs_cyrillic`, `needs_latin`, `needs_letter`), length (`min_len`), digit (`min_digits`), and punctuation (`.`/`:`, `/`, `(`) prefilters in `src/privacyguard/detection.py` and skipped `_DIGIT_O` when no ASCII digit is present in `src/privacyguard/detection_text.py`. Verified byte-identical on 39,044/39,044 cases (`evaluation/detection_snapshot.py --rules-only`). |
| ONNX Runtime memory & batching | Unbounded CPU memory arenas grew RSS by +600 MiB on single prose documents and +1.6 GiB under 12-worker bulk load; mixed-length slices shattered into tiny padded batches; softmax ran on all-`"O"` rows. | Enabled `session.set_denormal_as_zero=1`, periodic CPU arena shrinkage (`memory.enable_memory_arena_shrinkage="cpu:0"` on wide batches `width >= 96` or every 16th `run()`), length-grouped prefetch after the first `BATCH` (32) texts, and row-masked softmax in `src/privacyguard/detection_ner.py`. |
| IR validation & worker startup | `decode_ir()` ran regex validation on every repeated path component (380k+ calls on `csv_5000`, ~0.74 s/call); worker imports loaded `decimal`, `queue`, and `threading` eagerly. | Cached validated path components per `decode_ir()` call (bounded to 65,536 strings, identical SR-03 checks) and lazy-imported `Decimal` in `src/privacyguard/document_ir.py` and `queue`/`threading`/`time` in `src/privacyguard/_parser_protocol.py`. |
| Vault batching & acronyms | `vault.py` executed per-value SQLite `SELECT`/`INSERT` during `_materialize` and per-ref `SELECT` during `_render`; `_defined_acronyms` ran regex on paragraphs without `(`. | Added in-transaction lookup cache + `executemany` batch inserts in `_materialize`, chunked 500-ref `IN (...)` reads in `_render` (`src/privacyguard/vault.py`), and a fast `"(" not in text` guard in `src/privacyguard/document_names.py`. |
| Bulk concurrency defaults | `DEFAULT_WORKERS = 12` oversubscribed 8 physical cores alongside 8 NER threads and 12–24 AppContainer workers, driving host CPU above 64–85% and tree memory to 2.3–3.0 GiB. | Balanced `DEFAULT_WORKERS = min(6, max(2, (os.cpu_count() or 4) // 2))` in `src/privacyguard/app/bulk.py` (explicit `--workers 1..16` unchanged). |

## Matched Before-and-After Benchmarks (QR-10 / QR-11)

Three interleaved runs (`base` `83e521f` vs `new`) on the same host (AMD Ryzen 7 5800HS, 16 logical processors, 15.4 GB RAM, Windows 11 `10.0.26300`) and fresh scratch `AppContainer` installations (`evaluation/load_app.py` and `evaluation/load_bulk.py`, [receipt](perf-1.40.1-interleaved.json)). All workloads verified `decisions_sha256` equality and `restored_equal == True` (where reversible).

| Workload | Analyze (base → new) | Protect (base → new) | Restore (base → new) | Peak RSS (base → new) | Process CPU (base → new) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `prose_200` (200 paragraphs, 136k chars) | 43.25 → **42.39 s** (-2.0%) | 0.89 → **0.55 s** (-38.2%) | 0.76 → **0.58 s** (-23.7%) | 1,622 → **1,452 MiB** (-170 MiB) | 259.4 → **255.3 s** (-1.6%) |
| `csv_5000` (5,000 rows, 20,004 cells) | 45.93 → **40.91 s** (-10.9%) | 7.35 → **5.78 s** (-21.4%) | 4.78 → **4.20 s** (-12.1%) | 1,335 → **1,272 MiB** (-63 MiB) | 268.3 → **257.0 s** (-4.2%) |
| `xlsx_2000_f` (2,000 rows, 4,000 formulas) | 85.10 → **75.73 s** (-11.0%) | 4.39 → **4.14 s** (-5.7%) | 3.55 → **3.40 s** (-4.2%) | 1,325 → **1,285 MiB** (-40 MiB) | 595.9 → **435.1 s** (-27.0%) |
| `pptx_30` (30 slides, tables, notes) | 5.22 → 5.37 s (+2.9%) | 0.64 → **0.60 s** (-6.3%) | 0.89 → 0.93 s (+4.5%) | 1,206 → 1,256 MiB (+50 MiB) | 31.8 → 32.8 s (+3.1%) |
| `pdf_20` (20 pages, ruled tables) | 12.55 → 14.90 s | 5.13 → 5.19 s | — (irreversible) | 1,346 → **1,316 MiB** (-30 MiB) | 77.4 → 85.8 s |

### Bulk mixed-format export (`bulk_100_mixed`, 100 distinct files across all 6 formats)

| Arm (median of 3 interleaved runs) | Wall time | Throughput | Parent CPU | Host CPU avg | Tree peak RSS | Peak handles | Mismatches / left |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `BASE` (`--workers 12`) | 33.75 s | 2.96 files/s | 71.42 s | 64.3 % | 2,288 MiB | 897 | 0 / 0 |
| `NEW` (`--workers 12`, matched) | **32.70 s** | **3.06 files/s** | **70.28 s** | 66.1 % | 2,291 MiB | 898 | 0 / 0 |
| `NEW` (`--workers 6`, new default) | 34.34 s | 2.91 files/s | **50.92 s (-28.7%)** | **47.3 % (-17.0 pp)** | **1,980 MiB (-308 MiB)** | **779 (-118)** | 0 / 0 |

## Post-fix 100,000-file Manifest Handle Verification

Exercised `bulk-all-formats-v1` (100,000 distinct files across TXT/CSV/DOCX/XLSX/PPTX/PDF, 619,889 cells) on the fresh optimized `1.40.1` scratch `AppContainer` runtime (stopped at 8 saved files, matching Run 1 of [bulk-100000-all-1.40.1.json](bulk-100000-all-1.40.1.json); [receipt](bulk-100k-manifest-handles-1.40.1.json)):

- **Peak parent handles:** `100,301` → **`1,580`** (**-98.4%**, bounded by 1,000-entry future batching in `_manifest()`).
- **Peak tree RSS:** `2,033 MiB` → **`1,601 MiB`** (**-432 MiB**).
- **Peak parent working set:** `1,955 MiB` → **`1,775 MiB`** (**-180 MiB**).
- **Peak workers / workers left:** `24 → 12` / **`0`**.

## Trade-offs and Remaining Limitations

- **Single-use PDF worker startup (`SR-02`):** `import pymupdf` accounts for ~957 ms per single-use AppContainer process (3 workers per PDF). Preserving strict single-use worker isolation (`SR-02`) and independent re-extraction (`SR-04`) is non-negotiable, so PDF latency remains bounded by PyMuPDF import overhead.
- **Packaged ONNX model footprint:** Four pinned ONNX encoders occupy ~980 MiB RSS at load time; periodic arena shrinkage keeps runtime growth bounded without altering weights or thresholds.
- **Shared workstation variance:** Benchmarks ran on a shared Windows 11 laptop (not a dedicated host); small workloads (`pptx_30`, `pdf_20`) show normal run-to-run variance.
