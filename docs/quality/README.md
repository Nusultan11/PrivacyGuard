# PrivacyGuard Quality Report

Type: research record. Recognition quality of the shipped detector (1.2.0 names; 1.3.0 adds Kazakh organizations, §5.6) against 1.1.1, the ML experiments after it, and load measurements. Rules: [QUALITY.md](../QUALITY.md). Registers: [datasets.json](../../evaluation/datasets.json), [models.json](../../evaluation/models.json) (every model, its artifacts and reuse). Section and step names (for example "ROADMAP 2b") refer to the roadmap of the time; item 2 continued as ROADMAP item 6 (§5.6), now closed.

Raw results (machine-readable, aggregate counts only):
- 1.2.0 test sets: [real-data-1.2.0.json](real-data-1.2.0.json) (each set in its own language mode), [real-data-1.2.0-mixed.json](real-data-1.2.0-mixed.json) (mixed mode, as the application runs); 1.1.1 rules on the same samples: [real-data-1.2.0-baseline-rules.json](real-data-1.2.0-baseline-rules.json), [real-data-1.2.0-baseline-rules-mixed.json](real-data-1.2.0-baseline-rules-mixed.json); paired bootstrap: [real-data-1.2.0-bootstrap.json](real-data-1.2.0-bootstrap.json).
- Rejected configurations on test sets: [real-data-1.2.0-person-org.json](real-data-1.2.0-person-org.json), [real-data-1.2.0-person-org-mixed.json](real-data-1.2.0-person-org-mixed.json) (model also for organizations), [real-data-1.2.0-scope-all.json](real-data-1.2.0-scope-all.json) (model on all text, names and organizations).
- Model training and selection on development data: [ner-selection-1.2.0.json](ner-selection-1.2.0.json).
- ML cycle after 1.2.0 (Kaggle, 10,000-sample budget, transformer candidate, rejected before testing): [ml/](ml/) — audit [data-audit.json](ml/data-audit.json), corpora [prepare-receipt.json](ml/prepare-receipt.json), [screen.json](ml/screen.json), [tune.json](ml/tune.json), [train.json](ml/train.json), [export.json](ml/export.json), development systems [ml/dev/](ml/dev/), plan [qualification-plan.json](ml/qualification-plan.json), decision [selection.json](ml/selection.json), load [load-candidate.json](ml/load-candidate.json). Inference optimization (ROADMAP 2a): [load-candidate-2a.json](ml/load-candidate-2a.json), [parity-2a/](ml/parity-2a/). Integrated product and prose (2c): [load-2c.json](ml/load-2c.json). Shallower encoder (2b): plan [plan-2b.json](ml/plan-2b.json), receipts [ml/2b/](ml/2b/).
- ROADMAP 6 (agreed data scale, Kazakh organizations, 1.3.0): [ml/6/](ml/6/) — plan [plan.json](ml/6/plan.json), frozen candidate [frozen.json](ml/6/frozen.json), data [data-6a/](ml/6/data-6a/), scaled corpora and 6b baselines [prepare-6c/](ml/6/prepare-6c/), spaCy runs `spacy-*/`, error analysis [errors-6c/](ml/6/errors-6c/), packaging [package-k50/](ml/6/package-k50/), tests [test-6/](ml/6/test-6/), [test-6b/](ml/6/test-6b/), [test-6c/](ml/6/test-6c/), load [load-6.json](ml/6/load-6.json), [load-7.json](ml/6/load-7.json).
- Deployable Russian data and provenance (§13): [ml/ru-provenance-20261126/](ml/ru-provenance-20261126/), summary [ru-provenance-20261126.json](ru-provenance-20261126.json).
- Held-out Russian administrative and legal cohort, selected and pending human review (§20): [ml/ru-admin-heldout-20261201/selection-receipt.json](ml/ru-admin-heldout-20261201/selection-receipt.json).
- Earlier versions (rules only): [real-data.json](real-data.json); load: [load-appcontainer-csv-100k.json](load-appcontainer-csv-100k.json), [app-large-csv.json](app-large-csv.json), [app-large-csv-1.1.json](app-large-csv-1.1.json), [app-large-csv-1.1.1.json](app-large-csv-1.1.1.json), [app-large-csv-1.2.0.json](app-large-csv-1.2.0.json).

## 1. Summary

| Area | Status |
| --- | --- |
| `PERSON` in Kazakh text (KazNERD) | **Improved.** F1 33.8 → 94.6 %, fully hidden 20.0 → 92.8 %; precision 100 → 95.7 % (−4.3 points, within [`QR-07`](../QUALITY.md#qr-07-statistical-model-qualification)). In-domain: KazNERD test shares its source with the training split |
| `ORGANIZATION` in Kazakh text | **Improved in 1.3.0** (§5.6): F1 12.3 → 79.3 % on a fresh KazNERD part (precision 85.4 %, rules 80.0 %), 12.8 → 75.5 % on KazNERD test (precision 82.0 %, rules 87.0 %); fully hidden 6–7 → 68–72 %. In-domain (television news); other Kazakh documents `NOT_EVALUATED` |
| `PERSON`, `ORGANIZATION` in Russian and English text (UNER PUD, UNER EWT, TAB) | Unchanged from 1.1.1 (rules only): recall 0–9.6 %. The model fails `QR-07` there and does not run on such text |
| Models ([`QR-07`](../QUALITY.md#qr-07-statistical-model-qualification)) | `PASS` for the shipped configuration: the 1.2.0 name model and the 1.3.0 organization model, Kazakh text only, on every admitted test part |
| Formal identifiers (`KZ_IIN`, `KZ_BIN`, `DOCUMENT_NUMBER`, `RU_SNILS`, `IBAN_CODE`, `CREDIT_CARD`), `PHONE_NUMBER`, `EMAIL_ADDRESS`, `ADDRESS`, commercial categories | `NOT_EVALUATED`: no admissible real dataset. Rule findings are byte-identical to 1.1.1 (section 2) |
| External profile threshold ([`QR-06`](../QUALITY.md#qr-06-external-profile-qualification)) | `NOT_EVALUATED`; the cloud profile stays `BLOCK` |

## 2. Method

- Test sets: register roles `held_out` and `reported_before` (`QR-01`). The configuration was fixed on development data before the first test measurement.
- Learning sets: roles `training` (model weights) and `development` (early stopping, candidate selection), admitted under the same conditions (`QR-03`). FactRuEval-2016 and the Broad Twitter Corpus have no published split; they are divided by text hash (15 % development).
- Leakage control (`QR-04`): learning samples (sentences, tweets, lines of long documents) sharing an 8-word shingle with a test split or repository text were excluded from training and counted (413 KazNERD, 6,567 TAB — mostly court boilerplate; 40 + 894 + 6 development). Short sentences escape shingles: the first test run found 306 KazNERD training sentences (276 name/organization mentions) equal, after normalization, to KazNERD test sentences. Since then every test sample equal to a training or development sample is excluded from scoring and counted (353 KazNERD, 134 UNER EWT), for both systems. All numbers below use these samples.
- Match rule: *overlap* (`QR-05`): a gold mention is found when a prediction of the same category overlaps it; a prediction is correct when it overlaps a gold mention of the same category. *Exact* F1 is in the JSON. *Fully hidden*: share of gold mentions lying completely inside a finding of any category (the privacy measure).
- Baseline: 1.1.1 rules on the same samples. `evaluation/detection_snapshot.py --rules-only` on the current code and on the 1.1.1 code over the same corpus (19,932 scans) gave byte-identical output (SHA-256 `b0ee5803…`): the rules did not change.
- Reproducibility metadata (`QR-11`) is in each JSON: package 1.2.0, policy `detection.v6`, rule inventory SHA-256, model SHA-256 `1c8d71e5…`, Git commit with `src_modified: true` (the measured source is committed together with this report), Python 3.12.3, Windows 11 build 26300.

Reproduced as run for 1.2.0 (before `QR-13`; every ML step now runs on Kaggle through `kaggle_run.py`, [api.md §5](../developer/api.md#ml-jobs-kaggle-qr-13)):

```powershell
python evaluation/train_ner.py prepare --work <folder outside the repository>
python evaluation/train_ner.py train --work <folder>
python evaluation/train_ner.py package --work <folder>
python evaluation/real_data.py --output docs/quality/real-data-1.2.0.json
python evaluation/real_data.py --language-mode mixed --output docs/quality/real-data-1.2.0-mixed.json
python evaluation/real_data.py --ner none --output docs/quality/real-data-1.2.0-baseline-rules.json
```

## 3. Datasets

| Dataset | Language | Provenance | Licence | Role | Size used |
| --- | --- | --- | --- | --- | --- |
| TAB test / train / dev | en | European Court of Human Rights judgments, manual annotation | MIT | `held_out` / `training` / `development` | 127 documents / 19,134 / 1,468 paragraphs |
| Universal NER EWT test / dev | en | Web text: e-mails, reviews, forums | CC BY-SA 4.0 | `held_out` / `development` (never training) | 1,943 / 1,995 sentences |
| Universal NER PUD test | ru | News and Wikipedia | CC BY-SA 3.0 | `held_out` | 1,000 sentences |
| KazNERD test / train / valid | kk | Kazakh television news transcripts, manual annotation | CC BY 4.0 | `reported_before` / `training` / `development` | 10,954 / 89,815 / 11,127 sentences |
| FactRuEval-2016 | ru | Russian news and analytical articles, expert annotation | MIT | `training` (85 %) / `development` (15 %) | 1,424 / 248 paragraphs |
| Broad Twitter Corpus | en | Tweets stratified by time, place and use; expert or crowd + expert annotation | CC BY 4.0 | `training` (85 %) / `development` (15 %) | 7,925 / 1,414 tweets |

Training mentions: `PERSON` 26,478, `ORGANIZATION` 29,546, `LOCATION` 23,894 (organizations and places are contrast classes the shipped recognizer ignores; exact counts in [ner-selection-1.2.0.json](ner-selection-1.2.0.json)). The model is a derivative of CC BY 4.0 (KazNERD, Broad Twitter Corpus) and MIT (TAB, FactRuEval-2016) data; this table is the attribution.

## 4. Results (test sets)

Each set in its own language mode; 1.1.1 → 1.2.0 on the same samples. Wilson 95 % intervals where the result changed.

| Dataset | Category | Gold | Predicted | Precision | Recall | F1 | Fully hidden |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| KazNERD | PERSON | 1,128 | 229 → 1,101 | 100 → 95.7 % (94.4–96.8) | 20.3 → 93.5 % (91.9–94.8) | 33.8 → 94.6 % | 20.0 → 92.8 % |
| KazNERD | ORGANIZATION | 712 | 57 | 89.5 % | 7.2 % | 13.3 % | 7.2 → 7.6 % |
| TAB | PERSON | 1,018 | 102 | 96.1 % | 9.6 % | 17.5 % | 4.7 % |
| TAB | ORGANIZATION | 1,995 | 19 | 89.5 % | 0.9 % | 1.7 % | 0.6 % |
| UNER EWT | PERSON | 423 | 30 | 86.7 % | 6.2 % | 11.5 % | 5.7 % |
| UNER EWT | ORGANIZATION | 321 | 18 | 94.4 % | 5.3 % | 10.0 % | 4.4 % |
| UNER PUD | PERSON | 414 | 1 | — (n = 1) | 0.2 % | 0.5 % | 0.2 % |
| UNER PUD | ORGANIZATION | 276 | 0 | — | 0 % | — | 0 % |

- Paired bootstrap over KazNERD test sentences (2,000 resamples): `PERSON` F1 difference +57.7 to +63.9 points, precision difference −5.6 to −3.1 points (95 %). The point estimate of the precision loss is within `QR-07`; its interval reaches beyond 5 points.
- Exact-span `PERSON` F1 on KazNERD: 30.7 → 91.3 %. Remaining misses: 72 names not found at all, 9 partly covered.
- Mixed mode (how the application runs) gives the same 1.2.0 numbers; the 1.1.1 mixed baseline has 284 KazNERD `PERSON` predictions (precision 99.6 %, F1 40.1 %, fully hidden 24.7 %) and 2 UNER PUD `ORGANIZATION` predictions from other languages' rules, so the mixed-mode precision change on KazNERD `PERSON` is −3.9 points.
- The figures differ from the 1.1.1 report (KazNERD gold 1,332 there) because test sentences duplicated in learning data are now excluded for both systems.
- Detection speed (one thread): 260–360 thousand characters per second on English and Russian text (model not run); about 23 thousand on Kazakh text, about 10× slower than rules alone.

## 5. Name model: why, which, and where

**Underlying cause.** On development data 94–99.7 % of missed names and organizations were never touched by any rule (not boundary errors): the rules need a cue such as «ФИО:», a listed first name, a patronymic, initials or a legal form. More word lists cannot close this gap; a statistical recognizer is needed.

**Candidates** (selected on development data only; [ner-selection-1.2.0.json](ner-selection-1.2.0.json)):

| Candidate | Result | Decision |
| --- | --- | --- |
| Third-party ru/multilingual spaCy, Natasha/Slovnet, WikiNER-based models | Trained on automatically labeled data | Rejected without measurement under the former `QR-02`; since §12 a candidate under D-02 (rights, exposure, measured fitness) |
| `en_core_web_sm` 3.8.0 through Presidio `SpacyNlpEngine` (ROADMAP control experiment) | English F1 rises (TAB `PERSON` 16.9 → 79.5 %), precision falls 10–32 points (UNER EWT `PERSON` 90 → 69 %, `ORGANIZATION` 69 → 39 %); unusable on kk/ru (KazNERD `PERSON` precision 11 %) | Rejected: fails `QR-07`; OntoNotes is not an admitted, leakage-checkable split |
| Transformer models through PyTorch | Not tried in 1.2.0 | PyTorch would roughly triple the installed size; replaced by the ONNX route below |
| Own spaCy model v1 (`PERSON`, `ORGANIZATION` only) | Places tagged as names (Russian city and country names) | Replaced by v2 |
| Own model v2 (adds `LOCATION` as a contrast class and the Broad Twitter Corpus), all text | Large gains, but precision falls more than 5 points on FactRuEval (−13.5 / −20.3), UNER EWT (−25.4 / −19.0) and BTC (−15.9 / −37.8) | Rejected (`QR-07`) |
| Model v2 with an uppercase filter, or beam probabilities | Filter: no gain; beam parses of a greedily trained model are not calibrated | Rejected |
| Model v2, Kazakh text only, names and organizations | Development: `PERSON` −3.9, `ORGANIZATION` +11.6 points. Test: `ORGANIZATION` F1 13.3 → 81.1 %, but precision 89.5 → 83.5 % (−5.9 points) | Selected on development data; organization part rejected by the test gate (`QR-07` `FAIL`) |
| **Model v2, Kazakh text only, names** | Test: `PERSON` −4.3 points, F1 +60.9 points; every other set unchanged | **Shipped** |
| Multilingual-MiniLM-L12 fine-tuned, ONNX int8 (after 1.2.0, §5.1) | Development: Kazakh names and organizations pass (mean F1 +5.5 points); English and Russian organizations fail the precision gate; CSV fixture 1.88× after inference optimization (§5.2), mixed-length prose 7.2× in the product (§5.3) | Rejected on resources before any test measurement |
| The same encoder cut to 3 or 2 layers (§5.4) | 3 layers: Kazakh names below 1.2.0 on development; organizations beside the spaCy name model 2.18× on prose. 2 layers, organizations beside spaCy: passes development and resources; test: KazNERD `ORGANIZATION` F1 11.9 → 63.5 %, precision −14.3 points against rules | Rejected (`QR-07` criteria 4 and 2) |

**Scope.** Kazakh text is recognised by its specific letters (`ә ғ қ ң ө ұ ү һ і`); Russian and English text do not contain them. English court judgments (TAB) also passed on development data, but they cannot be told apart from other English text, where the model fails. On all text the model would raise TAB `PERSON` F1 to 92.3 % and UNER PUD `PERSON` to 60.5 %, but precision falls by 7.1 (TAB), 17.7 (UNER EWT) and 31.1 points (UNER PUD) ([real-data-1.2.0-scope-all.json](real-data-1.2.0-scope-all.json), measured after the configuration was fixed).

**Limits of the evidence.**
- KazNERD test shares source and annotation guidelines with the training split; quality on Kazakh contracts, letters or forms is `NOT_EVALUATED`. KazNERD has role `reported_before`, and the names-only configuration was measured after the organization part had been rejected on it (the held-out sets are not affected: the model does not run on them).
- The shipped model saw 306 short KazNERD sentences that also occur in the test split; they are excluded from scoring, not from the model (next retraining: drop normalized duplicates in `prepare`).
- Remaining KazNERD `PERSON` false positives are mostly places and objects named after people (districts, buildings, events) — ambiguous by nature.
- A segment without a Kazakh letter (for example a table cell «Нурлан Абенов», or a Russian paragraph in a Kazakh document) gets rules only.
- Russian: the only admitted human-annotated training corpus found is FactRuEval-2016 (1,735 names); NEREL, Collection3 and BSNLP have no usable licence. English: the admitted training data does not cover web text well enough.

### 5.1 Transformer candidate (ML cycle after 1.2.0)

Run entirely on Kaggle (`QR-13`) with at most 10,000 samples per role, split evenly by language (`QR-03`). Learning corpora: 9,999 training lines (kk 4,450, ru 1,100, en 4,449) and 10,000 development lines after leakage exclusion; the audit found no misaligned or out-of-bounds spans, and 489 KazNERD and 3,713 TAB learning lines equal to test text, which `prepare` excludes.

| Step | Result |
| --- | --- |
| Screening, one fixed recipe (development objective: macro F1 over dataset × category) | XLM-R base 0.810 (int8 alone exceeds the 250 MB budget), **MiniLM-L12 0.776**, DistilBERT 0.751 |
| Optuna (TPE, median pruning, 16 trials) | 0.789 (default recipe 0.776); three seeds 0.780–0.789 |
| Export | fp32 ONNX 487 MB, parity 100 %; dynamic int8 135 MB, parity 94.0–95.6 % (fails criterion 5); int8 embeddings with one scale per row, 200 MB, parity 99.8 % on all 10,000 development lines; the same with a Latin/Cyrillic vocabulary (147,272 of 250,002 pieces; Kazakh, Russian and English segment unchanged), 149 MB, same parity and development results ([export-lc](ml/export-lc/)) |
| Development system, rule fixed beforehand ([plan](ml/qualification-plan.json)) | Passes only for Kazakh text (names and organizations: KazNERD `ORGANIZATION` F1 12.3 → 77.7 %) and for Cyrillic names; English web text and Russian organizations lose more than 5 points of precision against rules |
| Resources ([load](ml/load-candidate.json)) | Analysis of the load fixture 148.2 s vs 42.8 s (Kazakh scope, 3.5×), 134.5 s vs 31.5 s (Cyrillic, 4.3×), 267.6 s (all text, 8.5×); limit 2×. Inference is ONNX Runtime compute (Python 0.12 of 8.9 s per 4,000 cells). Installed size +274 MB, or +222 MB with the reduced vocabulary (limit 250 MB); the vocabulary does not change analysis time |

**Decision:** rejected before any test measurement; 1.2.0 stays and the test parts remain unseen by this candidate. The model would close most of the measured gap for Kazakh organizations and Cyrillic names, but a compact multilingual transformer costs 3.5–8.5× the analysis time on large tables. The follow-up options were ROADMAP item 2 (closed, §5.2–5.5).

### 5.2 Inference optimization of the same candidate (ROADMAP 2a)

No retraining and no change to the model file. Receipts: [load-candidate-2a.json](ml/load-candidate-2a.json), Kaggle parity [parity-2a/](ml/parity-2a/).

| Step | Result |
| --- | --- |
| Reproduction (same host, same session) | 1.2.0 46.6 s, unchanged candidate 114.7 s (2.46×; 3.47× in the earlier session — ratios are compared only within one session) |
| Profile | ONNX Runtime matrix multiplication 75 % of model time; about 240,000 tokens at 42 MFLOP each meet the host's fp32 ceiling (about 180 GFLOP/s): 64 s of model compute alone. Tokenization, decoding and Python 2 of 66 s; batch size 32–256 and 8 instead of 4 threads change nothing measurable |
| Change (`evaluation/onnx_ner.py`) | Background prefetch: each document part's unique in-scope texts go to one inference thread, 16 at a time in document order, while the rules scan (ONNX Runtime releases the GIL); idle pool threads sleep instead of spinning; 4 threads. A failed step falls back to a single prediction, which still raises (`SR-12`) |
| Parity (Kaggle, 10,000 development lines) | Background route at 1, 4 and 8 threads and single predictions at 2 threads identical to the reference in every mention and confidence, for both artifacts (`QR-07` criterion 5) |
| Rejected | Operator fusion (attention not fused; confidence changed on 3,637 lines; no speed gain); larger batches and more threads (no gain); int8 matrices not repeated (1.24× and parity 95.6 % in §5.1) |
| Resources, Latin/Cyrillic artifact `154545b4`, median of three | Kazakh fixture 86.9 s vs 46.3 s (**1.88×**, limit 2×); fixture without Kazakh letters 33.4 vs 33.9 s; model load 0.82 s; RSS +251 MB; installed size +222 MB; process CPU time 305 vs 79 s (3.9×, not a criterion) |

**Decision:** `QR-07` criterion 4 `PASS` with criterion 5 proven: the candidate proceeds to the single test run of ROADMAP 2c; 2b is not started. The margin is narrow and depends on spare cores; the prefetch route costs more on mixed-length prose (Kaggle: 318–361 s against 146–148 s for one sorted batch), so 2c repeats criterion 4 on the integrated product and measures prose (`NOT_EVALUATED` now).

### 5.3 The same candidate in the product, on prose (ROADMAP 2c)

The adapter of 2a ran inside the application (`Detector` with the candidate as its name model, Kazakh scope, names and organizations, threshold 0.0) on a new load fixture: a TXT of 1,000 paragraphs of 1–20 sentences (Kazakh, Russian, English and mixed; every tenth paragraph repeated; 686,000 characters; `load_app.py --prose`). Receipt: [load-2c.json](ml/load-2c.json).

| Step | Result |
| --- | --- |
| First integrated run | Analysis 126.0 s vs 9.9 s for 1.2.0; RSS 1,093 vs 146 MB |
| Profile | Rules alone 2.6 s, spaCy 1.2.0 5.5 s on the same 860 in-scope paragraphs (159,811 tokens). The candidate needs 60.4 s even as one length-sorted batch (about 2,600 tokens/s at 4 threads; 8 threads no faster): compute-bound. In steps of 16 texts in document order it took 111.5 s, because each batch was padded to its longest window |
| Change kept for every transformer candidate (`evaluation/onnx_ner.py`) | Batches close before padding would exceed 10 % (`_batches`): steps of 16 now cost 60.8 s, the same as one sorted batch; results identical to single predictions. Peak RSS falls with the smaller batches |
| Resources, median of three interleaved with 1.2.0 | Prose analysis 70.5 s vs 9.86 s (**7.2×**, limit 2×); RSS +449 MB (limit 600); process CPU time 217 vs 12 s |

**Decision:** `QR-07` criterion 4 `FAIL` on mixed-length prose. The CSV fixture (1.88× in 2a) hid the cost because short cells are cheap and the rules dominate it; in prose the model reads every token. The budget of 2 × 9.9 s leaves the model about 16 s for 160,000 tokens: 4× less compute per token than 12 layers. The candidate is rejected before any test measurement; the test parts stay unseen and ROADMAP 2b opens.

### 5.4 Shallower encoder (ROADMAP 2b)

Plan fixed before the first measurement ([plan-2b.json](ml/plan-2b.json)); receipts in [ml/2b/](ml/2b/). The only way under the prose budget is less compute per token, so the same MIT-licensed MiniLM was cut to its first K layers and fine-tuned directly on the same 10,000-line corpus (no new data was admitted, §5.5).

| Step | Result |
| --- | --- |
| Screening, fixed recipe ([screen.json](ml/2b/screen.json)) | Development objective K = 4: 0.716, **K = 3: 0.666**, K = 2: 0.589 (12 layers: 0.776). KazNERD `PERSON` F1 91.7 / 85.3 / 73.8 % (12 layers 95.0 %) |
| K = 3: Optuna (16 trials), three seeds, export | Objective 0.710 (seeds 0.709–0.711); 85 MB artifact `4666cada`, export parity 99.4 %, 24,200 characters/s on one thread (5.8× the 12-layer model) |
| K = 3, development system, grid of the plan ([dev-grid.json](ml/2b/dev-grid.json)) | Every configuration fails on KazNERD `PERSON`: overlap F1 92.5 % against 95.7 % for 1.2.0 (limit −1 point), fully hidden 91.7 % against 95.0 % |
| Plan amendment, fixed before measuring it | The shallow model's organization output alone stayed within 5 points of the rules' precision at thresholds ≥ 0.7, so one more family was added: organizations from the shallow model beside the shipped spaCy name model (D-12 kept, as ROADMAP 2c allowed), same pass and choice rules |
| K = 3 beside spaCy ([dev-beside.json](ml/2b/dev-beside.json), [load](ml/2b/load-k3-beside.json)) | Development passes at 0.5–0.9 (choice 0.5); route parity identical on all 10,000 lines. Resources: prose **2.18×** (2.08× at 6 threads, 2.17× at 8), CSV 1.19× / 1.01×: criterion 4 `FAIL`. The model alone needs 15 s; the rest is contention for cores with spaCy and the rules |
| K = 2, the plan's next step: Optuna, seeds, export | Objective 0.667 (seeds 0.662–0.668); 78 MB artifact `7696db1d`, export parity 99.3 %, route parity identical on all 10,000 lines |
| K = 2 beside spaCy, development ([dev-beside-k2.json](ml/2b/dev-beside-k2.json)) | Thresholds 0.7–0.9 pass, choice **0.7**: KazNERD valid `ORGANIZATION` overlap precision 66.2 % (rules 69.7 %), F1 53.6 % (1.2.0: 12.3 %), fully hidden 39.1 % (6.5 %); `PERSON` unchanged |
| K = 2 beside spaCy, resources ([load](ml/2b/load-k2-beside.json)) | Prose **1.70×**, two prose documents at once 1.81×, CSV with Kazakh surnames 1.18×, without 1.01×; RSS ≤ +390 MB; model load 0.75 s; packages and model about +140 MB (onnxruntime 54 MB, tokenizers 8 MB): criterion 4 `PASS` |
| Frozen before testing ([frozen.json](ml/2b/frozen.json)), one test run (commit `9c7b738`, [test/](ml/2b/test/)) | KazNERD test `ORGANIZATION`: overlap F1 11.9 → **63.5 %** (paired bootstrap 95 % interval +43.0 to +59.7 points), fully hidden 7.1 → 42.6 %, exact F1 41.8 %; but overlap precision **75.7 %** against 90.0 % for the rules (−14.3 points, limit −5). `PERSON` and every other part unchanged |

**Decision:** `QR-07` criterion 2 `FAIL`; the candidate is rejected after its single test run and 1.2.0 detection stays. No candidate code remains in `src/`; the artifacts `4666cada` and `7696db1d`, the PyTorch checkpoints, and all Kaggle outputs are listed in [models.json](../../evaluation/models.json). KazNERD test was already `reported_before`; it has now been used to reject this candidate, and nothing was changed after the run. Two facts for whoever reopens the item: the rules' 90.0 % organization precision rests on about ten rule findings on this part (the bootstrap interval of the precision difference is −29.9 to +5.5 points), and the shallow model often draws organization boundaries too wide (exact F1 41.8 % against overlap 63.5 %), which hides neighbouring words.

### 5.5 Data search for Russian, English web text and Kazakh documents (ROADMAP 2d, 2e)

Searched on 2026-11-25 (Hugging Face, GitHub, ACL Anthology, OpenNER 1.0, Universal NER v2). No corpus could be admitted; each exclusion and its reason is in the [register](../../evaluation/datasets.json): SlavicNER (Russian BSNLP data, research use only, mentions without offsets), NEREL and its mirrors (no licence) and LLM-converted derivatives (`QR-02`), RuREBus (no licence, economic entity classes), Tweebank-NER (CC BY-NC-SA text), TweetNER7 (no terms), OpenNER 1.0 and Universal NER v2 (nothing new for kk, ru or English web text), a gated Kazakh extraction set (provenance not verifiable). No public Kazakh business text with human entity annotation exists; contractual documents would also have no compliant evaluation route, because `QR-13` puts evaluation on Kaggle and `SR-16` forbids uploading them. Russian learning data therefore stays FactRuEval-2016 alone, English web text BTC and WNUT-17, and Kazakh quality outside news stays `NOT_EVALUATED`.

### 5.6 ROADMAP 6: agreed data scale and Kazakh organizations

Plan fixed before any candidate measurement ([plan.json](ml/6/plan.json), one amendment before measuring); every computation on Kaggle (`QR-13`); receipts in [ml/6/](ml/6/).

| Step | Result |
| --- | --- |
| 6a Data | Search of 2026-11-26 (Hugging Face, GitHub, papers): nothing admissible; NEREL (no annotation licence, also per its paper), NEREL-BIO, MultiCoNER v1 (templates, machine translation, automatic labels) and GUM (all referring expressions, mostly NC/SA text) added to the register's exclusions. Audit, preparation and corpus audit at the register budget: training 21,100 lines (kk 10,000, **ru 1,100 of 10,000**: FactRuEval-2016 is the only admitted Russian learning set, en 10,000), development 6,429; 1,247 KazNERD and 6,567 TAB lines dropped for shingle overlap with test or repository text, 275 and 3,072 as normalized duplicates of test text, 1,035 repeated KazNERD copies, 14 + 32 lines with conflicting repeated annotation ([data-6a/](ml/6/data-6a/)) |
| Scaling (`QR-03`) | The shipped name model was trained on 89,815 KazNERD lines, 9× the default Kazakh quota, so Kazakh was scaled in controlled steps (`--training-budget`, 70/15/15 kept, ≤ 100,000): kk 30,000 and 50,000 (training 61,100, development 15,000; [prepare-6c/](ml/6/prepare-6c/)) |
| 6b Baselines (development, 15,000 samples) | KazNERD valid: rules `ORGANIZATION` precision 69.7 % on 66 findings, F1 12.5 %; shipped `PERSON` F1 95.4 %. Registered checkpoints unchanged (standalone, Kazakh scope, threshold 0.7): MiniLM-L12 `ORGANIZATION` F1 74.1 %, K=3 70.0 %, K=2 57.1 %; rejected earlier on resources or test precision, kept as baselines |
| 6c Reuse versus retraining (spaCy, recipe of 1.2.0) | Learning curve, seed 0, mean Kazakh F1 of both categories: kk 10,000 78.1 %, 30,000 83.4 %, 50,000 85.7 %. kk 50,000 from blank, Kazakh scope: `ORGANIZATION` F1 76.5 % (precision 83.3 %), `PERSON` 94.8 % (shipped 95.4 %, −0.6, within the −1 rule); scope `all` fails (UNER EWT `PERSON` precision 64.4 % against 90.0 %). Continued from the shipped model on the same corpus: `ORGANIZATION` 80.9 %, `PERSON` 95.2 %, but it inherits training on every part of KazNERD train, FactRuEval and BTC, so it has no unexposed Kazakh test part (not selectable). Seeds 1–2 of the 50,000 model: `PERSON` 92.5 / 95.0 %, `ORGANIZATION` 75.5 / 78.0 % (spread). Optuna not opened: the selected scale passed the development rule. The transformer family (F2) was not opened, as the plan required, because spaCy passed |
| Error analysis ([errors-6c/](ml/6/errors-6c/)) | Kazakh organizations: 90.7 % of development mentions whose surface occurs in training are found, **28.8 % of unseen ones**; false organizations mostly on no gold mention (50) or on places (18); boundaries mostly wider than gold (43). Russian and English text are not read by the Kazakh-scope model (identical to rules); with scope `all` the model confuses organizations and names in English (198 `PERSON` predictions on organizations) |
| 6d Composition and resources | Candidate `spacy-k50` frozen ([frozen.json](ml/6/frozen.json)): package `7cc5b442` identical to `model-best` on all 15,000 development texts (criterion 5); as a drop-in replacement it costs nothing (0.93–1.06×, [load-6.json](ml/6/load-6.json)) |
| 6e Test (once) | Tooling defect found in the first run ([test-6/](ml/6/test-6/)): `learning_texts` treated every sample of a split dataset as seen text, so the held_out shares of KazNERD train and BTC were empty for every system (also in the 2b run). Fixed with a test; the same frozen systems were re-scored ([test-6b/](ml/6/test-6b/)); parts already scored were identical. Candidate: `ORGANIZATION` passes everywhere (fresh KazNERD part F1 12.3 → 79.3 %, precision 85.4 % against rules 80.0 %; KazNERD test 12.8 → 75.5 %, precision 82.0 % against 87.0 %, −4.9 points, limit −5); `PERSON` on KazNERD test (paired samples) 93.7 % against 94.7 % for the shipped model: **−1.01 points, criterion 1 `FAIL`** |
| Route (criterion 3) | Only the passing category ships: names stay with `spacy-ner-v2`, organizations come from `spacy-k50` (D-12). The routed detector was scored once on the same parts to verify the integration ([test-6c/](ml/6/test-6c/), paired samples via `--exclude-seen-by`): KazNERD test `PERSON` identical to 1.2.1, `ORGANIZATION` identical to the candidate (F1 +56.9 to +68.7 points, precision −16.7 to +10.5 points, 95 % paired bootstrap; the rules' precision rests on 23 findings); every other part unchanged. Resources ([load-7.json](ml/6/load-7.json), medians of three interleaved runs against 1.2.1): prose 1.65×, two prose documents 1.52×, CSV with Kazakh surnames 1.16×, CSV 0.99×; RSS +10–32 MB; load 0.28 s; size +9.6 MB: criterion 4 `PASS`. Rules unchanged (`detection_snapshot.py --rules-only`, 20,948 scans, SHA-256 `ca6b875d…`) |

Test results of 1.3.0 (mixed mode, overlap match, Wilson 95 % intervals):

| Part | Category | Gold | Predicted | Precision | Recall | F1 | Fully hidden |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| KazNERD train held_out (fresh) | ORGANIZATION | 300 | 25 → 260 | 80.0 → 85.4 % (80.6–89.1) | 6.7 → 74.0 % (68.8–78.6) | 12.3 → 79.3 % | 6.0 → 72.3 % |
| KazNERD test (`reported_before`) | ORGANIZATION | 289 | 23 → 245 | 87.0 → 82.0 % (76.7–86.3) | 6.9 → 69.9 % (64.4–74.9) | 12.8 → 75.5 % | 7.3 → 68.2 % |
| KazNERD test (`reported_before`) | PERSON | 443 | 425 | 96.7 % | 92.8 % | 94.7 % (unchanged) | 92.1 % |

The shipped name model cannot be scored on the fresh KazNERD part (it was trained on it); every other admitted test part (TAB, UNER EWT, UNER PUD, WNUT-17, FactRuEval and BTC held_out) is identical to the rules. Out-of-domain Kazakh text (contracts, letters, forms) stays `NOT_EVALUATED`: no admissible data exists, and the error analysis shows that rare organization names are found far less often than those seen in news.

**Outcome per step.** 6a done (Russian shortfall 8,900 lines; no new corpus admissible); 6b done; 6c done (scaled to kk 50,000; reuse beats retraining on development but cannot be qualified); 6d done (single replacement frozen, then routed); 6e done (`ORGANIZATION` `PASS`, `PERSON` `FAIL`); 6f done (1.3.0, `detection.v7`). Not achievable with admissible data: Russian and English names and organizations (precision fails, no new learning data) and Kazakh business documents (no annotated public text).

## 6. Not evaluated

`KZ_IIN`, `KZ_BIN`, `DOCUMENT_NUMBER`, `RU_SNILS`, `IBAN_CODE`, `CREDIT_CARD`, `PHONE_NUMBER`, `EMAIL_ADDRESS`, postal addresses, and commercial terms were not evaluated on real data. No public licensed corpus with human annotation of these values exists, and real identifiers of people cannot be published. Checksum and structure validators are covered by unit tests; these prove correctness, not quality. The real NER sets label locations, not postal addresses, so `ADDRESS` is not comparable.

## 7. Load

| Scenario | Result |
| --- | --- |
| `LocalBatch` (removed in simplification refactoring), 100,000 CSV records, AppContainer worker, profile `financial_analysis` | 88.6 s; 1,129 records/s; 0 rejected, 0 unprocessed; peak RSS of the trusted process 237 MB. [Receipt](load-appcontainer-csv-100k.json) |
| Application, one CSV of 28,000 rows × 4 columns (112,004 cells), AppContainer | Analysis 45.5 s, protection with verification 23.0 s, restoration 18.0 s; the restored file is byte-equal to the original; RSS after the run 980 MB. Time grows linearly (3,000 and 12,000 rows in the [receipt](app-large-csv.json)) |
| Same document, version 1.1.0 against the previous commit on one host | Analysis 42.4–43.0 s → 34.8–35.4 s (−17 %); protection 21.6–22.0 s and restoration 15.9–16.2 s unchanged; first preview page 469 → 312 KB; findings identical. [Receipt](app-large-csv-1.1.json) |
| Same document, version 1.1.1 against the previous commit on one host | Analysis 36.4–38.2 s → 32.7–33.1 s; protection 22.0–22.2 s → 21.9–23.1 s and restoration 16.3–16.5 s → 16.5–18.1 s (run-to-run noise); RSS 983 MB; findings byte-identical. Measured to show that the fail-closed Presidio pattern pass adds no cost. [Receipt](app-large-csv-1.1.1.json) |
| Same document, version 1.2.0 against 1.1.1 (`6ee204e`) on one host, two fixtures | Surnames without Kazakh letters (model not run): analysis 33.0–33.4 s → 34.0–34.5 s, protection 22.1–22.4 s → 22.6–25.1 s, restoration unchanged; RSS 981 → 993 MB. Kazakh surnames (model reads all 28,000 name cells): analysis 32.8–32.9 s → 46.0–46.1 s (+40 %), protection and restoration unchanged, RSS 983 → 1,044 MB; before batched inference the same run took 105.7–131.3 s (measured hotspot). Restored files byte-equal. Model: 9.3 MB, verified and loaded in 0.12 s, +12 MB RSS. Installed size 305 → 314.4 MB; fresh install 41 s, upgrade 48–58 s. [Receipt](app-large-csv-1.2.0.json) |
| Version 1.2.1 against 1.2.0 (`089df64`) on one host: AppContainer worker start lock | Same CSV: analysis 33.61 → 33.74 s, protection 22.35 → 22.54 s, restoration 16.27 → 16.32 s (median of three, noise). Two prose documents analyzed at once (`--jobs 2 --prose --rows 300`): 1.2.0 failed 1 of 3 runs with `SANDBOX_UNAVAILABLE`, 1.2.1 completed 3 of 3 (4.75 s). Four workers started at the same moment, ten rounds: 26 of 40 failures before, 0 of 40 after. [Receipt](app-1.2.1.json) |
| Prose fixture (`--prose --rows 1000`: 1,000 mixed-length paragraphs, 686,000 characters), 1.2.0 | Analysis 9.86 s (median of three), RSS 145 MB; the transformer candidate took 70.5 s (§5.3) |

Load inputs are synthetic performance fixtures generated in memory. They measure time and resources only (class E4), not recognition quality.

The first restoration implementation read the Vault projection for every label and did not finish within 12 minutes. All labels are now resolved in one transaction.

A direct comparison with stage 13 (467 s on Docker) is not valid: the isolation profile and host load differ. The runs used a shared workstation with 16 logical CPUs and 16 GB RAM.

## 8. Format coverage (ROADMAP 4)

Version 1.4.0 adds Excel formulas, PDF graphics, and PowerPoint (`D-15`–`D-17` in [ARCHITECTURE §13](../ARCHITECTURE.md#13-decisions)). Format support is functional evidence (E2/E3 and installed use), not recognition quality; detection is unchanged (`detection.v7`).

| Check | Result |
| --- | --- |
| Files saved by Microsoft Excel, PowerPoint 2021 (fictional values; not committed): a workbook with shared strings, `CONCATENATE`, `&`, `IF`, `SUM`, a shared formula, a defined name, a hidden sheet referring to the first; a three-slide deck with a table, speaker notes, a hidden slide, a thumbnail; the deck exported to a tagged PDF with a ruled table | 1.3.0 refused both Office files (`FORMAT_INVALID`: Office's ZIP padding) and marked the PDF partial. 1.4.0: all three complete; protected, re-verified, restored (Office); no protected value, author, saved-from folder, thumbnail, `ActualText`, or earlier revision left in the copies. Excel and PowerPoint opened the protected and restored files without repair; Excel recalculated `A2&" ("&B2&")"` from the labels |
| Synthetic tests (`tests/test_documents.py`, `tests/test_product.py`) | Formula grammar (13 refused constructs: other workbooks, DDE, network, add-in and execution functions, escapes, data tables, unknown attributes), stored results removed and `fullCalcOnLoad`, literal-only writes, value outside a literal → `OUTPUT_UNSUPPORTED` then TXT; slides, notes, comments, masters, hidden slides and shapes, pictures, charts, links, thumbnails, malformed markup; rectangles, lines, graphics states, curves and diagonal lines, `ActualText` in content, text under a filled shape (hidden), structure tree removal, redaction boxes; Office ZIP padding accepted, other extra fields refused |
| Release gate | 384 passed, 0 failed, 0 skipped (Docker worker and AppContainer runtime) |

Load, medians of three interleaved runs, Docker worker, one host ([receipt](format-1.4.0.json)):

| Fixture | 1.3.0 | 1.4.0 |
| --- | --- | --- |
| CSV, 12,000 rows | Analysis 16.73 s, protection 12.33 s, restoration 11.99 s, RSS 520 MB | 17.18 s, 12.34 s, 11.35 s, 519 MB (no regression) |
| XLSX, 5,000 rows of shared strings | Protection refused (`OUTPUT_UNSUPPORTED`: column suggestion on shared strings) | 13.49 s, 11.60 s, 11.90 s, 467 MB; restored values equal |
| XLSX, 5,000 rows + 10,000 formulas with stored results | Not protectable (formulas) | 19.94 s, 14.01 s, 13.99 s, 612 MB |
| PPTX, 100 slides (text, table, notes) | Not accepted | 2.76 s, 3.82 s, 6.02 s, 187 MB |
| PDF, 30 pages with ruled tables | Partial (vector graphics) | 2.82 s, protection 6.51 s, 160 MB |

Installed size 323.8 MiB (1.3.0: 323.6 MiB); no new runtime dependency.

## 9. Document-wide name consistency (ROADMAP 7)

The [frozen development plan](ml/7/plan.json) compared `surface`, `parts`, and `inflect` with 1.4.0 (`off`) using both packaged models and rules alone. The [development reports](ml/7/dev-7/kaggle-receipt.json) contain six corpus parts for rules alone and four for the packaged system. Model exposure excludes FactRuEval and BTC from the packaged comparison. TAB and FactRuEval supply documents, scored as whole text samples. The other corpora supply sentences or posts. None of these evaluations exercises the segmentation of installed file workflows, such as tables, slides, and notes. Development results are selection evidence under `QR-03`. [Pinned Kaggle output hashes](ml/7/verified-kaggle-outputs.json) accompany the receipts.

| Development part and detector | Mode | Overlap precision | Overlap recall | Overlap F1 | Exact F1 | Fully protected |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| FactRuEval, rules alone, `PERSON` (359 gold) | `off` | 98.85% | 24.79% | 39.64% | 35.87% | 24.79% |
| Same | `parts` | 93.22% | 31.48% | 47.06% | 43.19% | 31.20% |
| Same | `inflect` | 89.23% | 32.87% | 48.04% | 43.35% | 32.03% |
| English EWT, packaged, `PERSON` (343 gold) | `off` | 90.00% | 5.25% | 9.92% | 8.26% | 4.66% |
| Same | `parts` or `inflect` | 75.00% | 5.25% | 9.81% | 8.72% | 4.96% |
| TAB, packaged, `PERSON` (1,212 gold) | `off` | 91.13% | 9.32% | 16.92% | 5.84% | 3.96% |
| Same | `parts` or `inflect` | 92.68% | 12.29% | 21.71% | 5.67% | 4.04% |

`parts` and `inflect` exceed the predeclared 2-point precision-loss limit. `surface` offers no fully protected gain on any part, and adds two false `ORGANIZATION` findings on KazNERD. The [development error analysis](ml/7/errors-7/kaggle-receipt.json) finds 24 same-category overlaps and 7 other-category overlaps among the added FactRuEval `PERSON` findings for `parts`. The original anchor's last word accounts for 22 of the 24 correct overlaps. The first word accounts for all 7 errors. On English EWT, just one of five additions overlaps a `PERSON`, and two of the errors already use the last word. These counts classify findings whose primary evidence is a repeat, separately from precision and exact-boundary accounting in the full report.

The [AppContainer load receipt](ml/7/load-off-inflect.json) records three interleaved rounds with four synthetic fixtures. `inflect` takes 0.976× the baseline analysis time on ordinary CSV, 1.023× on one prose document, 1.029× on two concurrent prose documents, and **1.107×** on CSV with Kazakh names, above the 1.10× limit. The largest increase in sampled RSS is 9 MB. All 24 runs completed with byte-equal restoration. The original runner did not record HEAD or dirty status per invocation, so these are screening measurements.

The additional [corpus search](../../evaluation/datasets.json) found no admission meeting the intended scope. E-NER has manual filing annotations under a noncommercial licence. BUSTER Gold has permissively licensed filing text with transaction-role labels rather than exhaustive names. FIRE and RURED have unresolved rights for parts of their original news text. MASC's NER layer originated with automated tags. The UK Government subset of re3d labels titles and indirect references alongside names. The formal identifiers in SPIA come from generated documents. No new corpus or model entered the experiment.

The [surname follow-up](ml/7/surname-plan.json) used the last word of a multiword Cyrillic `PERSON` anchor and omitted inferred case forms. It reproduced the `off` metrics and denominators of `dev-7`. On the 42 FactRuEval development documents (359 gold `PERSON` mentions), rules alone added 20 same-category overlaps and kept one false positive in total. Overlap precision rose from 98.85% to 99.07%, recall from 24.79% to 30.36%, overlap F1 from 39.64% to 46.48%, exact F1 from 35.87% to 42.49%, and full protection from 24.79% to 30.08%. Completely missed gold mentions fell from 270 to 250, with one partially covered mention after the change. On all four parts eligible for the packaged detector, every reported metric was identical to `off`. [Kaggle receipt](ml/7/surname-dev-7/kaggle-receipt.json).

**Decision.** `surface` was within the numeric development tolerances, but a tie with `off` on full protection and two extra false positives gave no reason to spend an independent test run. The narrowed `surname` mode improved only the rules-only diagnostic. No candidate proceeded to independent testing or release. Production retains the 1.4.0 detector with the same policies, models, and rules. Experimental code remains reproducible from the commits in the plans and Kaggle receipts. The result does not establish performance on unseen entities or recognition quality in installed document flows. A new document-wide trial needs independent licensed full documents whose human annotations cover repeated names across segments.
## 10. Real-data intake and qualification readiness

See [human annotation and admission](../developer/api.md#human-annotation-and-admission) for the executable workflow. The [register](../../evaluation/datasets.json) keeps public acquisition candidates and explicit exclusions. A candidate source remains outside the admitted dataset list until original-text rights, redistribution and privacy, human annotation rights, published digest and role are established.

The [Kaggle audit](ml/data-intake-20261126/data-audit.json) checked the exact 14 registered public inputs (19 parts and 134,332 samples before any budget or leakage exclusion). It confirmed that Russian training relies on FactRuEval (172 documents, 1,105 lines before preprocessing). The audit found 3,713 TAB training lines equal to test text and 6,567 sharing a shingle; KazNERD had 489 and 1,247, respectively. These counts can overlap and are not recognition metrics. [Kaggle receipt](ml/data-intake-20261126/audit-kaggle-receipt.json) and [environment](ml/data-intake-20261126/audit-environment.json).

The [prepared corpus audit](ml/data-intake-20261126/corpus-audit.json) confirmed 21,100 training lines (kk 10,000, ru 1,100 of 10,000, en 10,000) and 6,429 development lines (kk 3,057, ru 314, en 3,058). The [preparation counts](ml/data-intake-20261126/prepare-counts.json) record per-dataset filters and exclusions from the versioned job log. The audit and preparation operated on previously admitted data. No model training or fresh qualification was performed. [Kaggle receipt](ml/data-intake-20261126/prepare-kaggle-receipt.json) and [environment](ml/data-intake-20261126/prepare-environment.json).

| Language and category | Available experimental evidence | Domain or qualification gap |
| --- | --- | --- |
| Russian PERSON and ORGANIZATION | FactRuEval provides news/analytical learning data. UNER PUD gives sentence-level comparisons on news/Wikipedia. | Independent web, administrative and business documents are `NOT_EVALUATED`. Source-level rights and exhaustive annotation are needed. |
| English PERSON and ORGANIZATION | TAB legal and WNUT/BTC social data are available in their registered scopes. UNER EWT supplies web comparison data under share-alike terms. | Fresh document evidence for business/web prose and agency records is `NOT_EVALUATED`. Federal Register notices are a source candidate for agency-authored text only. |
| Kazakh PERSON and ORGANIZATION | KazNERD supplies TV-news evidence. | Administrative, diplomatic and business scopes are `NOT_EVALUATED`. Official administrative text can supply an annotation pilot after document-level clearance. |
| Natural mixed-language text | No release representing natural in-document language switching. | `NOT_EVALUATED`. Parallel versions of acts and legal authenticity do not establish naturally mixed original material. |
| Repeated PERSON across document segments | ROADMAP 7 development screening only. | `NOT_EVALUATED` independently. Needs separately held out full documents with exhaustive mention annotation and adjudicated identity links across segments. |
| Formal identifiers and contacts | Validator correctness is covered by E2 tests. A legal-entity registry is a candidate for corporate BIN in structured data only. | `NOT_EVALUATED` for QR-06. Needs representative real formal identifiers and lawful processing under [ROADMAP item 3](../ROADMAP.md). A corporate BIN or contact pilot cannot establish quality for private identifiers or free text. |

The [acquisition receipt](data-intake-20261126.json) pins three locally captured official source artifacts, including two language versions of the same act. No new gold cohort was admitted. Public source candidates still require content and privacy clearance for selected records, two independent human reviews and adjudication where needed. Contractual data remains ineligible for Kaggle under SR-16. The external profile remains `BLOCK`.

## 11. Russian corpus expansion

The [versioned receipt](ru-corpus-20261126.json) records **482 usable Russian training lines out of 10,000**. No new source met all admission conditions. The change from the earlier 1,100-line baseline is −618, and the remaining deficit is **9,518**.

| Stage | Earlier run | Corrected run |
| --- | ---: | ---: |
| Parsed FactRuEval documents in the pinned archive | 254 | 254 |
| FactRuEval official test documents assigned to training / development | 86 / 24 | 0 / 0 |
| FactRuEval Russian training lines before filtering | 1,105 | 485 |
| Russian training lines rejected or deduplicated after partitioning | 5 | 3 |
| Russian training / development lines after filtering | 1,100 / 314 | 482 / 105 |
| Kazakh / English training lines | 10,000 / 10,000 | 10,000 / 10,000 |
| Kazakh / English development lines | 3,057 / 3,058 | 3,162 / 3,162 |

The unchanged development budget redistributes unused Russian capacity under QR-03. The versioned audit shows 150 historical FactRuEval documents (132 original test and 18 former demo held-out), 1,000 Russian PUD test sentences, and zero new native Russian test documents. The Russian training subset has 547 PERSON and 568 ORGANIZATION labels after preprocessing. [Partition audit](ml/ru-corpus-20261126/partition-audit.json), [integrity and EDA](ml/ru-corpus-20261126/data-audit.json), [preparation receipt](ml/ru-corpus-20261126/prepare-receipt.json), and [prepared corpus audit](ml/ru-corpus-20261126/corpus-audit.json).

The two preparation runs produced identical SHA-256 values for all four corpus files. Training and development JSONL/DocBin files remain in the private Kaggle output of `privacyguard-ru-corpus-splits-20261126` version 1 under `corpus/`. The registered raw Russian artifacts and verified aggregate reports are in persistent storage (`datasets/raw/` and `experiments/ru-corpus-20261126/`); SR-16 limits downloads from Kaggle to aggregate receipts and packaged candidate artifacts. [Reproduction hashes](ml/ru-corpus-20261126/reproducibility.json), [Kaggle receipt](ml/ru-corpus-20261126/kaggle-receipt.json), and [environment and command](ml/ru-corpus-20261126/environment.json).

The [release paper (§4.2)](https://dialogue-conf.org/media/3430/starostinaetal.pdf) identifies an official FactRuEval-2016 demo/test division. Earlier PrivacyGuard preparations incorrectly split both directories together. The current loader preserves the old hash assignment for the eligible demo groups. Every group touching the official `testset`, and every formerly held-out demo group, has role `reported_before`. This retains a record for historical comparison and prevents those groups from entering learning. The two packaged model digests are marked contaminated for this corpus. Existing [model exposure records](../../evaluation/models.json) describe the historical preparation used to train or measure each model.

The [dataset register](../../evaluation/datasets.json) records the reviewed original releases and their disposition. The LORELEI language pack and Gareev corpus are closed or author-mediated. Official RuSentNE sentiment CSVs are not exhaustive name annotations. The Pushkin encyclopedia release uses automated annotation before human correction. Modern reviews and public legal acts can supply real contexts only after item-level clearance and fresh, exhaustive human annotation.

The MSU [Collection3 release](https://huggingface.co/datasets/RCC-MSU/collection3) reports 9,301 training rows, 2,153 validation rows and 1,922 test rows. Its licensing section gives no terms for source texts or annotation. These publisher counts are unverified for project use, and zero rows were admitted. Three public artifacts were captured locally for rights review and human annotation. They have zero gold labels and did not enter Kaggle or persistent dataset storage.

| Scope | Coverage gap |
| --- | --- |
| Native Russian news and analytical prose | The FactRuEval demo is the only Russian source with complete human labels. It supports PERSON and ORGANIZATION with a narrow news-domain distribution. Partial labels from WikiNER and RusLawOD were added in [§13](#13-deployable-russian-data-and-model-provenance). |
| Administrative, legal and official correspondence | Select complete official acts and correspondence with dates, initials, institutions, and ordinary negatives. Keep related acts and amendments in one source group. Clear original text and annotation rights before publication. |
| Historical letters | Original Russian letters offer inflected names, initials and repeated mentions. Use verified editions without protected editorial matter, and group by correspondence. The genre does not represent present-day business language. |
| Mixed language and modern reviews | Existing language and sentiment annotation does not cover name spans. Underlying rights and privacy remain open. Reserve naturally mixed documents under separate cohorts. |
| Independent native Russian evidence | UNER Russian PUD is a 1,000-sentence, professionally translated parallel benchmark, with human NER labels. It remains in its existing test role. The FactRuEval competition test is historical. Neither supplies fresh native Russian evidence for a new claim. [Original PUD provenance](https://universaldependencies.org/treebanks/ru_pud/) |

The [human annotation workflow](../developer/api.md#human-annotation-and-admission) requires complete documents, two independent reviews, and adjudication where needed. Select native texts, agreed rights and document/source groups before review. Keep a fresh reserve outside the learning parts. Output may enter the public register only after those checks.

## 12. Evidence-driven data policy

`QR-01`–`QR-04` now admit each release for its intended use: automatic, weak and distant labels and partial or unlabeled real text may train; development and test need complete human-verified labels; the fixed language quotas and the 100,000-row ceiling are retired in favour of optional per-run limits. Previously excluded releases carry a `current_review` in the [register](../../evaluation/datasets.json). WikiNER Russian WP3 was admitted as research-only partial training (`deployable_training: false`); [§13](#13-deployable-russian-data-and-model-provenance) resolved its deployment terms.

One Kaggle job prepared the register twice on the same source ([receipt](ml/open-data-20261126/kaggle-receipt.json), [environment](ml/open-data-20261126/environment.json)):

| Corpus | Training (kk / en / ru) | Development (kk / en / ru) | Auxiliary ru |
| --- | ---: | ---: | ---: |
| Deployment purpose ([receipt](ml/open-data-20261126/deployment-prepare-receipt.json)) | 73,819 / 24,677 / 482 | 11,026 / 5,294 / 105 | 0 (WikiNER excluded by scope: 203,287 sentences) |
| Research purpose ([receipt](ml/open-data-20261126/research-prepare-receipt.json), [audit](ml/open-data-20261126/corpus-audit.json)) | identical files | identical files | 199,433 |

Leakage control removed 11 WikiNER lines matching test, repository, development or supervised text; 3,843 repeated lines were dropped. With `--include-partial`, 79,844 auxiliary lines carry PERSON or ORGANIZATION spans and enter transformer training with unlabeled tokens masked ([pipeline entry](ml/open-data-20261126/pipeline-entry.json)). No model was trained or measured; recognition quality is unchanged and the new research corpus has no E1 evidence.

## 13. Deployable Russian data and model provenance

Question: can deployable Russian `PERSON` and `ORGANIZATION` learning data grow without new human annotation, and can research-only or unknown lineage be kept out of production? Baseline: [§12](#12-evidence-driven-data-policy) (482 deployable Russian training lines; WikiNER research-only). Changed variables: two rights decisions in the [register](../../evaluation/datasets.json), the RusLawOD adapter, and provenance records ([ARCHITECTURE D-19](../ARCHITECTURE.md#13-decisions)). Kaggle job `ru-provenance-20261126` at commit `c24edaa` (clean source): [receipt](ml/ru-provenance-20261126/kaggle-receipt.json), [environment](ml/ru-provenance-20261126/environment.json), [steps](ml/ru-provenance-20261126/steps.json).

**Rights.** WikiNER Russian WP3 (`wikiner-ru-wp3`) is now `deployable_training`: the Figshare annotation is CC BY 4.0, and the underlying Wikipedia text is CC BY-SA. A production model with WikiNER in its lineage must be licensed CC BY-SA 4.0 and carry both attributions. CC BY-SA 3.0 §4(b) permits that licence for adaptations. The model must also contain no training text. This satisfies the stricter reading of the open question of whether model weights adapt their training text. RusLawOD shard 11 (`ruslawod-11`, commit `2e7fab2a`) adds original federal acts from pravo.gov.ru. The acts are official documents excluded from copyright (Civil Code art. 1259(6)), and the publisher applies CC BY 4.0 to the corpus. Acts on awards, pardons, citizenship or honours are excluded before labeling (788 of 10,670), because they name private persons. `provenance.py check` enforces both datasets' `obligations`.

**Annotation.** RusLawOD carries distant labels from publisher metadata. The signer becomes `PERSON` where one of its written forms occurs. The issuing collegial body becomes `ORGANIZATION` in any grammatical case. The President's office is a post, so it is excluded. Of 9,827 acts with text that remain, 9,338 received 28,349 `ORGANIZATION` and 5,105 `PERSON` projections. Both sources stay `coverage: partial`, `training` only. Unlabeled tokens are missing, never negative: the transformer masks them and spaCy now reads `auxiliary.spacy` with missing values (`train_ner.py train --include-partial`). The [audit](ml/ru-provenance-20261126/data-audit.json) supports that choice. Unlabeled name-shaped strings occur in 47.7 % of labeled RusLawOD lines and 0.0 % of labeled WikiNER lines (21 of 203,287). No human checked these labels; their precision is `NOT_EVALUATED`.

| Russian learning data (deployment purpose, after preprocessing) | §12 | Now |
| --- | ---: | ---: |
| Complete human labels (FactRuEval demo, news): training lines | 482 | 482 |
| Partial labels with `PERSON`/`ORGANIZATION`, deployable: WikiNER (encyclopedia) | 0 (79,844 research-only) | 79,840 |
| Partial labels with `PERSON`/`ORGANIZATION`, deployable: RusLawOD (legislation) | — | 16,999 |
| **Deployable Russian learning lines** | **482** | **97,321** |
| Development lines (FactRuEval demo, human) | 105 | 105 |
| Fresh native-Russian held_out | 0 | 0 |

Category support in the [prepared corpus audit](ml/ru-provenance-20261126/corpus-audit.json): WikiNER 70,958 `PERSON` (42,057 distinct) and 36,554 `ORGANIZATION` (9,566 distinct); RusLawOD 21,676 `ORGANIZATION` but only 414 distinct surfaces (state bodies), and 76 `PERSON` (53 distinct signers; signature lines are near-identical and deduplicated). Russian development `PERSON` surfaces seen in partial training: 0.9 % (WikiNER), `ORGANIZATION` 8.7 %. Preprocessing ([receipt](ml/ru-provenance-20261126/prepare-receipt.json)): RusLawOD 363,141 repeated lines and 20,533 lines repeated with conflicting projections dropped, 20,297 lines overlapping development and 611 matching test or repository text excluded; WikiNER 3,879 repeated and 6 leaked lines dropped. Two preparations gave identical SHA-256 for all seven corpus files ([reproducibility](ml/ru-provenance-20261126/reproducibility.json)); the corpus record is [corpus-provenance.json](ml/ru-provenance-20261126/corpus-provenance.json). The supervised training and development files are byte-identical to §12 (SHA-256 `e3e04f52…` and `746af669…`); only the auxiliary corpus changed.

**Provenance on Kaggle.** A 300-step spaCy run on this corpus with partial labels was packaged outside the product. Its package record assesses deployable with the WikiNER and RusLawOD obligations ([record](ml/ru-provenance-20261126/spacy-smoke-package-provenance.json)). A run on the research-purpose copy was moved and renamed, then refused for `src/privacyguard/models/` ("research-only corpus"). The refusal held again after packaging the run elsewhere and repackaging that intermediate artifact. The product folder stayed untouched, and `provenance.py check` passed for the shipped models. The weekly Kaggle GPU quota was exhausted, so the transformer check ran on Kaggle CPU (job `ru-transformer-lineage-20261126`, [steps](ml/ru-transformer-lineage-20261126/steps.json)). MiniLM-L12@3 trained for one epoch on a small deployment corpus (`--training-budget kk=400 en=400 ru=200`). The checkpoint was renamed, then exported to fp32 and int8 (parity 100 % with PyTorch on all development lines, [export](ml/ru-transformer-lineage-20261126/export.json)) and fused. The int8 and fused artifacts assess deployable, with the base model's MIT notice as their only obligation ([int8](ml/ru-transformer-lineage-20261126/int8-show.json), [fused](ml/ru-transformer-lineage-20261126/fused-int8-provenance.json)). A run on a corpus changed after preparation exported normally, but its int8 artifact lists four changed corpus files and is not deployable ([record](ml/ru-transformer-lineage-20261126/changed-int8-show.json)). The same job found a reporting defect: an artifact without a record failed with a serialization error instead of a report. It was fixed with a test and re-checked on Kaggle ([job `ru-lineage-strip-20261126`](ml/ru-lineage-strip-20261126/steps.json)). These are pipeline checks, never scored ([models.json](../../evaluation/models.json) `spacy-provenance-smoke`, `minilm-k3-lineage-smoke`).

**FactRuEval exposure.** The nine models trained or selected on the historical mixed split now list `historical_exposure: factrueval-2016/reported_before`. Descendants inherit it through their parents, and `real_data.py` skips exposed test parts with `lineage.skipped_exposed_parts`. Without a known lineage, `real_data.py` reports `independent_qualification: false`.

**Limits.** Supervised Russian data is still 482 lines from one news source. No native-Russian development or test cohort with fresh human annotation exists, so Russian recognition quality stays `NOT_EVALUATED`. RusLawOD adds legal style and state-body names, not personal names or business text. Distant-label precision has no human estimate. No candidate was trained or measured.

## 14. Colab Russian NER development

Question: how do partial WikiNER and RusLawOD labels change Russian PERSON and ORGANIZATION recognition on the frozen FactRuEval development cohort? Use the four corpus arms and candidate settings in the [Colab plan](../../evaluation/colab_run.py). Compare the rules-only and shipped systems on the development parts eligible for each. The earlier MiniLM checkpoints used the historical FactRuEval partition and the lineage smoke used the corrected development part. Neither can provide an exposure-disjoint Russian checkpoint baseline on the available cohort. Evaluate transfer to other domains only when an eligible human-annotated development part exists.

The hosted Tesla T4 runtime was available with Python 3.13.16 and CUDA PyTorch 2.14.1+cu130. The research package imports, CUDA tensor operation, public model configuration revision checks, Optuna journal reload and a basic ONNX/int8 inference probe passed. The maintainer approved and transferred the scoped source bundle after automatic review requested payload-specific approval. The runtime verified source SHA-256 `5151a99440c7a1697806d68585adfc69b037bf877f8e7570fb59e7f26b6a0fb5` and commit `f4d3530`. The runbook preserves individual verified files in the existing PrivacyGuard storage subtree. [Colab runbook](../developer/api.md#ml-jobs-google-colab-qr-13).

Colab audited 16 registered releases in 341.6 s with 2,401,340 KiB peak child RSS. FactRuEval contributed 86 training and 18 development documents before preprocessing. The 105 raw development lines had no normalized match or 8-word shingle match to test text. WikiNER had 203,287 labeled lines and 21 with unlabeled name-shaped spans. RusLawOD contributed 9,338 partially labeled acts and had unlabeled name-shaped spans on 13,576 of 28,451 labeled lines (47.7%). These are coverage proxies. Neither figure measures human annotation precision. [Audit report](ml/colab-ru-ner-20261126/data-audit.json), [stage receipt](ml/colab-ru-ner-20261126/audit-stage.json).

Colab prepared and post-audited all four arms. The complete-label training JSONL and the development JSONL have identical hashes across the four arms (prefixes `b57cbb525c45` and `81586b79ebda`). Each has 482 complete-label Russian learning lines and 105 Russian development lines. The full arm retained 79,840 WikiNER and 16,999 RusLawOD lines with target labels, reproducing the 97,321 deployment-eligible Russian learning lines from §13. The single-source arms retained 79,844 WikiNER or 17,000 RusLawOD lines, respectively. [Stage receipt](ml/colab-ru-ner-20261126/prepare-stage.json), [full post-audit](ml/colab-ru-ner-20261126/corpus-audit-full.json).

On the 18 FactRuEval development documents, rules alone had 100% overlap precision for both categories. PERSON overlap F1 was 46.15%, with 30 of 100 mentions fully protected. ORGANIZATION overlap F1 was 7.77%, with 4 of 99 mentions fully protected. The shipped configuration's exposure excludes FactRuEval and BTC development. Its remaining development cohorts can support the planned comparison with new candidates. [Rules report](ml/colab-ru-ner-20261126/baselines-none.json), [shipped report](ml/colab-ru-ner-20261126/baselines-packaged.json).

The following MiniLM-L12@3 runs used seed 0, one epoch and the same complete-label training rows. These are model-level development results on the prepared lines (98 PERSON and 88 ORGANIZATION mentions). The integrated rules baseline uses whole documents with different gold support.

| Russian data | PERSON P / R / overlap F1 / fully protected (%) | ORGANIZATION P / R / overlap F1 / fully protected (%) |
| --- | --- | --- |
| FactRuEval | 59.64 / 94.90 / 73.25 / 86.73 | 40.49 / 68.18 / 50.81 / 38.64 |
| FactRuEval and WikiNER | 56.97 / 96.94 / 71.76 / 97.96 | 45.03 / 77.27 / 56.90 / 56.82 |
| FactRuEval and RusLawOD | 62.50 / 93.88 / 75.04 / 86.73 | 41.76 / 77.27 / 54.22 / 48.86 |
| All three | 56.79 / 95.92 / 71.34 / 100.00 | 41.33 / 77.27 / 53.85 / 56.82 |

Fully protected measures complete span containment by a prediction of any category. The three partial-label arms improved organization recall and full protection. The joint arm did not lead F1 in either category. CPU spaCy training overlapped the transformer screens. Treat their measured durations as experiment costs under that load. [FactRuEval](ml/colab-ru-ner-20261126/screen-fact.json), [WikiNER](ml/colab-ru-ner-20261126/screen-wiki.json), [RusLawOD](ml/colab-ru-ner-20261126/screen-law.json), [all three](ml/colab-ru-ner-20261126/screen-minilm3.json).

DistilBERT led the full-corpus transformer screen. On the same FactRuEval rows, PERSON overlap F1 was 86.10% and ORGANIZATION 72.68%. It took 619 s for the measured training epoch and peak allocated CUDA memory was 3,984,267,776 bytes. [DistilBERT screen](ml/colab-ru-ner-20261126/distilbert-screen.json).

The integrated spaCy model fully protected 88 of 100 PERSON mentions and 49 of 99 ORGANIZATION mentions. Overlap precision was 53.94% and 71.15%, respectively. On the prepared lines, 31 of 58 false PERSON findings overlapped an annotated organization or location. For ORGANIZATION, misses were 6 of 40 seen mentions and 36 of 48 unseen mentions, with another 10 category confusions. For PERSON, the surname-ending bins are surface heuristics. They describe misses by spelling rather than estimating grammatical-case accuracy. No legal-domain gold evaluation was available. [Integrated report](ml/colab-ru-ner-20261126/spacy-development.json), [error report](ml/colab-ru-ner-20261126/errors-spacy.json).

A development follow-up disabled the spaCy PERSON output and tested an uppercase filter on the remaining ORGANIZATION output. With that filter, organization precision rose from 71.15% to 73.47% and recall fell from 41.41% to 40.40%. Both variants had 100% PERSON precision on 28 predictions. The organization precision loss remained beyond the development screen threshold. [Organization only](ml/colab-ru-ner-20261126/spacy-organization.json), [uppercase filter](ml/colab-ru-ner-20261126/spacy-organization-uppercase.json).

The first two DistilBERT Optuna trials completed and their journals were verified in persistent storage. FactRuEval development macro overlap F1 was 76.12% in trial 0 and 79.11% in trial 1. Runtime was 1,884 s and 1,545 s respectively. The third trial was active at the last observation. The session disappeared before a terminal result or an additional journal snapshot could be verified. Its outcome is `UNKNOWN`. Two T4 allocation requests on 2026-11-27 returned HTTP 503. The saved study and the pinned notebook support recovery when a compatible runtime becomes available. [Study report](ml/colab-ru-ner-20261126/tune-interrupted-study.json), [chunk receipt](ml/colab-ru-ner-20261126/tune-interrupted-stage.json), [interruption receipt](ml/colab-ru-ner-20261126/runtime-interruption.json).

A replacement Colab CPU runtime restored all 11 verified snapshots from the frozen source bundle. Optuna 5.1.0 reopened the real journal and recovered two complete trials without changing its SHA-256. The managed Python 3.13.16 environment initially failed to parse RusLawOD because the CPU dependency subset lacked PyArrow. With `pyarrow==23.0.1`, the frozen prepare and audit commands reproduced all 24 corpus files and 12 reports and provenance records by SHA-256 in 1,892.5 s. The Colab research lock now pins PyArrow explicitly. The recovery exercised CPU corpus preparation only. [Failed attempt](ml/colab-ru-ner-20261126/cpu-recovery-attempt1.json), [verified recovery](ml/colab-ru-ner-20261126/cpu-recovery-verified.json).

A replacement Colab Tesla T4 runtime (Python 3.13.16, PyTorch 2.14.1+cu130, driver 580.82.07) restored all 11 snapshots from the pinned `f4d3530` bundle, recreated and SHA-256 verified all four corpora, and completed the remaining stages:

- **Optuna (6/6 trials):** trial 2 completed at 0.7829 (1,324 s), trial 3 at 0.7515 (2,366 s), trial 4 was pruned at 0.6213 (1,328 s, `lr=1.37e-4`), and trial 5 completed at 0.7635 (2,370 s). Trial 1 remained best at **0.7911** (`lr=3.09e-5`, `batch_size=16`, `epochs=2`, `warmup=0.0294`, `weight_decay=0.0092`, `dropout=0.0373`, `o_weight=0.5419`, peak CUDA 3.17 GB). [Completed study](ml/colab-ru-ner-20261126/tune-complete-study.json), [stage receipt](ml/colab-ru-ner-20261126/tune-complete-stage.json).
- **Three-seed confirmation:** with trial 1 settings on the full corpus, FactRuEval development macro overlap F1 was **0.7935** (`seed0`: PERSON 90.57%, ORGANIZATION 68.14%; 1,562 s), **0.7631** (`seed1`: PERSON 84.96%, ORGANIZATION 67.67%; 1,570 s), and **0.7505** (`seed2`: PERSON 86.49%, ORGANIZATION 63.60%; 1,559 s), giving a 3-seed spread of **0.0430** (4.30 points). [seed0](ml/colab-ru-ner-20261126/seed0-train.json), [seed1](ml/colab-ru-ner-20261126/seed1-train.json), [seed2](ml/colab-ru-ner-20261126/seed2-train.json).
- **ONNX export and parity (`seed0`):** `fp32` (542.0 MB, above the 250 MB `QR-07` size budget) achieved **100.0% parity** (16,425 / 16,425 rows, 3,017 chars/s on 1 CPU thread). Dynamic `int8` (138.1 MB, 4,399 chars/s on 1 CPU thread) achieved only **90.95% parity** (14,939 / 16,425 rows), below the 99% `QR-07` criterion 5 threshold. Both artifacts carry verified deployable provenance (`deployable: true`, WikiNER CC BY-SA 4.0 + RusLawOD CC BY 4.0 + DistilBERT Apache-2.0 obligations). [Export report](ml/colab-ru-ner-20261126/distilbert-export.json), [int8 provenance](ml/colab-ru-ner-20261126/distilbert-int8-provenance.json).
- **Integrated development evaluation (`int8`, `--ner-scope cyrillic`):** on FactRuEval (18 documents), `PERSON` reached 83.33% overlap precision, 100.00% recall, 90.91% overlap F1, and **99.00%** fully protected (99/100; rules-only 30/100); `ORGANIZATION` reached 61.96% overlap precision, 58.59% recall, 60.22% overlap F1, and **34.34%** fully protected (34/99; rules-only 4/99). English cohorts stayed identical to rules-only. On `kaznerd-valid`, `PERSON` (overlap F1 93.45%, full 85.43%) and `ORGANIZATION` (overlap F1 73.69%, full 58.76%) regressed against the shipped Kazakh spaCy models. [Integrated report](ml/colab-ru-ner-20261126/distilbert-development.json).
- **Development error analysis (`int8`):** on FactRuEval prepared lines, `PERSON` had **0 misses** (91 exact: 28 seen, 63 unseen; 7 boundary overlaps; 0 misses across all Russian surname endings) and 21 false positives (10 `ner` on `LOCATION`, 5 on `ORGANIZATION`, 5 on nothing, 1 `rules` on `LOCATION`). `ORGANIZATION` had 41 misses (16 seen, 25 unseen; 35 on lines ≥ 150 chars), 23 boundary overlaps (18 narrower), and 34 false positives (19 `ner` on `LOCATION`, 15 on nothing). Dynamic quantization narrowed boundaries on Kazakh (`97` PERSON, `79` ORGANIZATION) and partial-label training without `LOCATION` negatives drove Russian `LOCATION` false positives. [Error report](ml/colab-ru-ner-20261126/errors-distilbert.json).
- **Decision:** [development-selection.json](ml/colab-ru-ner-20261126/development-selection.json) selected **no candidate** (`selected_for_qualification: null`). Both `spacy/package` and `export/int8` failed the predeclared development screen (`export/int8` failed `runtime-parity`, Russian precision vs 100% rules-only, and Kazakh regression vs shipped spaCy). Production retains `spacy-ner-v2` and `spacy-k50` unchanged; all checkpoints and receipts are archived in persistent storage for future follow-ups (e.g., per-row embedding quantization, Cyrillic non-Kazakh routing alongside the shipped Kazakh models, and negative `LOCATION` supervision).

Independent Russian qualification remains `NOT_EVALUATED` and requires a new representative human-annotated held-out cohort.

## 15. Compact multilingual NER and independent qualification

Question: can fixing partial-label `LOCATION` stripping, balancing complete-label Russian supervision (`partial_weight=0.35`, `complete_ru_repeat=15`), adding `uner-en-ewt-train` (CC BY-SA 4.0, 11,445 clean English web sentences), applying WordPiece Latin+Cyrillic vocabulary pruning with per-row `int8` embeddings (keeping transformer layers in `fp32`), and routing `PERSON` on `non_kazakh` segments beside the shipped Kazakh spaCy models qualify a compact model under `QR-07`? Baseline: 1.4.0 (`spacy-ner-v2` + `spacy-k50`, Kazakh only) and rules-only (`none`). Compute: Kaggle CPU (`nurs2005`, weekly GPU quota 30/30 h exhausted) and Colab CPU (`pg-ml-cpu`; Colab T4 returned HTTP 503 on both accounts). Receipts: [ml/rubert-tiny2-20261127/](ml/rubert-tiny2-20261127/).

**Quantization and architecture findings.**
- Re-exporting `colab-ru-distilbert-seed0` with WordPiece Latin+Cyrillic pruning + per-row `int8` embeddings ([distilbert-per-row-export.json](ml/rubert-tiny2-20261127/distilbert-per-row-export.json)) solved parity (**90.95% → 99.77%**, 16,388/16,425 rows) and shrank the artifact (**542.0 → 237.9 MB**), passing `PERSON` precision on all 5 non-Kazakh dev cohorts at `t=0.98`, but exceeded the 250 MB installed growth budget (~300 MB with `onnxruntime` + `tokenizers`) and ran at only 1,490 chars/s on 1 CPU thread. Hybrid dynamic `int8` quantization on `MatMul`/`Gemm` shrank DistilBERT to 110.8 MB but collapsed parity to **65.65%**, confirming that transformer linear layers must remain `fp32`.
- Switching to 29.1M-parameter 3-layer encoders (`cointegrated/rubert-tiny2` and `sergeyzh/rubert-tiny-turbo`, MIT licence) resolved both size and CPU speed: **40.24 MB** (`int8-embeddings-per-row-latin-cyrillic`, ~102 MB installed growth with `onnxruntime` + `tokenizers`), **30,410 chars/s** on 1 CPU thread (20.4× faster than DistilBERT), **99.40% PyTorch parity** (16,326/16,425), and **100.00% inference-route parity** across 1, 2, 4, and 8 threads and `prefetch` ([parity](ml/rubert-tiny2-20261127/rubert-tiny2-v2-parity.json), 29.5 s for all 16,425 dev rows on 4 threads).
- A latent per-recognizer scope-caching defect in `src/privacyguard/detection.py` (`in_model_scope` reused across disjoint-scope recognizers) was fixed with a regression test (`test_disjoint_model_scopes_are_checked_per_recognizer`).

**Development selection.** `cointegrated/rubert-tiny2` on the v2 multilingual corpus ([train](ml/rubert-tiny2-20261127/rubert-tiny2-v2-train.json), dev objective 0.6755) beat `sergeyzh/rubert-tiny-turbo` (0.6673) and kept 99.40% global parity (the RU+EN-only ablation improved RU/EN F1 but dropped global 16,425-row parity to 93.83% on untrained Kazakh rows). Integrated with `scope="non_kazakh"`, `PERSON`, `t=0.98` beside packaged Kazakh spaCy ([dev](ml/rubert-tiny2-20261127/rubert-tiny2-v2-dev-non-kazakh-t098.json)), it passed **12/12** development checks with `deployable: true` (`factrueval-2016` PERSON P 100.00%, F1 85.71%, full 75.00% vs rules 30.00%; `tab-echr-dev` P 96.47%, F1 85.43%, full 74.75%; `uner-en-ewt-dev` P 89.19%, F1 53.77%; `btc-twitter` P 97.69%, F1 24.98%; `wnut17-dev` P 98.33%, F1 22.26%; `kaznerd-valid` 0 regression).

**Frozen held-out qualification (once).** Plan frozen before testing ([frozen.json](ml/rubert-tiny2-20261127/frozen.json)); scored once against `none` and `packaged` 1.4.0 ([candidate](ml/rubert-tiny2-20261127/test-candidate.json), [none](ml/rubert-tiny2-20261127/test-none.json), [packaged](ml/rubert-tiny2-20261127/test-packaged.json)), `independent_qualification: true`, `deployable: true`:

| Part | Language | Category | Rules P / F1 / Full (%) | Candidate P / F1 / Full (%) | `QR-07` Criterion 2 |
| --- | --- | --- | --- | --- | --- |
| `tab-echr-test` (`held_out`) | en | PERSON | 96.08 / 17.50 / 4.72 | **97.14 / 85.73 / 73.58** | `PASS` (+1.06 pts) |
| `uner-en-ewt-test` (`held_out`) | en | PERSON | 86.67 / 11.98 / 5.94 | **93.59 / 52.14 / 35.89** | `PASS` (+6.92 pts) |
| `btc-twitter/held_out` | en | PERSON | 88.57 / 5.41 / 2.52 | **92.86 / 24.53 / 13.68** | `PASS` (+4.29 pts) |
| `factrueval-2016/reported_before` | ru | PERSON | 99.46 / 40.76 / 25.83 | **97.50 / 83.09 / 72.54** | `PASS` (−1.96 pts) |
| `kaznerd-test` (`reported_before`) | kk | PERSON / ORG | 99.66 / 40.36; 89.66 / 13.45 | **95.82 / 94.77**; **85.05 / 77.75** | `PASS` (0 regression vs 1.4.0) |
| `uner-ru-pud-test` (`held_out`) | ru | PERSON | 100.00 (1/1) / 0.48 / 0.24 | 87.58 / 73.31 / 62.08 | **`FAIL` (−12.42 pts)** |
| `wnut17-test` (`held_out`) | en | PERSON | 100.00 (10/10) / 4.56 / 2.33 | 78.75 / 25.08 / 14.45 | **`FAIL` (−21.25 pts)** |

**Decision:** `QR-07` criterion 2 **`FAIL`** on `uner-ru-pud-test` and `wnut17-test` (where rules-only precision rests on 1 and 10 findings respectively). Per `QR-07`, the candidate is rejected and **production retains 1.4.0 (`spacy-ner-v2` and `spacy-k50`) unchanged**. The verified 40.24 MB ONNX artifact (`f0293d52…`) is archived in persistent storage (`models/checkpoints/rubert-tiny2-v2-int8-per-row-latin-cyrillic-f0293d52`).

## 16. Multilingual `e5-small@6` qualification and 1.5.0 release (`QR-07` PASS)

Question: can an expanded multilingual corpus, a 6-layer `intfloat/multilingual-e5-small@6` encoder with Optuna tuning, support-aware `QR-07` precision criteria, and clean social-media training data qualify a production Russian and English `PERSON` recognizer alongside the shipped Kazakh spaCy pipelines while passing every resource and parity gate (`QR-07` criteria 1–5)? Baseline: 1.4.0 (`spacy-ner-v2` + `spacy-k50`, `detection.v7`) and rules-only (`detection.v8`).

**v3 screening, Optuna, and rejection root cause (`e5-small-l6-v3-20261128`).**
- Four architectures were screened on Kaggle T4 GPU on the expanded v3 corpus (adding `wikigold-en`, `fewnerd`, `uner-en-pud`, and `ruslawod-10`). `intfloat/multilingual-e5-small@6` led the screen, was tuned with Optuna, and confirmed across 3 seeds, passing development screening ([v3 receipts](ml/v3-20261128/)).
- On independent held-out qualification ([v3 qualify](ml/v3-20261128/qualify/)), `e5-small-l6-v3-20261128` failed `QR-07` criterion 2 on `wnut17-test` `PERSON` (precision **39.82%** < 80% floor). Forensic inspection of the training corpus revealed the root cause: `btc-twitter/training` labeled **2,520 literal `"@"` punctuation tokens** and ~2,500 Twitter `@handles` as `PERSON`, directly contradicting `wnut17-train` (where 1,943/1,950 `@handles` are `O`; invisible on YouTube `wnut17-dev`, which contains zero `@` tokens).
- `e5-small-l6-v3-20261128` was recorded `status: "rejected"` in [models.json](../../evaluation/models.json). Per `QR-03`, `wnut17-test` and `uner-ru-pud-test` were reclassified as `reported_before`, and two fresh MIT human-annotated English `held_out` test sets (`crossner-politics-test`, `crossner-science-test`) were admitted in [datasets.json](../../evaluation/datasets.json).

**v4 clean corpus, 3-seed training, ONNX export, and runtime parity (`e5-small-l6-v4-20261128`).**
- Corpus preparation (`pg-prepare-v4-20261128`, [v4 corpus](ml/v4-20261128/corpus/)) excluded `btc-twitter` from training (`excl_scope=6,562`), yielding **75,482** complete training rows + partial Russian rows and **34,258** development rows with **0 leakage**. An alphabetic-character guard was added to BIO span decoding (`detection_ner.decode_window`).
- Three-seed GPU training (`pg-train-e5-l6-v4-20261128`, [train](ml/v4-20261128/e5-l6/train.json)) confirmed low variance: dev macro overlap F1 **`0.7485 / 0.7431 / 0.7507`** (spread **`0.0076`**), `PERSON` ECE **`0.019`**.
- ONNX export (`int8-embeddings-per-row-latin-cyrillic`, [export](ml/v4-20261128/e5-l6/export.json)): **101.39 MiB** (`model.onnx` 96.00 MiB, `tokenizer.json` 5.38 MiB; digest `0b662c14…`), **99.63% PyTorch FP32 parity** (`34,131 / 34,258` dev rows), `14,361 chars/s` on 1 CPU thread, and verified `deployable: true` provenance ([provenance](ml/v4-20261128/e5-l6/provenance-show.json)). Per-channel dynamic `MatMul` `QUInt8` / `QInt8` quantization was also tested (`pg-quant-e5-l6-v4-cpu-20261128`) and rejected (parity dropped to `92.81% / 91.68%` < 99% and 1-thread CPU speed slowed to `10,870 / 12,815 chars/s`).
- Inference-route parity ([parity](ml/v4-20261128/e5-l6/parity.json), [concurrent parity](ml/v4-20261128/parity-concurrent/parity.json)): **`34,258 / 34,258` (100.00%) identical** across `predict` (2 and 4 threads), `prefetch` (1, 4, and 8 threads), and concurrent single-session `prefetch_workers_4_threads_1` (`223.4 s` vs `315.4 s` single-worker).

**Frozen held-out qualification (`pg-qualify-e5-l6-v4-20261128`, 13/13 PASS).**
Plan frozen before testing ([frozen.json](ml/v4-20261128/frozen.json)) after development calibration ([dev](ml/v4-20261128/dev/)). Candidate `cand-p` (`PERSON`, `scope="non_kazakh"`, `t=0.80` beside packaged Kazakh spaCy) passed **`QR-07` criteria 1, 2, 3, and 5 on all 13/13 admitted test cohorts** ([qualify](ml/v4-20261128/qualify/)); candidate `cand-po` (`ORGANIZATION` `scope="latin"` `t=0.95`) failed criterion 2 on `wnut17-test` (`75.00% < 80%`) and `uner-en-pud-test` (`83.33% < 85%`), so non-Kazakh `ORGANIZATION` remains rules-only (`QR-07` criterion 3). Re-running `cand-p` with the deterministic bare-email/URL/numeric-unit cell guard (`pg-qualify-e5-l6-v4r-20261128`, [qualify-route](ml/v4-20261128/qualify-route/test-cand-p.json)) produced **0 metric diffs across all 13 test cohorts**.

| Part | Role | Language | Category | Rules P / F1 (%) | 1.5.0 `cand-p` P / F1 / Full (%) | `QR-07` |
| --- | --- | --- | --- | --- | --- | --- |
| `crossner-politics-test` | `held_out` | en | PERSON | 97.62 / 4.21 | **96.00 / 95.13 / 92.60** | `PASS` |
| `crossner-science-test` | `held_out` | en | PERSON | 100.00 / 0.87 | **95.46 / 94.22 / 90.07** | `PASS` |
| `tab-echr-test` | `held_out` | en | PERSON | 96.26 / 17.64 | **93.60 / 94.58 / 89.26** | `PASS` |
| `uner-en-ewt-test` | `held_out` | en | PERSON | 85.71 / 12.15 | **95.01 / 87.07 / 80.17** | `PASS` |
| `uner-en-pud-test` | `held_out` | en | PERSON | 100.00 (1/1) / 0.83 | **96.25 / 91.50 / 88.24** | `PASS` |
| `wikigold-en-test` | `held_out` | en | PERSON | 100.00 (2/2) / 0.43 | **95.28 / 91.67 / 88.45** | `PASS` |
| `fewnerd-test` (37,648 rows) | `held_out` | en | PERSON | 91.75 / 2.26 | **89.94 / 86.74 / 81.91** | `PASS` |
| `btc-twitter/held_out` | `held_out` | en | PERSON | 88.57 / 5.41 | **92.75 / 36.80 / 22.95** | `PASS` |
| `wnut17-test` | `reported_before` | en | PERSON | 100.00 (10/10) / 4.56 | **92.50 / 58.61 / 42.89** | `PASS` |
| `uner-ru-pud-test` | `reported_before` | ru | PERSON | 100.00 (1/1) / 0.48 | **90.23 / 88.56 / 84.30** | `PASS` |
| `factrueval-2016/reported_before` | `reported_before` | ru | PERSON | 99.46 / 40.76 | **95.77 / 93.83 / 91.61** | `PASS` |
| `kaznerd-test` | `reported_before` | kk | PERSON / ORG | 99.66 / 40.36; 89.66 / 13.45 | **95.92 / 94.81**; **85.05 / 77.75** | `PASS` (+0.19 / +0.10 vs 1.4.0) |
| `kaznerd-train/held_out` | `held_out` | kk | PERSON / ORG | 99.57 / 47.40; 83.33 / 11.71 | **98.96 / 99.23**; **86.44 / 78.46** | `PASS` |

**Commercial terms diagnostic (CUAD v1, `detection.v8`).**
On 510 CC BY 4.0 CUAD v1 contracts (2,651 commercial target clauses vs 5,402 non-target control paragraphs; [commercial-cuad-v2.json](ml/v3-20261128/commercial-cuad-v2.json)), deterministic `COMMERCIAL_AMOUNT` / `COMMERCIAL_TERMS` rules triggered on 37 target clauses (1.40% clause hit rate) and 6 control paragraphs (0.11% non-target trigger rate), confirming very low false-positive noise while illustrating that unannotated legal prose coverage remains rule-bounded (`NOT_EVALUATED` for span-level recall).

**1.5.0 resource and latency gate (`QR-07` criterion 4, E4, [load-1.5.0.json](load-1.5.0.json)).**
Three interleaved rounds (24 runs total) of `evaluation/load_app.py` comparing 1.4.0 (`31d92b1`) and 1.5.0 on the same Windows workstation (16 logical CPUs, Docker parser image `sha256:3e691598…`), synthetic fixtures (E4, never quality evidence):

| Fixture | 1.4.0 median analyze (s) | 1.5.0 median analyze (s) | Ratio (limit ≤ 2.0×) | RSS growth (limit ≤ 600 MB) | Max model load (limit ≤ 5 s) | `restored_equal` |
| --- | ---: | ---: | ---: | ---: | ---: | :---: |
| `(csv default)` (28k rows, 112,004 cells) | 37.45 | 69.88 | **1.866×** | +282 MB (996 → 1,278) | 0.87 s | `true` (6/6) |
| `--kazakh` (28k rows, 112,004 cells) | 60.08 | 71.06 | **1.183×** | +254 MB (1,068 → 1,322) | 0.87 s | `true` (6/6) |
| `--prose --rows 1000` | 18.00 | 19.03 | **1.057×** | +263 MB (157 → 420) | 0.87 s | `true` (6/6) |
| `--prose --rows 1000 --jobs 2` | 28.28 | 32.42 | **1.146×** | +261 MB (173 → 434) | 0.86 s | `true` (6/6) |

Installed runtime size: **484.5 MiB** (`+160.7 MiB` vs 1.4.0 `323.8 MiB`, within the `≤ 250 MB` limit). **Decision:** **`QR-07` PASS (criteria 1–5)**; `e5-small-l6-v4-20261128` (`0b662c14…`) is promoted to `status: "production"` in 1.5.0 under `CC BY-SA 4.0` with all eight lineage notices recorded in [models.json](../../evaluation/models.json) (`provenance.py check`: `PASS`).



## 17. PrivacyGuard v5 development diagnostics

The [versioned run manifest](ml/v5-20261129/kaggle-runs.json) records terminal Kaggle outcomes, verified output and source hashes, runtime commands, and persistent artifact locations. The v5 experiment closed with an independent quality failure for the selected English organization candidate. PrivacyGuard 1.6.1 retains its shipped detector.

- **Organization recognition:** the [development diagnostic](ml/v5-20261129/diag-v5.json) records noise from organization and initial rules and a development threshold sweep of the v4 model. The [v5 preparation receipt](ml/v5-20261129/prepare-receipt.json) and [corpus lineage](ml/v5-20261129/corpus-provenance.json) record leakage filtering against CrossNER AI and Literature. Complete training rows total 73,818 Kazakh, 152,911 English, and 482 Russian. The [post-preparation audit](ml/v5-20261129/corpus-audit.json) counted 34,258 development rows and 2,131,360 auxiliary rows. Only 155,867 auxiliary rows contained a usable PERSON or ORGANIZATION span. Russian development contains 105 complete rows and 88 ORGANIZATION mentions. CrossNER covers English Wikipedia domains. It cannot establish native Russian or Kazakh business performance. Use WNUT17 and English PUD only as historical checks for choices informed by their v4 rejection.
- **Existing checkpoint on development:** the [unchanged v4 ONNX weights](ml/v5-20261129/v4-checkpoint-dev.json), with PERSON at 0.80 and ORGANIZATION at 0.95 beside the Kazakh models and candidate rules, scored organization overlap precision/recall of 83.33%/39.39% on 18 FactRuEval development samples, 98.98%/29.49% on 127 TAB development samples, 86.67%/11.61% on 2,001 English EWT development samples, and 100%/1.37% on 1,009 WNUT17 development samples. Against the [packaged baseline](ml/v5-20261129/dev-packaged.json) using the same rules inventory, organization overlap F1 on the five common development cohorts was 76.73→76.90% (KazNERD), 0.71→45.44% (TAB), 8.51→20.47% (English EWT), 2.70→2.70% (WNUT17), and 10.36→26.49% (Few-NERD). PERSON overlap F1 changed by at most 0.02 points on those cohorts. The packaged baseline excluded FactRuEval and BTC Twitter under its lineage rules. The [rules-only development report](ml/v5-20261129/dev-none.json) has all seven parts. The first packaged run hit a Python import-shadow error. A targeted CLI regression and the exact-version retry passed. The high threshold keeps recall low on several parts. No test part was scored.
- **Packaged detector errors:** [the prepared-development analysis](ml/v5-20261129/errors-packaged.json) missed 84/88 Russian organization mentions, including 45/46 whose surfaces were unseen in the prepared learning pool. Of the 84 Russian misses, 75 were on lines of at least 150 characters. In English, 134 partial matches were narrower than the marked span. Of 83 false organization predictions, 10 overlapped locations, one overlapped a person name and 72 lacked a marked entity. For Kazakh, misses were 145/208 on unseen surfaces and 69/536 on seen surfaces. These errors describe the prepared development pool and cannot establish business-domain performance.
- **Commercial terms:** an intermediate `detection.v9` rules snapshot triggered on 340/2,651 selected CUAD clauses (12.83%, Wilson 95% CI 11.61–14.15%) and 44/5,402 control paragraphs (0.81%, 0.61–1.09%). The 1.5.0 diagnostic returned 37/2,651 and 6/5,402. The TF-IDF baseline reported 85.27% precision, 92.05% recall and 88.53% F1 on a contract-title split with 503 target clauses and 880 controls. That split has no near-duplicate contract-family check and the classifier predicts clause types. Controls have no exhaustive confidentiality labels. Neither diagnostic measures confidentiality, exact spans or protection of confidential values. [Aggregate results](ml/v5-20261129/eval-bc-v5.json).
- **Postal addresses:** the same receipt reports standalone string diagnostics on 2,000 selected rows per country. Exact whole-string hit rates were 3.80% (KZ), 2.55% (RU), 1.85% (US), 0.00% (GB), and 2.00% (CA). These rows include incomplete components and supply neither document negatives nor a human-verified PrivacyGuard target span. The sample is diagnostic and the source remains pending intake review.
- **Formal identifiers and Kazakh business:** general NER development sets and legal documents supply trigger counts, with no independent labels for those claims. Formal identifiers, postal-address detection in documents, commercial confidentiality, and non-news Kazakh entity quality remain `NOT_EVALUATED`.
- **GPU:** the first launcher failed before producing trials. Its corrected successor completed with exit code 0 on Kaggle T4. The Optuna time budget stopped the search after three of six trials. Model-level development macro overlap F1 was 79.67%, 79.07% and 78.51%. The journal, run log, metrics and source archive were verified against version 1. The tune command did not save model weights. The registered v4 PyTorch parent was recovered and verified for the [controlled comparison](ml/v5-20261129/comparison-plan.json). [Trial metrics](ml/v5-20261129/tune-original.json) · [Run manifest](ml/v5-20261129/kaggle-runs.json).
- The resume run preserved the original journal byte for byte as a prefix and closed the six-trial budget with four completed and two pruned trials. Trial 0 remained best. The continued arm reached model-level macro overlap F1 79.47%, 79.01% and 78.83% on seeds 0–2. Its predefined seed 0 export matched PyTorch on 34,132/34,258 development lines (99.63%) and used 101.40 MiB. On unfiltered model outputs, Russian FactRuEval organization overlap F1 rose from 68.99% to 76.37% (88 gold mentions). Across continued seeds it ranged from 70.38% to 76.37%. The isolated model scores, integrated baselines and per-cohort seed ranges are in the [controlled development receipt](ml/v5-20261129/controlled-development.json). [Completed trial metrics](ml/v5-20261129/tune-resumed.json).
- The continued seed 0 artifact at the anchor thresholds passed the measured analysis-time, memory and load-time limits. The maximum analysis ratio was 1.2184×, maximum observed peak RSS increase was 6 MB, and maximum model load was 1.78 s. All 24 synthetic CSV/TXT restoration checks matched byte for byte. The artifact replacement adds 7,136 bytes. Candidate installed size is `NOT_VERIFIED`. [Four-fixture AppContainer receipt](ml/v5-20261129/continued-load-appcontainer.json).
- The integrated continuation improved organization overlap F1 on all seven prepared development cohorts versus the shipped detector. On FactRuEval it rose from 8.70% (production) and 53.85% (unchanged v4 weights with organizations enabled) to 70.44% (continued v5). Fully protected rate was 4.55%, 37.50% and 54.55%, respectively (88 gold mentions). The candidate failed the development precision screen on FactRuEval `ORGANIZATION` (78.87% vs 85.00%), English EWT `ORGANIZATION` (83.75% vs 85.00%), WNUT17 `ORGANIZATION` (66.67% vs 80.00%), and BTC Twitter `PERSON` (91.30% vs the 95.00% support-adjusted requirement). The resulting configuration is rejected. Independent qualification is `NOT_EVALUATED`. [Integrated development results and errors](ml/v5-20261129/continued-screen.json).
- A private Colab T4 run measured the untouched v4 PyTorch checkpoint on the exact 34,258 v5 development lines, verified by SHA-256. Model-level macro overlap F1 was 74.85%. Colab used pinned PyTorch 2.14.1+cu130 and Kaggle training used 2.11.0+cu130. The receipt preserves the interrupted input transfer and the full-preparation SIGKILL. Recovery rebuilt only the development rows using the original release inputs and leakage rules. [Colab receipt](ml/v5-20261129/colab-parent-pytorch.json).
- From pretrained weights, the matched Kaggle seeds reached model-level macro overlap F1 of 79.74%, 79.28% and 79.19%. Both training arms used the same source archive, corpus, hyperparameters, accelerator and package versions. The fresh seed 0 export matched 34,151/34,258 PyTorch lines (99.69%). The full fresh replacement failed development. FactRuEval `PERSON` overlap F1 fell from 94.82% to 91.87%, and WNUT17 `ORGANIZATION` missed the strictly positive paired F1 lower bound. [Initialization comparison](ml/v5-20261129/initialization-comparison.json) · [Full detector results](ml/v5-20261129/pretrained-screen.json).
- The fresh v5 artifact at 0.90 on Latin-script organization text passed development beside the shipped `PERSON` and Kazakh recognizers. Its organization precision was 87.50% on English EWT and 85.71% on WNUT17. Under the same configuration the existing v4 weights reached 80.65% and 78.57%. The Russian and Kazakh development cohorts retained their production PERSON and ORGANIZATION metrics. [Calibration plan](ml/v5-20261129/calibration-plan.json) · [Integrated development screen](ml/v5-20261129/latin-organization-screen.json).
- The Latin organization configuration passed the measured AppContainer limits. Maximum analysis ratio 1.7828×, peak RSS growth 274 MB, model load 1.61 s, and 24/24 byte-identical restorations. The extra artifact is 106,318,672 bytes. Candidate installed size is `NOT_VERIFIED`. [Latin organization load receipt](ml/v5-20261129/latin-org-load-appcontainer.json).

The [same-host candidate load comparison](ml/v5-20261129/load-candidate.json) exercised 24 synthetic runs with the same model weights and Docker image. The largest candidate-to-baseline analysis-time ratio was 1.044× and the largest peak RSS growth was 2 MB. All 24 restoration checks matched. This measures the experimental rules and runtime with the shipped weights.

The [frozen independent assessment](ml/v5-20261129/qualification-plan.json) used two fresh English Wikipedia cohorts. The initial roles were `held_out`. The shared leakage controls removed one row per cohort. The full detector used exactly the same eligible rows for rules, production and candidate. [Exact spans, overlap, counts, coverage and paired intervals](ml/v5-20261129/independent-quality.json).

| Cohort | Scored rows / gold organizations | Production → v5 ORG overlap F1 | v5 ORG precision / recall | Production → v5 ORG fully protected | QR-07 quality |
| --- | ---: | ---: | ---: | ---: | --- |
| CrossNER AI | 430 / 167 | 18.37% → 71.96% | 84.13% / 62.87% | 10.78% → 60.48% | `FAIL`, 106/126 overlap-correct predictions below the 85.00% floor |
| CrossNER Literature | 415 / 110 | 14.88% → 58.68% | 85.96% / 44.55% | 5.45% → 41.82% | `PASS` on this cohort |

PERSON overlap F1 moved from 92.78% to 93.41% on CrossNER AI and stayed at 91.39% on Literature. The Latin English organization configuration is `FAIL` under criterion 2 across the two cohorts. The broad Russian and English PERSON replacements failed development, leaving their independent v5 status `NOT_EVALUATED`. Russian business and administrative organization quality remains `NOT_EVALUATED` pending a fresh native-Russian human-annotated cohort. The shipped Kazakh recognition routes retain their prior qualification. The candidate's installed size and installed application flows remain `NOT_VERIFIED` following rejection. Both independent cohorts are now `reported_before`, and the preserved weights and trial journal remain available for research.

## 18. Spreadsheet structure words and `detection.v10` (1.6.0)

**Defect.** `tests/test_product.py::test_appcontainer_full_protection` failed in the v5 Windows verification and at the 1.5.0 baseline: the Excel defined name «Итого» was marked `PERSON` by `ner-multi`, and the writer correctly refused to rename a defined name (`OUTPUT_UNSUPPORTED`). The earlier logic test hid the defect by keeping «Итого» readable.

**Cause.** Probes of the shipped ONNX model (product inference, no training) showed a systematic out-of-context failure, not a single value: on a one-word line it gave `PERSON` ≥ 0.80 to «Итого» 0.94, «Около» 0.90, «Выше» 0.95, «Там» 0.84, «Или» 0.81, «Сальдо» 0.96, «Акт» 0.87, «Пеня» 0.94, "Max" 0.96 and "Min" 0.95, as confidently as «Иванов» 0.95 or "John" 0.95. With neighbouring words the same tokens were not names («Итого к оплате», «Итого НДС», «Сальдо 100») while names stayed found («Итого Иванов» 0.96, «Ответственный: Иванов» 0.94). The model reads each line separately, so a one-word line inside a longer element behaves the same way. The `QR-07` cohorts are running text; structure words in spreadsheet cells were never part of the qualified scope.

**Rejected variant.** Dropping model mentions on every one-word line ([run receipt](ml/v5-20261129/kaggle-runs.json), `dev-v10-scope-rejected`) cut `uner-en-ewt-dev` `PERSON` exact recall from 84.84% to 71.43%: one-word lines in web text are mostly real names (e-mail signatures). It was not kept.

**Decision (`detection.v10`).**
- In structured elements (table cells, shared strings, sheet names, Excel defined names; `ingestion._structured`) a model finding on a line of fewer than two words is dropped (`Detector.scan(structured=True)`). Identifier parts count as words, so `Сапарова_Айгерим`, `John_Smith` and `JohnSmith` are still found, and a defined name holding a personal name still refuses the original format and offers verified TXT. Deterministic rules, column suggestions and manual marks are unchanged in these elements.
- Column suggestions recognise the headers «Фамилия», «Имя», «Ф.И.О.», «Тегі», "Surname", "First name" and "Last name", so one-word name columns stay offered for hiding as a whole.
- Separators `,`, `;` and `:` at the edge of a model mention are trimmed (the tokenizer tagged the comma in «Айгерим Сапарова,» as part of the name).

**Evidence.** [Development receipt](ml/v5-20261129/dev-v10.json) (Kaggle CPU, `pg-dev-v10b-20261129`, integrated packaged detector on all development parts): `PERSON` and `ORGANIZATION` predictions, exact and overlap precision/recall/F1 and fully protected rate are identical to the `detection.v9` [baseline](ml/v5-20261129/dev-packaged.json) on all five common parts (KazNERD 94.19/93.49% exact `PERSON` P/R, TAB 90.49/90.26%, UNER EWT 92.38/84.84%, WNUT17 87.76/44.26%, Few-NERD 89.10/83.18%). Running-text routing is unchanged, so the 1.5.0 `QR-07` test results are not re-measured and test cohorts were not exposed again. The structured-element rule is outside every admitted cohort: its effect on real spreadsheets is `NOT_EVALUATED` (no admitted annotated spreadsheet corpus). Camel-case identifiers without a separator are found only when the model scores them ≥ 0.80 ("JohnSmith" 0.95, «СапароваАйгерим» 0.81, "SaparovaAigerim" 0.62 missed).

**Verification.** Full suite with Docker `sha256:e9e52b89…` and a fresh AppContainer runtime installed by `installer/install.ps1`: 538 passed, 0 failed, 0 skipped. Installed 1.6.0 window: an Excel workbook with the defined name «Итого» protected in its original format, downloaded and restored («Восстановлено значений: 3»); a workbook with the defined name `Сапарова_Айгерим` refused with «Этот документ нельзя сохранить в исходном формате» and saved as verified TXT; pasted text kept the one-word signature "John" as a name, hid «Айгерим Сапарова» without the comma and restored all four values; 375 px without horizontal overflow, no console errors or CSP violations.

## 19. T1 corpus expansion after v5

V5 left 482 complete Russian training rows and 105 complete development rows. On that development set, the packaged detector missed 84 of 88 organization mentions, including 45 of 46 unseen surfaces. Of the 84 misses, 75 were on lines of at least 150 characters. The corpus change prioritizes original Russian long-form text, diversity of personal names and company names, and preservation of unknown labels for partial supervision. See [v5 development diagnostics](#17-privacyguard-v5-development-diagnostics).

| Release | Role and scope | Review |
| --- | --- | --- |
| RusLawOD shard 09 | Russian federal administrative and legal acts. Project known public signers and public bodies, plus quoted organization names following an explicit company legal form. | The [publisher's release](https://huggingface.co/datasets/irlspbru/RusLawOD/blob/2e7fab2ae7f637f79a98b1a86503a44116e9d129/README.md) covers corpus and metadata. The official-text basis and private-subject exclusions follow shards 10 and 11. A company mention in a federal act supplies business vocabulary in administrative prose. |
| OpenLit A001 V1 | Russian literary-reference paragraphs with model-initialized labels corrected and verified by specialists. Use PERSON and the LOCATION contrast class. | The [institute's Dataverse deposit](https://dataverse.pushdom.ru/dataset.xhtml?persistentId=doi:10.31860/openlit-2024.7-A001&version=1.0) applies CC0 to the deposited file with text. The [annotation paper](https://doi.org/10.3390/app15042072) describes the review. The guideline omits nested mentions and classifies some publications as organizations. The release supplies no stable article-family identifiers, so it is training-only with partial coverage. |
| CrossNER Music test | Reserved official English test split with human annotation. Maps musical artists to PERSON and named bands to ORGANIZATION alongside the generic labels. | The [authors' corpus](https://github.com/zliucr/CrossNER) and [paper](https://cdn.aaai.org/ojs/17587/17587-13-21081-1-2-20210518.pdf) document the annotation and mapping. The split is fresh for PrivacyGuard's v5 comparison lineage. The published sentence format supplies no complete article-family identifiers, and generic Wikipedia pretraining exposure is unknown. Any qualification claim is confined to the lineage-eligible, leakage-filtered subset and this domain. |

The prior Russian official test boundary and English v5 historical roles are preserved. No additional Russian or Kazakh gold cohort was admitted. The latest NEREL catalogue lists the Wikinews text licence, while the original tagged release still lacks a grant for the annotations and part of the source is described only as mainly Wikinews. The manually annotated Russian judicial thesis collection publishes its split design, but the repository states no dataset licence. RuREBus targets economic concepts rather than names. For English, the MASC release states that its automatic NER layer was manually validated, but exhaustive omission review for the intended PrivacyGuard scope was not established. BUSTER has valuable human company-role annotations in SEC filing excerpts under Apache-2.0, with narrower label semantics and official cross-validation folds. Treat it as a future partial company objective. Reused KazNERD and WikiANN provide no new Kazakh business evidence. [NEREL authors](https://github.com/nerel-ds/NEREL) · [Judicial thesis release](https://github.com/Bishop-Y/Bachelor_Thesis) · [RuREBus](https://github.com/dialogue-evaluation/RuREBus) · [MASC](https://anc.org/data/masc/) · [BUSTER](https://huggingface.co/datasets/expertai/BUSTER)

The [raw audit](ml/t1-corpus-20261130/data-audit.json) found 30,000 source records in RusLawOD 09. It kept 26,382 acts with labels after excluding 2,089 private-subject acts, 160 empty records and 1,369 acts without projections. It found 95,613 partial spans, including 2,590 explicit corporate-name projections. In 49.8% of its labeled lines, the audit found name-shaped strings outside annotated spans. The analogous OpenLit figure was 25.1%. These are proxies for unknown coverage. The audit also tracks document lengths, scripts, mixed-script words, Unicode, boundary defects, repetition and label conflicts. It found 7,242 lines over 160 words in the admitted acts. The pinned CrossNER Music file yielded 465 rows with no offset or repository-shingle exclusion in the raw integrity audit.

Preparation kept the official roles and used no language quotas. The positive auxiliary export omitted 6,519,152 lines without PERSON or ORGANIZATION labels. Across auxiliary parts it discarded 76,941 repeated copies and 7,498 instances of conflicting annotations, and enforced the test, repository, supervised and development overlap checks. Full and auxiliary outputs retain the original offsets. Unknown auxiliary tokens are masked by the two training loaders. The [initial post-preparation audit](ml/t1-corpus-20261130/before-flattening-audit.json) identified seven extra character spans in complete rows where the corresponding token range was already represented. The [initial preparation receipt](ml/t1-corpus-20261130/before-flattening-receipt.json) records the input corpus hashes.

| Language | Complete learning rows | Development rows | Partial learning rows with target labels |
| --- | ---: | ---: | ---: |
| Russian | 482 | 105 | 203,242 |
| English | 152,897 | 23,126 | 0 |
| Kazakh | 73,818 | 11,026 | 600 |
| Total | 227,197 | 34,257 | 203,842 |

Russian partial coverage grew from 155,269 usable rows in v5 to 203,242 (+30.9%). PERSON counts rose from 78,098 to 86,028, with 48,537 to 50,673 distinct normalized surfaces. ORGANIZATION counts rose from 122,588 to 181,619, with 15,507 to 16,610 distinct surfaces. The Russian partial distribution is 109,317 public-administration rows, 92,845 encyclopedia rows and 1,080 literary-reference rows. RusLawOD 09 contributes 46,508 rows with 58,685 ORGANIZATION and 35 PERSON spans. Its prepared median line is 354 characters and 1,375 lines exceed 160 words. OpenLit contributes 7,851 PERSON spans in 1,080 rows with 2,744 distinct person surfaces. The fully annotated Russian learning and development row counts are still 482 and 105, both in news. No native Russian business or financial corpus with complete human labels was admitted. Russian business and administrative recognition quality is `NOT_EVALUATED`.

The [final corpus audit](ml/t1-corpus-20261130/corpus-audit.json) found zero span integrity findings after removing seven redundant character spans in five complete rows. The correction kept the same token ranges, all document-bin hashes and all row counts. It removed three redundant FactRuEval ORGANIZATION spans and four TAB spans. Complete Russian training retains 547 PERSON and 565 ORGANIZATION spans. The final [preparation receipt](ml/t1-corpus-20261130/prepare-receipt.json) binds the repair to its input and hashes all output files. The [corpus provenance](ml/t1-corpus-20261130/corpus-provenance.json) lists each learning and development input.

In the [final validation](ml/t1-corpus-20261130/validation.json), the actual spaCy and transformer readers matched the receipt. The auxiliary spaCy documents contained 8,490,764 unknown tokens and zero confirmed negative tokens. Prepared rows had zero normalized or eight-word-shingle matches against the new CrossNER Music reserve and the repository text available to the audit. The [run manifest](ml/t1-corpus-20261130/kaggle-runs.json) pins the private CPU kernels, source bundles, launchers, dependencies, outputs and recovery locations. It preserves the first OpenLit parser failure. T1 stages 2–8 were executed. No checkpoint initialization, model training, tuning, scoring or product integration was part of this cycle.

## 20. Held-out Russian administrative and legal cohort

The question was whether real Russian business, administrative and legal documents with complete human PERSON and ORGANIZATION labels could form an independent benchmark. The 2026-12-01 catalogue review found no admissible existing release. Russian token-classification releases updated since the last review on the Hugging Face Hub are generated or machine-labelled PII sets. The court-decision mirror `TryDotAtwo/russian-legal-ner` still names no original authors or terms. GitHub still shows no licence for NEREL, RuNNE, SlavicNER, RuREBus, RuLegalNER and the judicial thesis collection. Their [register entries](../../evaluation/datasets.json) are unchanged.

The cohort therefore comes from the RusLawOD reserve that the register kept for this purpose. Shards 01–08 of the pinned release `2e7fab2a` hold 240,000 official federal acts. The publisher licenses the compilation under CC BY 4.0, and official acts are not objects of copyright (Civil Code art. 1259(6)). Each shard is pinned by SHA-256 in the `ruslawod-official-acts` candidate. No registered model or corpus has used these shards: model exposure lists only shards 10 and 11, and the T1 corpus adds shard 09.

`evaluation/heldout_cohort.py select` ran on Modal ([receipt](ml/ru-admin-heldout-20261201/selection-receipt.json), 588 s, 20 CPUs). It compared the reserve with the 70,670 acts of learning shards 09–11. Selection reads publisher metadata, headings and the corporate legal-form pattern only. No detector or model has read the reserve.

| Step | Acts |
| --- | ---: |
| Reserve acts | 240,000 |
| Excluded: no text | 1,113 |
| Excluded: private subject in heading (awards, pardons, citizenship, honours) | 17,409 |
| Excluded: act family shared with a learning shard (heading citations by date and number) | 1,659 |
| Excluded: shorter than 300 / longer than 20,000 characters | 1,081 / 23,682 |
| Excluded: normalized duplicate / at least half of the eight-word shingles in learning text | 3 / 89,854 |
| Eligible | 105,199 |
| Skipped during ranking: same reserve act family | 10 |

| Document family | Eligible population | Cohort documents | Characters | Median characters | Lines ≥ 150 characters |
| --- | ---: | ---: | ---: | ---: | ---: |
| `administrative-personnel` (appointments, dismissals, posts) | 9,324 | 30 | 91,862 | 1,268 | 113 |
| `administrative-collegial` (commissions, councils, committees) | 13,739 | 30 | 102,308 | 1,784 | 195 |
| `administrative-corporate` (acts naming companies with a legal form) | 739 | 30 | 274,379 | 8,329 | 498 |
| `legal-regulatory` (other regulations) | 81,397 | 30 | 147,728 | 3,071 | 266 |
| Total | 105,199 | 120 | 616,277 | 3,136 | 1,072 |

The 120 documents come from 120 act families, span 1991–2026 (36, 31, 31 and 22 documents in the 1990s, 2000s, 2010s and 2020s) and include 42 orders (распоряжения), 32 resolutions (постановления), 20 ministerial orders, 12 decrees, 8 court rulings (определения), 3 federal laws, 2 decisions and 1 instruction. Equal allocation gives each family enough support. Population counts permit weighted estimates. A further 240 ranked documents allow extension without reselection.

The local `inventory` step verified the shard hashes and wrote the `human_documents_v1` inventory (SHA-256 `ed8dfac9…`, 6,205 segments) with the original act texts. The annotation tool accepted it. The two review templates are blank and show no detector output. The inventory, texts, templates and the identifier list are in private persistent storage (`datasets/processed/ru-admin-heldout-20261201/`, `experiments/ru-admin-heldout-20261201/`). Git holds only counts and SHA-256 commitments.

Annotation status ([§21](#21-ai-assisted-annotation-of-the-russian-administrative-cohort) records the AI-assisted attempt): no independent human reviewers were available in this cycle. Completed reviews, adjudications, gold mentions and admitted documents are all zero. The cohort is not in the dataset list, and Russian administrative and legal PERSON and ORGANIZATION quality remains `NOT_EVALUATED`. No machine labels were produced as a substitute. Detector and models are unchanged.

Limitations of the selection:
- "Corporate" means official acts that name companies. Contracts, letters and company records are not represented.
- Acts over 20,000 characters (23,682) are excluded to bound review effort.
- Templated acts sharing at least half of their shingles with learning acts (89,854) are excluded to keep the cohort unseen, so templated acts are under-represented.
- Families are linked by heading citations. A document number written with a space (for example a Duma number with a suffix) may not link.
- Private persons named inside eligible acts (representatives, citizens mentioned in orders) remain in the private copy. Reviewers annotate them; committed records hold counts only.

Frozen evaluation plan (fixed before any label exists): assemble the release from two complete reviews and adjudication, publish it immutably, register it as `held_out`, then run `real_data.py --only <id> --language-mode mixed --per-sample` once with `--ner none` and once with the packaged 1.6.1 models on Modal, and `paired_bootstrap.py` over source groups. Report exact and overlap precision, recall, F1, fully protected rate with Wilson 95 % intervals per category and family. The results become 1.6.1 reference evidence. No threshold, rule or candidate decision may use them. v5 decisions remain closed.

## 21. AI-assisted annotation of the Russian administrative cohort

The question was whether the 120-document cohort of [§20](#20-held-out-russian-administrative-and-legal-cohort) and its 240 ranked extension documents could be labelled for PERSON and ORGANIZATION without human annotators, at a measured quality that admits them for training and research reference use. [`QR-15`](../QUALITY.md#qr-15-ai-assisted-annotation) defines the workflow, the evidence class R1 and the admission gate. The gate was fixed before any measurement: workflow overlap precision and recall of at least 85 % per category on every independent human part with at least 50 gold mentions.

**Workflow (D-23).** `evaluation/ai_annotation.py` holds the written guidelines (SHA-256 `26534c7e…`, identical in every run below), prompts, offset mapping, voting, adjudication, repetition and omission checks, boundary trimming and content-free disagreement classes. `evaluation/annotate_run.py` drives a stage on Modal (`evaluation/modal_annotate.py`) or Kaggle. Three or more independent extraction passes are accepted by majority on exact span and category. An adjudicator decides each non-majority cluster and each unlabeled repetition of an accepted surface. It then reviews every chunk for omissions, and an independent verifier must confirm each proposal. The adjudicator finally links PERSON mentions per document. Responses are cached privately, so an interrupted run resumes. Releases are validated by `annotation.release_rows` as `ai_documents_v1`. E2 tests cover the logic with a fixture backend (`tests/test_ai_annotation.py`).

**Runs on 2026-12-01 and 2026-12-02** ([receipts](ml/ru-admin-ai-annotation-20261201/)):

| Run | Provider | Result |
| --- | --- | --- |
| Smoke, four models (gpt-oss-120b, Mistral-Small-3.2-24B, Qwen3-235B-A22B FP8, Qwen3-32B) | Modal H100 | 4/4 models loaded and labelled the synthetic line (3 entities each) ([report](ml/ru-admin-ai-annotation-20261201/modal-smoke-report.json)) |
| Pilot, same four models, FactRuEval development (18 documents, 199 gold mentions) | Modal H100 | Whole workflow ran, 0 failed chunks: 163 majority spans, 79 adjudicated clusters, 11 repetitions, 6 omission proposals (2 confirmed) ([counts](ml/ru-admin-ai-annotation-20261201/modal-pilot-counts.json)). The scores were computed with a key defect, fixed in `7819c04`, and are not reported. |
| Further pilots | Modal | Not started: the workspace's monthly credit was exhausted ($28.72 metered; first attempts lost time to an incompatible transformers release, a too-small GPU for gpt-oss and H100 queues) |
| Selection reproduction | Kaggle CPU | `heldout_cohort.py select` reproduced the registered selection exactly except the script hash field ([receipt](ml/ru-admin-ai-annotation-20261201/kaggle-selection-receipt.json)) |
| Full stage: pilot, roles by rule, annotate (Mistral-Nemo-12B FP16, Qwen3-14B-AWQ, Qwen3-32B-AWQ) | Kaggle 2× T4 | Stopped at the 12-hour session limit. Both Qwen AWQ models returned no parsable response through the local vLLM server, so the ensemble degenerated to one model and its output is discarded. A separate in-process smoke on the same T4 pair answered correctly with Qwen3-14B-AWQ, so the fault is in the server path; server logs are now kept privately ([pilot](ml/ru-admin-ai-annotation-20261201/kaggle-pilot-report.json), [run log](ml/ru-admin-ai-annotation-20261201/kaggle-annotate-run.log)) |

The only scored measurement is Mistral-Nemo-12B alone against the FactRuEval training part's human labels. PERSON overlap precision was 97.07 % and recall 53.39 % (gold 560, 307 predictions). ORGANIZATION overlap precision was 53.20 % and recall 51.17 % (gold 598, 547 predictions). On the development part, precision and recall were 94.23 % and 49.00 % for PERSON (gold 100) and 35.54 % and 47.47 % for ORGANIZATION (gold 99). A single small model is far below the gate. It needed 5.4 hours on two T4 GPUs for the 1,080 chunks of the annotation stage, so the three-model workflow does not fit Kaggle's T4 sessions and weekly quota.

**Status.** No cohort or extension document has an admitted label. No AI-verified release exists, and nothing was registered as `training` or `reference`. Russian administrative PERSON and ORGANIZATION quality remains `NOT_EVALUATED`. Detector, models and external profile `BLOCK` are unchanged. The annotation models read the selected documents. No PrivacyGuard detector or model did, so the cohort remains eligible for a later human-reviewed `held_out` release ([`datasets.json`](../../evaluation/datasets.json) `heldout_cohort.exposure`).

**Ready to run.** The Modal profile has a smoke-tested ensemble of three families, with the 235B model as adjudicator and gpt-oss-120b as verifier (`annotate_run.ROLES["modal"]`). Its pilot on the FactRuEval training and development parts decides whether those roles stand, before the cohort is labelled. Given GPU budget, the workflow runs unattended: `modal run --detach evaluation/modal_annotate.py --job <job> --stage pilot`, then `--stage annotate`. The Modal workspace credit renews monthly.

Limitations:
- Annotation-model pretraining may include FactRuEval, Universal NER and RusLawOD, so measured annotator accuracy may be optimistic (`QR-15`).
- FactRuEval is news and its organization conventions (nested names, state bodies) differ from the flat guidelines, so exact-span scores understate agreement. Overlap scores are the gate.
- R1 results will never qualify a model or support a user-facing claim. E1 Russian administrative quality still needs complete human review.

## 22. Data leakage audit and remediation (2026-12-02)

A full-ecosystem data leakage audit and remediation ran across all 32 registered datasets, 38 model entries (plus 7 `base_models` and 7 `annotation_models`), 9 Optuna studies, 3 actual historical prepared corpora (`v4`, `k50`, `t1`), and the `ru-admin-heldout-20261201` Russian administrative reserve selection. Empirical lexical, near-duplicate, and GPU semantic checks ran on private Kaggle 2× Tesla T4 (`privacyguard-leakage-audit-20261202/1`, `2,550.2 s`, `exit_code: 0`, `intfloat/multilingual-e5-small@614241f6…`, 560,780 unique strings embedded; [audit receipt](ml/leakage-audit-20261202/leakage-audit.json) · [environment](ml/leakage-audit-20261202/environment.json) · [Kaggle receipt](ml/leakage-audit-20261202/kaggle-receipt.json)).

### Empirical findings

1. **Confirmed evaluation bug (`--ner-beside-packaged`):** `evaluation/real_data.py` previously dropped composed packaged Kazakh model digests (`spacy-ner-v2`, `spacy-k50`) and their lineage exposure whenever `--ner-beside-packaged` was passed. In `v4-20261128/qualify/test-cand-p.json` (and `qualify-route/test-cand-p.json`, `v3`, and `rubert-tiny2`), this caused `spacy-ner-v2` to be scored on its own training data (`kaznerd-train/held_out`, producing an invalid `99.23%` PERSON F1) and left 35 extra memorized sentences in `kaznerd-test` (`n=10,989` vs paired `n=10,954`), creating the spurious `+0.19` gain (`94.81%` vs `94.62%`) even though `ner-multi` never runs on Kazakh text. Historical JSON receipts are preserved untouched (`QR-11`); those Kazakh claims are explicitly invalidated in [`models.json`](../../evaluation/models.json) and [STATE.md](../STATE.md).
2. **Historical production corpora (`v4`, `k50`, `t1`):**
   - `pg-prepare-v4-20261128` (`e5-small-l6-v4-20261128`, `ner-multi`): **0** exact, **0** normalized, **0** line-normalized, and **0** 8-word shingle matches against all 13 evaluated cohorts (0 lexical and 0 semantic ≥ 0.94 overlaps on `crossner-politics-test` and `crossner-science-test`). Only 6 substantive 8-word shingle overlaps exist against CrossNER sets admitted *after* `v4` (`crossner-ai`: 1, `crossner-literature`: 1, `crossner-music`: 3 train + 1 dev). Near-duplicates below 8-shingle (mostly ECHR templates: 607 `tab-echr-train` containment lines, 505 classified as boilerplate vs 171 semantic ≥ 0.94; 26 `fewnerd-train`; 7 `uner-en-ewt-train`) did not require precautionary retraining; `ner-multi` weights remain valid within non-Kazakh `PERSON` scope with `ancestry_status: unverifiable_external_pretraining`.
   - `prepare-6c/corpus-k50000` (`spacy-k50`, `ner-org`): **0** exact/normalized/8-shingle overlaps on Kazakh test sets; 608 train + 202 dev line matches on `factrueval-2016/reported_before` (already recorded in `historical_exposure`, outside Kazakh `ORGANIZATION` scope). Both `spacy-ner-v2` and `spacy-k50` remain valid (`verified_independent_from_scratch`).
   - `t1-corpus-flat-20261130`: **0** exact/normalized/8-shingle matches across all 32 datasets, but 2,433 lexical near-duplicates in training, 137 in development, and 298 internal train-vs-dev near-duplicates. Stale pre-audit corpora are now automatically blocked by `provenance.require_corpus_integrity` until regenerated.
3. **Cross-dataset source families and annotation conflicts:** English Wikipedia datasets (`fewnerd-*`, `wikigold-en-test`, all 5 `crossner-*-test`) share `source_family: en-wikipedia`; raw `fewnerd-train` has 3,769 exact matches with `fewnerd-test` (1,367 with conflicting gold labels), 21 with `wikigold-en-test`, and 16 substantive 8-word shingles with `crossner-music-test`. GPU semantic audit confirmed 139 cross-lingual parallel translation pairs (`cos >= 0.92`) between `uner-en-pud-test` and `uner-ru-pud-test` (`source_family: ud-pud-parallel`).
4. **Evaluation feedback exposure:** Eight cohorts previously marked `held_out` despite repeated test scoring (`tab-echr-test` 32×, `uner-en-ewt-test` 32×, `wikigold-en-test` 9×, `fewnerd-test` 9×, `crossner-politics-test` 5×, `crossner-science-test` 5×, `btc-twitter/reported_before` 16×, `kaznerd-train/reported_before` 16×) were reclassified to `reported_before` in [`datasets.json`](../../evaluation/datasets.json) while preserving identical split hash buckets. Only `crossner-music-test` (465 English Wikipedia rows; public, not a Blind Test) remains an unexposed public `held_out` cohort.
5. **RusLawOD `ru-admin-heldout-20261201` cohort:** Auditing all 120 selected cohort acts (and 240 extension acts) against all 70,670 learning acts (shards 09–11) uncovered **9 / 120** cohort acts (and 24 / 240 extension acts) whose headings cite learning acts using Russian textual month names (`от 15 мая 2020 г. № …`), missed by the numeric-only regex; **49 / 120** have ≥ 20% substantive (DF ≤ 10) 8-word shingle overlap (4 ≥ 35%, max 46.04%), and **15 / 120** have document cosine ≥ 0.97 (max 0.9946). The cohort has 0 human labels, lives in dev-accessible persistent storage, and was read by `mistral-nemo-12b` on Kaggle: it is **not** an Independent Blind Test and MUST be reselected with hardened `evaluation/heldout_cohort.py` before human annotation.
6. **Optimization and preprocessing isolation:** All 9 historical Optuna studies (`docs/quality/**/*tune*.json`) consumed only development datasets (0 test datasets). Direct entry-point bypasses (unverified corpora in `screen`/`tune`/`export`/`parity`/`run_v5_gpu.py`, Optuna study resume without corpus/config fingerprint, CUAD order-dependent control cap and exact-title split) were remediated.

### Enforceable safeguards and remaining external dependency

- Implemented fail-closed controls across `evaluation/provenance.py`, `real_data.py`, `train_ner.py`, `train_transformer.py`, `heldout_cohort.py`, `run_v5_gpu.py`, `eval_bc_v5.py`, and `data_audit.py` (D-24, `QR-04`, `QR-14`).
- Implemented the Independent Blind Test boundary (`--blind-submit`, `--blind-evaluate`, `provenance.py blind-verify`), enforcing external custody outside the repository and `PRIVACYGUARD_STORAGE_ROOT`, real human-verified `human_documents_v1` data, frozen acceptance criteria, single-use/cohort-retirement attempt quotas, and zero item-level leakage.
- **Unresolved external dependency:** provisioning an actual external-custody storage boundary inaccessible to development credentials/agents and completing two-reviewer independent human annotation of real KZ/RU/EN documents for the Blind Test requires maintainer action outside autonomous execution.

## 23. detection.v11 and cohort reselection (2026-12-02)

### Russian administrative cohort reselection

`evaluation/heldout_cohort.py` (hardened in §22) reselected the RusLawOD reserve on private Kaggle CPU (`privacyguard-ru-admin-reselect-20261202/1`, 1,116.9 s, `exit_code: 0`; [selection](ml/ru-admin-reselect-20261202/selection.json) · [Kaggle receipt](ml/ru-admin-reselect-20261202/kaggle-receipt.json) · [environment](ml/ru-admin-reselect-20261202/environment.json)). From 240,000 reserve acts (shards 01–08) and 70,670 learning acts (shards 09–11), 50,795 were eligible; 50,096 were excluded for citing a learning act in their body, 20,539 for a shared family, 70,982 as near duplicates and 22,365 as substantive near duplicates of learning text, and 17,409 as acts about private subjects. The cohort is 120 documents, 30 in each family (`administrative-collegial`, `administrative-corporate`, `administrative-personnel`, `legal-regulatory`; 479,526 characters, 6,323 segments), with 240 extension documents. The source archive was built from `b573ddf` with uncommitted `src/` edits (`src_modified: true`); `heldout_cohort.py` itself was committed.

The selection has **0 labels**. It lives in dev-accessible storage, so it is not an Independent Blind Test (`QR-04`). It can become an R1 reference after `QR-15` annotation, or E1 evidence after two-reviewer human annotation.

### Kaggle runner defects

- The pinned `kurumikz/kazakhstan_legal_corpus` object (811,879,589 bytes, SHA-256 `63c6b8c6…`, matching the Hub ETag) ends without a gzip end-of-stream marker, which stopped `v6-prepare-20261202/1` and `v6-baseline-20261202/1`. `real_data._gzip_lines` keeps complete lines and records `truncated_stream` in the parse counts.
- Jobs share one Kaggle source dataset. Concurrent pushes, and a local last-upload marker that skipped uploads, let a kernel mount another job's archive (`v6-after-20261202/1` stopped with "source archive with the expected SHA-256 is not mounted yet"). `kaggle_run.py` now always publishes a new version and bounds every CLI call; jobs are pushed one at a time.

### Before/after measurement of detection.v11

The same `evaluation/eval_deterministic.py` (rules only, real human-annotated public cohorts) ran on `detection.v10` (`b573ddf` plus the kz-legal parser fix; `privacyguard-v6-before-20261202/1`) and on `detection.v11` (`c78ebf3` source with the runner fix of `c4a93d6`; `privacyguard-v6-after-20261202/2`). [v10](ml/v6-20261202/deterministic-v10.json) · [v11](ml/v6-20261202/deterministic-v11.json) · [before receipt](ml/v6-20261202/before-kaggle-receipt.json) · [after push record](ml/v6-20261202/after-pushed-v2.json) · environments ([before](ml/v6-20261202/before-environment.json), [after](ml/v6-20261202/after-environment.json)).

| Suite (gold mentions, documents with gold) | Detector categories | v10 overlap recall | v11 overlap recall | Zero-leakage documents |
| --- | --- | ---: | ---: | ---: |
| KazNERD test `CONTACT` (20, 18) | phone, e-mail, address | 0.00% (2 predicted, 0 correct) | 0.00% (same) | 0 / 18 both |
| KazNERD test `MONEY` (441, 421) | commercial amount | 0.00% (2 predicted, 0 correct) | 0.00% (same) | 0 / 421 both |
| TAB ECHR test `CODE` (336, 127) | document number | 0.00% (0 predicted) | 0.00% (same) | 0 / 127 both |

These suites are diagnostics with mismatched category definitions: KazNERD `CONTACT` is mostly web handles and URLs, `MONEY` covers any money mention while `COMMERCIAL_AMOUNT` needs a commercial context, and ECHR application numbers are not a `DOCUMENT_NUMBER` format. They show no regression and no measurable change. Recognition of formal identifiers, including the new Russian requisites, stays `NOT_EVALUATED`. No admitted real corpus annotates IIN, BIN, INN, OGRN, accounts or phones (ROADMAP 3).

Both jobs were then killed for exceeding Kaggle CPU memory (`exit_code: 137`, 1,774 s and 1,766 s) in the next step, `real_data.py --split test` on E-NER. That step first collects every learning text for the leakage filter, and the two kz-legal parts expand into an unbounded set of paragraphs. The E-NER and development comparisons, and the effect of D-25 on real documents, were therefore not measured.

### v6 corpus preparation

`train_ner.py prepare` with 15 training registrations, including both kz-legal parts, completed on private Kaggle CPU (`privacyguard-v6-prepare-20261202/2`, `c78ebf3`, 3,470.6 s, `exit_code: 0`; [prepare receipt](ml/v6-20261202/prepare-receipt.json) · [provenance](ml/v6-20261202/prepare-provenance.json) · [corpus audit](ml/v6-20261202/corpus-audit.json) · [environment](ml/v6-20261202/prepare-environment.json) · [push record](ml/v6-20261202/prepare-pushed-v2.json)). It produced 218,198 training, 34,118 development and 3,552,288 positive-only auxiliary samples under all nine leakage checks against 17 protected cohorts (protected fingerprint `5c03d436…`). The kz-legal stream gave 82,743 records before its truncation. The Kazakh part contributed 38,073 auxiliary samples (42,414 organization mentions), and the Russian part 101,296 (113,268). Distant labels are partial, so these samples enter only the positive-only auxiliary role and never become negatives. The prepared corpus stays in the Kaggle job output. No model was trained on it in this cycle.

### Open

- Resolved in [§24](#24-streamed-leakage-scan-and-v6-measurements-2026-12-02): the evaluation leakage index (`NearDuplicateIndex`, one Python set per 8-word shingle across every learning text) did not fit Kaggle CPU memory at the current registry scale.
- The reselected cohort needs `QR-15` annotation (R1) or two-reviewer human annotation (E1).

## 24. Streamed leakage scan and v6 measurements (2026-12-02)

### Leakage scan at registry scale (D-26)

`real_data.ContaminationScan` replaces the per-learning-text index. It indexes only the evaluated cohorts and streams every training, development and model-exposed part through the same checks once: exact, normalized, line-normalized, substantive and boilerplate 8-word shingles, lexical and short near duplicates, with unchanged thresholds. Each source records its SHA-256, text count, parse counts and time. An interrupted or failed source leaves the scan incomplete, and an incomplete scan stops the evaluation without a result. Decisions are written atomically to `contamination-<fingerprint>.json`. The fingerprint binds the scan version, thresholds, the code of `real_data.py` and `annotation.py`, every source digest and every evaluated sample key, so a stale receipt is never reused. Tests in `tests/test_provenance.py` check that the scan finds the same matches as the previous index on controlled cases, finds a near duplicate behind boilerplate, fails closed and refuses a stale receipt.

On private Kaggle CPU (`privacyguard-v6-ba-test-20261202/2`, [receipt](ml/v6-20261202/v11-before-after/kaggle-receipt.json)) the full test scan checked 69,643 evaluated samples against 767,980 learning texts from 21 sources, including both kz-legal parts, in **950.9 s with 4,177.8 MiB peak RSS**. The same receipt was reused by the three later runs of that job. The previous index was killed at the Kaggle memory limit (`exit_code: 137`, [§23](#23-detectionv11-and-cohort-reselection-2026-12-02)). Matches: 5,849 exact, 149 normalized, 148 line-normalized, 1,210 substantive shingle, 1 boilerplate shingle, 60 Jaccard, 148 containment and 27 short near duplicates. Most come from Few-NERD (train and development share sentences with its test part) and BTC.

All 127 TAB ECHR test documents were excluded (125 as duplicates, 123 of them by line-normalized matches with TAB training and development documents, and 2 as near duplicates): the documents repeat formulaic court lines of at least four words. Long legal documents therefore cannot be scored at document level under the current rule. The rule was not relaxed: a boilerplate exception for whole lines would need its own pre-registered decision.

### Research runner fixes

- Every Kaggle job archive is published as its own immutable private dataset `pg-src-<20 hex of the archive SHA-256>` and is never versioned, so jobs cannot mount each other's source ([§23](#23-detectionv11-and-cohort-reselection-2026-12-02)). Kernels install the product's pinned `onnxruntime` and `tokenizers`; without them the packaged models failed with `NER_MODEL_UNAVAILABLE`.
- `kaggle_run.py --baseline REF` ships the `src/` tree of an earlier commit (without models, with its tree digest). `evaluation/before_after.py` scores both trees with the current harness, the same leakage receipt and paired bootstrap, and refuses runs whose leakage fingerprints differ. This separates recognition changes from parsing and filtering changes.
- Modal `execute_gpu` (L4) runs GPU research when the weekly Kaggle GPU quota is spent; `evaluation/train_cycle.py` runs tune, train, export and parity and skips finished stages on resume.

### Document pipeline and privacy metrics

`real_data.py --pipeline document` scores the application path: the production text extractor, `analyze_document` with D-25 repeat propagation and the financial-analysis policy. Each part reports document leakage and zero-leakage rates, fully protected documents, residual mentions, false-negative rates, exact and overlap precision, recall and F1, false modifications of clean documents, false-positive density, over-protected characters, repeated-entity consistency and a failure taxonomy (missed or partial recognition, another category, policy, blocked elements or documents), with Wilson or bootstrap 95 % intervals. Text extraction and protection verification are not measured by this path; they are covered by `tests/test_product.py` and installed runs. QR-07 criterion 5 now requires the document metrics of a candidate ([QUALITY](../QUALITY.md#qr-07-statistical-model-qualification)).

### detection.v10 → v11 under one harness

[Summary](ml/v6-20261202/v11-before-after/before-after.json) · paired test results ([detector](ml/v6-20261202/v11-before-after/test-detector-paired.json), [document](ml/v6-20261202/v11-before-after/test-document-paired.json)) · development ([detector](ml/v6-20261202/v11-before-after/development-detector-paired.json), [document](ml/v6-20261202/v11-before-after/development-document-paired.json)). Baseline `b573ddf` (v10) and v11 at `0f2ad39`, same harness, same leakage receipt. Changes whose paired 95 % interval excludes zero or which moved a point estimate:

| Part | Category | Metric | v10 | v11 | Paired 95 % CI of difference |
| --- | --- | --- | ---: | ---: | --- |
| `ener-sec-filings-test` (`held_out`) | ORGANIZATION | overlap recall | 12.04 % | 12.99 % | [+0.65, +1.29] pts |
| `ener-sec-filings-test` | ORGANIZATION | overlap precision | 82.14 % | 83.26 % | [+0.72, +1.59] pts |
| `ener-sec-filings-test` | PERSON | overlap precision | 80.28 % | 81.16 % | [+0.27, +1.59] pts |
| `fewnerd-test` | ORGANIZATION | overlap precision | 85.71 % | 85.08 % | [−1.25, −0.13] pts |
| `kaznerd-test` | PERSON | overlap precision | 95.40 % | 95.21 % | [−0.49, 0] pts |
| `uner-ru-pud-test` | ORGANIZATION | overlap recall | 0.36 % | 1.09 % | [0, +1.88] pts |
| `tab-echr-dev` (document pipeline) | PERSON | zero-leakage documents | 73.23 % | 75.59 % | [0, +5.51] pts |

The test parts are sentences, so detector and document pipelines gave identical test results. On TAB development documents (127 documents, 3,182 mentions) D-25 added 4 propagated spans; inconsistently protected repeated entities fell from 8 to 5 of 436 groups and fully protected groups rose from 100 to 103 (23.62 %, 95 % CI 19.88–27.83 %). No TAB document was fully protected by either version: rules and the packaged models leave organization and other non-person mentions open. Russian and English organization recognition stays the main residual risk.

Scoring the shipped detectors on `crossner-music-test` and `ener-sec-filings-test` informed no change: they stay `held_out` for the pre-registered v6 decision ([plan](ml/v6-20261202/qualification-plan.json)), which compares a candidate with the shipped detector on them once.

### detection.v11 → v12

[Summary](ml/v6-20261202/v12-before-after/before-after.json) · [test](ml/v6-20261202/v12-before-after/test-document-paired.json) · [development](ml/v6-20261202/v12-before-after/development-document-paired.json). The quoted-name propagation of v12 changed no result on any test or development part: the public cohorts contain no organization repeated without its quoted legal form within one document. The change is justified by privacy consistency (D-25) and verified by `test_quoted_organization_name_is_propagated_without_its_legal_form` and in the installed 1.8.0 window; its recognition effect is `NOT_EVALUATED`.

### v6b corpus on Modal

`train_ner.py prepare --positive-auxiliary-only` on Modal CPU (`v6b-prepare-20261202`, 1,202.3 s, [receipt](ml/v6-20261202/v6b-prepare/prepare-receipt.json), [provenance](ml/v6-20261202/v6b-prepare/provenance.json), [Modal receipt](ml/v6-20261202/v6b-prepare/modal-receipt.json)): 218,198 training samples (English 145,639, Kazakh 72,077, Russian complete 482), 34,118 development samples, about 343,000 positive-only auxiliary samples; 6.5 million auxiliary rows without a target mention were not used. kz-legal gave 38,073 Kazakh rows (42,414 organization mentions, 9,525 repeated copies dropped) and 101,325 Russian rows (113,297 mentions, 49,155 copies dropped). RusLawOD contributes almost only organizations. 11,123 TAB training lines were excluded for overlap with test or boilerplate.

Imbalance: complete Russian labels remain 482 rows (0.22 % of training), there is no complete Russian or Kazakh business document corpus, and Russian organizations come only from distant labels. The training cycle up-weights complete Russian rows (`--complete-ru-repeat 25`) and down-weights partial rows (`--partial-weight 0.25`); unlabelled tokens of partial rows are ignored (label −100), never taught as non-entities.

### Marginal value of distant labels

`evaluation/distant_label_audit.py` (private Kaggle CPU, `18eeff9`, 14,732 s, [receipt](ml/v6-20261202/distant-label-audit/distant-label-audit.json), [Kaggle receipt](ml/v6-20261202/distant-label-audit/kaggle-receipt.json)) sampled up to 5,000 labelled rows of every partial training entry by text hash and counted which distant mentions the rules alone and the shipped detector hide. Partial labels are not complete, so unlabelled findings are not errors and these are not quality measurements.

| Entry | Category | Distant mentions | Rules cover | Shipped detector covers |
| --- | --- | ---: | ---: | ---: |
| `wikiner-ru-wp3` | PERSON / ORGANIZATION | 2,295 / 1,130 | 16.2 % / 0.3 % | 84.7 % / 0.8 % |
| `wikiann-ru-train` | PERSON / ORGANIZATION | 1,758 / 2,042 | 3.2 % / 0.2 % | 96.5 % / 2.1 % |
| `openlit-pushkin-a001` | PERSON | 7,851 | 18.6 % | 88.7 % |
| `ruslawod-09-business`, `-10`, `-11` | PERSON | 2,686–2,736 | 0.0 % | 100.0 % |
| `ruslawod-09-business`, `-10`, `-11` | ORGANIZATION | 13,174–14,021 | 0.3–3.3 % | 0.3–3.4 % |
| `kz-legal-corpus-ru` | ORGANIZATION | 5,517 | 17.6 % | 17.9 % |
| `kz-legal-corpus-kk` | ORGANIZATION | 5,472 | 60.8 % | 62.3 % |
| `wikiann-kk-train` | PERSON / ORGANIZATION | 340 / 362 | 29.1 % / 2.5 % | 71.8 % / 13.3 % |

The shipped detector already hides almost every distant Russian PERSON mention, so Russian person labels mostly teach a model to imitate it. Russian organization labels (RusLawOD, kz-legal, WikiNER) are almost entirely missed and carry the new signal; Kazakh legal organizations are 62 % covered by rules. The shipped detector blocked 35–47 of 5,000 long RusLawOD rows with `DETECTION_TIMEOUT` (fail closed: the application refuses such a segment); rules alone blocked 4–7.

### v6b candidate: training on Colab and development decision

The Modal tuning run was stopped by the maintainer before its first complete study, and Modal is no longer used. Training moved to Google Colab through the Colab CLI (`colab_run.py job`, free T4 runtimes, 2 CPUs, 13 GB RAM). Preparation of the v6b corpus was killed twice by the out-of-memory killer while serializing the 343,000-row auxiliary spaCy DocBin. `train_ner.py prepare --jsonl-only` writes only the JSONL files a transformer reads. The three files were byte-identical to the Modal preparation (training `d3a471be…`, development `aeaf8918…`, auxiliary `4261e289…`), so the corpus is reproducible across providers. Receipts: [Colab environments](ml/v6-20261202/v6b-colab/environment-seed0.json) ([seeds 1–2](ml/v6-20261202/v6b-colab/environment-seeds12.json)) · [corpus](ml/v6-20261202/v6b-colab/prepare-receipt.json) · [export](ml/v6-20261202/v6b-colab/export.json) · [route parity](ml/v6-20261202/v6b-colab/parity.json).

The configuration was fixed in the [plan](ml/v6-20261202/qualification-plan.json) before training: no Optuna, the tuned parameters of `e5-small-l6-v4-20261128` with partial weight 0.25 and no label smoothing, continued from its checkpoint, three seeds. Development objectives were 0.7516, 0.7524 and 0.7525 (spread 0.0009; [seed 0](ml/v6-20261202/v6b-colab/seed0/train.json), [1](ml/v6-20261202/v6b-colab/seed1/train.json), [2](ml/v6-20261202/v6b-colab/seed2/train.json)). The seed-0 ONNX export (101.4 MB) matched PyTorch on 99.56 % of development lines (33,969/34,118), and every inference route on 100 %.

The pre-registered threshold grid ran on the application path beside the packaged models (`dev_sweep.py`, [selection](ml/v6-20261202/v6b-colab/dev-sweep/selection.json)). **No combination passed**, so the candidate is rejected and no test part was scored. The closest, ORGANIZATION 0.98 and PERSON 0.80, failed only one rule:

| Development part | Category | Shipped P / R / fully protected | Candidate P / R / fully protected | Document leakage rate |
| --- | --- | --- | --- | --- |
| `uner-en-ewt-dev` | ORGANIZATION | 83.33 / 4.46 / 4.02 % | **83.93** / 20.98 / 20.98 % (56 predictions; rule ≥ 85 %) | 49.52 → 41.83 % |
| `fewnerd-dev` | ORGANIZATION | 85.58 / 5.61 / 5.78 % | 91.90 / 22.89 / 22.76 % | 65.33 → 57.19 % |
| `tab-echr-dev` | ORGANIZATION | 87.50 / 0.36 / 0.71 % | 97.80 / 51.93 / 48.58 % | 100 → 100 % |
| `wnut17-dev` | PERSON | 94.94 / 48.09 / 45.32 % | 92.66 / 56.81 / 54.47 % | 65.35 → 56.28 % |
| `kaznerd-valid` | ORGANIZATION | 83.26 / 71.15 / 69.57 % | 83.01 / 73.12 / 71.67 % | 16.81 → 16.15 % |

PERSON at 0.90 lost more than one point of fully protected mentions on TAB and UNER EWT development. The grid was not widened after seeing these results (`QR-03`). `crossner-music-test` and `ener-sec-filings-test` stay unexposed to this lineage. The ONNX artifact and the seed-0 PyTorch checkpoint are in persistent storage (`models/checkpoints/e5-small-l6-v6b-onnx-ffa59ec2`, `e5-small-l6-v6b-pytorch-9b8c2cea`) and registered as rejected in [models.json](../../evaluation/models.json). A later cycle must pre-register its own rule before reusing them, for example an organization precision rule for web text or a replacement of `ner-multi`.

### Open

- Russian and Kazakh organization recognition has no admitted, unexposed human-annotated test part; it stays `NOT_EVALUATED`. The reselected Russian administrative cohort needs `QR-15` (R1) or two-reviewer human annotation (E1), and an Independent Blind Test remains an external dependency (`QR-04`).
- Document-level scoring of long legal documents needs a pre-registered rule for formulaic court lines (TAB ECHR test is fully excluded).
- A next organization candidate starts from `e5-small-l6-v6b-pytorch-9b8c2cea` only under a newly pre-registered rule; RusLawOD and kz-legal organization labels carry the new signal, Russian person labels mostly duplicate the shipped detector.
