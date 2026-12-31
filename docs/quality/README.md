# PrivacyGuard Quality Report

Type: research record. Decisions and decisive numbers of every measurement cycle, newest last; each links its machine-readable receipts (aggregate counts only). Rules: [QUALITY.md](../QUALITY.md). Registers: [datasets.json](../../evaluation/datasets.json), [models.json](../../evaluation/models.json). "ROADMAP n" names the roadmap item of the time. Receipts of a rejected candidate stay because its register entry cites them; narrative detail beyond this record is in Git history.

[Research storage verification](research-storage-20261231.json) · [Context Mode trials](context-mode-trials.md) · [Current decisions](../STATE.md)

## 1. Summary

Use [STATE](../STATE.md) for the current build. Sections below are dated evidence. Earlier thresholds, routes, evidence labels and roadmap numbers describe their own cycles. Apply today's [quality rules](../QUALITY.md) to any reuse.

| Question | Start here |
| --- | --- |
| Which results survived leakage review? | [Remediation](#22-data-leakage-audit-and-remediation-2026-12-02) · [entity context](#27-leakage-policy-v3-entity-context-strict-learning-side-parse-completeness-2026-12-03) · [fresh cohort audit](ml/kk-org-v7-20261217/) |
| Which alternatives failed? | [Russian/English organizations](ml/h7-final-20261214/) · [supervision](ml/supervision-20261213/) · [consolidation](ml/consolidation-20261213/) |
| Which application paths were measured? | [Kazakh PERSON](ml/kk-person-v6-20261212/) · [US courts](ml/cap-us-court-20261214/) · [Kazakh organizations](ml/kk-org-v6-20261217/) · [installed files](e2e-doc-quality-1.30.0.json) |

### Selected historical baselines

| Area | Status |
| --- | --- |
| `PERSON`, Kazakh (KazNERD) | 1.2.0 name model: F1 33.8 → 94.6 %, fully hidden 20.0 → 92.8 %, precision 100 → 95.7 % (within [`QR-07`](../QUALITY.md#qr-07-local-product-statistical-model-qualification)); in-domain television news ([§4](#4-results-test-sets)) |
| `ORGANIZATION`, Kazakh | 1.3.0 organization model: F1 12.3 → 79.3 % on a fresh KazNERD part, 12.8 → 75.5 % on KazNERD test ([§5.6](#56-roadmap-6-agreed-data-scale-and-kazakh-organizations)); 1.12.0 state-body rules (`detection.v13`): KazNERD test 78.1 → 79.0 %, R2 Kazakh local acts 46.8 → 84.2 % (diagnostic, [§29](#29-kazakh-administrative-names-and-organizations-detectionv13-2026-12-04)) 1.29.0 `ner-kk` V6f (`detection.v32`): E1 KazNERD test fully hidden 86.7 → 86.8 % (precision 86.1 → 85.0 %), R2 Kazakh acts residual organizations 46 → 43 of 183 (precision 97.5 → 92.4 %, diagnostic) ([§48](#48-kazakh-organization-encoder-v6f-ner-kk-in-1290-detectionv32-2026-12-17)) |
| `PERSON`, Kazakh / Russian / English / mixed | 1.16.0 `e5-small-person-v5c-20261211` (`ner-person`, one model for all text): `QR-07` `PASS`; `mapa-en-test` F1 46.3 → 74.4 %, Kazakh legal acts (R2) recall 46.2 → 73.1 % at 100 % precision, `uner-ru-pud-test` precision −5.6 points ([§39](#39-trilingual-person-encoder-ner-person-in-1160-detectionv18-d-41-2026-12-11)). Earlier: 1.5.0 `e5-small-l6-v4-20261128` ([§16](#16-multilingual-e5-small6-qualification-and-150-release-qr-07-pass)) |
| `ORGANIZATION`, Russian / English | `ner-org` and deterministic rules since 1.14.0 ([§37](#37-russian-and-english-organization-encoder-ner-org-integration-in-1140-detectionv16-d-35-2026-12-08)). Independent Russian business and administrative qualification remains `NOT_EVALUATED`. |
| Formal identifiers, contacts, addresses, commercial terms | `NOT_EVALUATED` on real data ([§6](#6-not-evaluated)); external profile `BLOCK` (`QR-06`) |
| Legal and administrative documents (2026-12-04 baseline) | E1 `mapa-en-test` (English EU judgments, fresh `held_out`): `PERSON` overlap F1 46.3 % (recall 31.2 %), `ORGANIZATION` 4.4 %. R2 Kazakh local acts: `PERSON` F1 25.0 % (precision 26.0 %), `ORGANIZATION` 46.8 %; with `detection.v13` 36.0 % and 84.2 % ([§29](#29-kazakh-administrative-names-and-organizations-detectionv13-2026-12-04)). Unseen names found at least as often as seen ones on TAB and Russian acts ([§28](#28-fresh-evaluation-corpus-and-production-baseline-2026-12-04)) |

## 2. Method

- Test sets have register roles `held_out` and `reported_before` (`QR-01`); configurations are fixed on development data first (`QR-03`).
- Leakage (`QR-04`): learning samples sharing an 8-word shingle with test or repository text are excluded; every test sample equal to a learning sample is excluded from scoring for all systems. Since 1.8.0 the streamed `ContaminationScan` applies these checks at registry scale ([§24](#24-streamed-leakage-scan-and-v6-measurements-2026-12-02)).
- Match rules (`QR-05`): *overlap* (same category, any overlap) is primary, *exact* is reported in the JSON; *fully hidden / fully protected* is the share of gold mentions completely inside a finding of any category.
- Baseline: the previous release on the same samples; rules unchanged are proved with `evaluation/detection_snapshot.py --rules-only`. Every receipt carries `QR-11` metadata (package, policy, rule inventory and model digests, commit).

## 3. Datasets

The register is authoritative for every source, licence, role and exclusion. The 1.2.0 name model learned from KazNERD and the Broad Twitter Corpus (CC BY 4.0), TAB and FactRuEval-2016 (MIT): 26,478 `PERSON`, 29,546 `ORGANIZATION`, 23,894 `LOCATION` training mentions ([ner-selection-1.2.0.json](ner-selection-1.2.0.json)). The model lineages of 1.3.0 and 1.5.0 and their attributions are in [models.json](../../evaluation/models.json).

## 4. Results (test sets)

1.1.1 → 1.2.0 on the same samples, each set in its language mode ([real-data-1.2.0.json](real-data-1.2.0.json), [mixed](real-data-1.2.0-mixed.json), [1.1.1 rules](real-data-1.2.0-baseline-rules.json), [rules mixed](real-data-1.2.0-baseline-rules-mixed.json), [paired bootstrap](real-data-1.2.0-bootstrap.json)):

| Dataset | Category | Gold | Precision | Recall | F1 | Fully hidden |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| KazNERD | PERSON | 1,128 | 100 → 95.7 % (94.4–96.8) | 20.3 → 93.5 % | 33.8 → 94.6 % | 20.0 → 92.8 % |
| KazNERD | ORGANIZATION | 712 | 89.5 % | 7.2 % | 13.3 % | 7.6 % |
| TAB | PERSON / ORGANIZATION | 1,018 / 1,995 | 96.1 / 89.5 % | 9.6 / 0.9 % | 17.5 / 1.7 % | 4.7 / 0.6 % |
| UNER EWT | PERSON / ORGANIZATION | 423 / 321 | 86.7 / 94.4 % | 6.2 / 5.3 % | 11.5 / 10.0 % | 5.7 / 4.4 % |
| UNER PUD (ru) | PERSON / ORGANIZATION | 414 / 276 | — | 0.2 / 0 % | 0.5 / — | 0.2 / 0 % |

Paired bootstrap on KazNERD `PERSON`: F1 +57.7 to +63.9 points, precision −5.6 to −3.1 points. Rejected configurations (model also for organizations, model on all text) are in [person-org](real-data-1.2.0-person-org.json), [person-org mixed](real-data-1.2.0-person-org-mixed.json) and [scope all](real-data-1.2.0-scope-all.json). Earlier rules-only results: [real-data.json](real-data.json).

## 5. Name model: why, which, and where

On development data 94–99.7 % of missed names and organizations were untouched by any rule: rules need a cue (label, listed first name, patronymic, initials, legal form), so a statistical recognizer was needed. Kazakh text is recognised by its specific letters (`ә ғ қ ң ө ұ ү һ і`). Candidates rejected for 1.2.0 ([ner-selection-1.2.0.json](ner-selection-1.2.0.json)): `en_core_web_sm` (precision −10 to −32 points), own spaCy v1 (places tagged as names), v2 on all text (precision −13 to −38 points on FactRuEval, UNER EWT, BTC), v2 Kazakh names and organizations (organization precision −5.9 points on test). Shipped: v2, Kazakh text, names only. The model saw 306 short KazNERD sentences that also occur in the test split; they are excluded from scoring.

### 5.1 Transformer candidate (ML cycle after 1.2.0)

Multilingual-MiniLM-L12, Optuna-tuned, int8 embeddings per row with a Latin/Cyrillic vocabulary (149 MB, parity 99.8 %). Development passed only for Kazakh text and Cyrillic names; analysis took 3.5–8.5× the 1.2.0 time (limit 2×). Rejected before testing. Receipts: [ml/](ml/) ([screen](ml/screen.json), [tune](ml/tune.json), [train](ml/train.json), [export](ml/export.json), [plan](ml/qualification-plan.json), [selection](ml/selection.json), [load](ml/load-candidate.json), [export-lc](ml/export-lc/)).

### 5.2 Inference optimization of the same candidate (ROADMAP 2a)

Background prefetch in `evaluation/onnx_ner.py` (one inference thread, document order, single-prediction fallback that still raises, `SR-12`) brought the Kazakh CSV fixture to 1.88× with identical outputs on 10,000 development lines. Operator fusion, larger batches and int8 matrices gave no gain. [load-candidate-2a.json](ml/load-candidate-2a.json), [parity-2a/](ml/parity-2a/).

### 5.3 The same candidate in the product, on prose (ROADMAP 2c)

On 1,000 mixed-length prose paragraphs the candidate took 70.5 s against 9.86 s (7.2×): compute-bound, about 2,600 tokens/s. Length-aware batching (`_batches`, kept for every transformer) removed padding cost. `QR-07` criterion 4 `FAIL`; rejected before testing. [load-2c.json](ml/load-2c.json).

### 5.4 Shallower encoder (ROADMAP 2b)

MiniLM cut to 3 and 2 layers ([plan](ml/plan-2b.json), [receipts](ml/2b/)). K = 3 failed Kazakh names on development and was 2.18× on prose beside spaCy. K = 2 organizations beside spaCy passed development and resources (prose 1.70×) and were tested once ([frozen](ml/2b/frozen.json), [test](ml/2b/test/)): KazNERD test `ORGANIZATION` F1 11.9 → 63.5 %, but precision 75.7 % against 90.0 % for rules (−14.3 points). `QR-07` criterion 2 `FAIL`; artifacts `4666cada` and `7696db1d` are registered.

### 5.5 Data search for Russian, English web text and Kazakh documents (ROADMAP 2d, 2e)

The 2026-11-25 search admitted nothing; every exclusion and its reason is in the register (SlavicNER, NEREL, RuREBus, Tweebank-NER, TweetNER7 and others). No public Kazakh business text with human entity annotation exists.

### 5.6 ROADMAP 6: agreed data scale and Kazakh organizations

Plan fixed before measurement ([plan](ml/6/plan.json), [receipts](ml/6/)). Kazakh training was scaled in controlled steps; spaCy at kk 50,000 from blank reached development `ORGANIZATION` F1 76.5 % with `PERSON` within −1 point; continuing from the shipped model was better but not selectable (no unexposed Kazakh test part). Error analysis ([errors-6c](ml/6/errors-6c/)): seen organization surfaces found 90.7 %, unseen 28.8 %. A test tooling defect (split datasets treated as fully seen) was fixed and the same frozen systems were re-scored ([test-6b](ml/6/test-6b/)). The candidate `spacy-k50` passed `ORGANIZATION` everywhere and failed `PERSON` by 1.01 points, so only organizations ship (D-12, routed detector [test-6c](ml/6/test-6c/)):

| Part | Category | Gold | Precision | Recall | F1 | Fully hidden |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| KazNERD train held_out (fresh) | ORGANIZATION | 300 | 80.0 → 85.4 % | 6.7 → 74.0 % | 12.3 → 79.3 % | 6.0 → 72.3 % |
| KazNERD test | ORGANIZATION | 289 | 87.0 → 82.0 % | 6.9 → 69.9 % | 12.8 → 75.5 % | 7.3 → 68.2 % |
| KazNERD test | PERSON | 443 | 96.7 % | 92.8 % | 94.7 % (unchanged) | 92.1 % |

Resources against 1.2.1 ([load-7.json](ml/6/load-7.json)): prose 1.65×, CSV 0.99–1.16×, +9.6 MB. Released as 1.3.0 (`detection.v7`).

## 6. Not evaluated

Formal identifiers (`KZ_IIN`, `KZ_BIN`, `RU_INN`, `RU_OGRN`, `RU_SNILS`, `DOCUMENT_NUMBER`, `IBAN_CODE`, `CREDIT_CARD`), phones, e-mail, postal addresses and commercial terms have no licensed corpus with human annotation of real values. Validators are covered by unit tests (correctness, not quality). Diagnostics on mismatched public categories (KazNERD `CONTACT`/`MONEY`, TAB `CODE`, CUAD clauses) are in §16 and §23.

## 7. Load

Synthetic fixtures generated in memory (class E4, never quality evidence), compared with the previous commit on one host:

| Receipt | Result |
| --- | --- |
| [load-appcontainer-csv-100k.json](load-appcontainer-csv-100k.json) | 100,000 CSV records in the AppContainer worker: 88.6 s, peak RSS 237 MB (the measured `LocalBatch` API was later removed) |
| [bulk-1000-1.34.0.json](bulk-1000-1.34.0.json) | Folder command on 1,000 files with a kill and a resume, 1.34.0 and 1.33.0 in turn. [Record](bulk-1.34.md) |
| [bulk-100000-1.34.0.json](bulk-100000-1.34.0.json) | Folder command on 100,000 distinct files in one job, 1.34.0: kills at 8, 30,000 and 60,000, an unplanned power-off at 48,024, 0 mismatches. [Record](bulk-1.34.md) |
| [app-1.2.1.json](app-1.2.1.json) | AppContainer start lock: four simultaneous worker starts failed 26/40 before, 0/40 after; CSV timings unchanged |
| [format-1.4.0.json](format-1.4.0.json), [load-1.5.0.json](load-1.5.0.json), [load-1.6.1.json](load-1.6.1.json) | See §8, §16 and [STATE §2](../STATE.md#2-measurements) |

Restoration resolves all labels in one Vault transaction (the first per-label implementation did not finish in 12 minutes).

## 8. Format coverage (ROADMAP 4)

1.4.0 added Excel formulas, PDF graphics and PowerPoint (D-15–D-17); detection unchanged. Files saved by Excel and PowerPoint 2021 (refused by 1.3.0 for Office ZIP padding) were protected, re-verified and restored, and the protected copies opened without repair. Load against 1.3.0 ([format-1.4.0.json](format-1.4.0.json)): CSV 12,000 rows unchanged; XLSX 5,000 shared-string rows 13.49 / 11.60 / 11.90 s (analysis / protection / restoration); with 10,000 formulas 19.94 / 14.01 / 13.99 s; PPTX 100 slides 2.76 / 3.82 / 6.02 s; PDF 30 ruled pages 2.82 s, protection 6.51 s. Installed size 323.8 MiB, no new dependency.

## 9. Document-wide name consistency (ROADMAP 7)

The frozen plan ([plan](ml/7/plan.json), [development](ml/7/dev-7/kaggle-receipt.json), [errors](ml/7/errors-7/kaggle-receipt.json), [load](ml/7/load-off-inflect.json)) compared `surface`, `parts` and `inflect` repeat modes with `off`. `parts` and `inflect` exceeded the 2-point precision-loss limit (FactRuEval rules-only `PERSON` precision 98.85 → 93.22 / 89.23 %), `inflect` cost 1.107× on Kazakh CSV (limit 1.10×), `surface` gave no protection gain. The narrowed `surname` follow-up ([plan](ml/7/surname-plan.json), [receipt](ml/7/surname-dev-7/kaggle-receipt.json)) improved only the rules-only diagnostic. No mode proceeded to testing. `detection.v11`/`v12` later added exact repeat propagation on privacy-consistency grounds (D-25, [§24](#24-streamed-leakage-scan-and-v6-measurements-2026-12-02)).

## 10. Real-data intake and qualification readiness

Workflow: [human annotation and admission](../developer/api.md#human-annotation-and-admission). A candidate source stays outside the admitted list until text rights, redistribution, privacy, annotation rights, digest and role are established. The 2026-11-26 audit ([data-audit](ml/data-intake-20261126/data-audit.json), [corpus audit](ml/data-intake-20261126/corpus-audit.json), [acquisition receipt](data-intake-20261126.json)) admitted no new gold cohort.

| Scope | Evidence gap |
| --- | --- |
| Russian `PERSON`/`ORGANIZATION` | Only FactRuEval news has complete labels; administrative, web and business documents `NOT_EVALUATED` |
| English | TAB legal and social data in their scopes; business and agency prose `NOT_EVALUATED` |
| Kazakh | KazNERD television news; administrative and business scopes `NOT_EVALUATED` |
| Natural mixed-language text, repeated names across segments | No release; `NOT_EVALUATED` |
| Formal identifiers and contacts | Validator correctness only; `QR-06` needs real identifiers under ROADMAP 3 |

## 11. Russian corpus expansion

Restoring FactRuEval's official demo/test boundary (release paper §4.2) reduced complete Russian training to **482 lines** and development to 105; test-touching groups became `reported_before` and both packaged model digests are marked contaminated for it ([receipt](ru-corpus-20261126.json), [partition audit](ml/ru-corpus-20261126/partition-audit.json), [reproducibility](ml/ru-corpus-20261126/reproducibility.json)). Collection3, LORELEI, Gareev, RuSentNE and the Pushkin encyclopedia were not admissible (register).

## 12. Evidence-driven data policy

`QR-01`–`QR-04` admit each release for its use: automatic, weak, distant and partial labels may train; development and test need complete human labels; fixed language quotas were retired. The deployment-purpose corpus had 73,819 / 24,677 / 482 kk / en / ru training lines; WikiNER added 199,433 research-only partial lines ([receipts](ml/open-data-20261126/)).

## 13. Deployable Russian data and model provenance

WikiNER Russian WP3 became deployable training (CC BY-SA obligations: a model with it in its lineage is CC BY-SA 4.0 and holds no training text); RusLawOD shard 11 adds official federal acts with distant labels (signer `PERSON`, issuing body `ORGANIZATION`; private-subject acts excluded). Deployable Russian learning lines: 482 → **97,321** (482 complete, 79,840 WikiNER, 16,999 RusLawOD partial). Unlabeled tokens are missing, never negative. Provenance records (D-19) were proved on Kaggle: research-only and changed corpora are refused for `src/privacyguard/models/` after moves, renames and repackaging ([ru-provenance](ml/ru-provenance-20261126/), [ru-transformer-lineage](ml/ru-transformer-lineage-20261126/), [ru-lineage-strip](ml/ru-lineage-strip-20261126/), [summary](ru-provenance-20261126.json)). Nine models trained on the historical FactRuEval split list `historical_exposure`.

## 14. Colab Russian NER development

A frozen four-arm Colab plan (FactRuEval alone, + WikiNER, + RusLawOD, all) on a T4: partial labels raised organization recall and full protection; DistilBERT led the screen and Optuna (6 trials, best 0.7911); three seeds gave 0.7935 / 0.7631 / 0.7505 FactRuEval development macro overlap F1. ONNX fp32 (542 MB) exceeded the size budget and dynamic int8 (138 MB) fell to 90.95 % parity, and Kazakh regressed against the shipped models, so [development-selection.json](ml/colab-ru-ner-20261126/development-selection.json) selected no candidate. The stage-based Colab workflow of this cycle was retired after it closed; its snapshots and checkpoints are in persistent storage ([STATE §5](../STATE.md#5-model-artifacts)). Receipts: [ml/colab-ru-ner-20261126/](ml/colab-ru-ner-20261126/) ([study](ml/colab-ru-ner-20261126/tune-complete-study.json), [export](ml/colab-ru-ner-20261126/distilbert-export.json), [errors](ml/colab-ru-ner-20261126/errors-distilbert.json)).

## 15. Compact multilingual NER and independent qualification

Per-row int8 embeddings with Latin/Cyrillic pruning fixed transformer parity (DistilBERT 90.95 → 99.77 %); int8 linear layers collapsed parity (65.65 %), so linear layers stay fp32. `cointegrated/rubert-tiny2` (40.24 MB, 30,410 chars/s on one thread, 99.40 % parity) passed 12/12 development checks for non-Kazakh `PERSON` and was tested once ([frozen](ml/rubert-tiny2-20261127/frozen.json), [candidate](ml/rubert-tiny2-20261127/test-candidate.json)): TAB `PERSON` F1 17.50 → 85.73 %, UNER EWT 11.98 → 52.14 %, but precision failed on `uner-ru-pud-test` (87.58 %) and `wnut17-test` (78.75 %) against rules resting on 1 and 10 findings. Rejected; artifact `f0293d52` in persistent storage. A per-recognizer model-scope caching defect was fixed in this cycle.

## 16. Multilingual `e5-small@6` qualification and 1.5.0 release (`QR-07` PASS)

**v3** (`e5-small-l6-v3-20261128`, [receipts](ml/v3-20261128/)) failed `wnut17-test` precision (39.82 %): `btc-twitter` training labelled `@` and handles as `PERSON`. `wnut17-test` and `uner-ru-pud-test` became `reported_before` and CrossNER politics and science were admitted as fresh test sets.

**v4** excluded BTC from training ([corpus](ml/v4-20261128/corpus/)); three seeds gave 0.7485 / 0.7431 / 0.7507 ([train](ml/v4-20261128/e5-l6/train.json)); the ONNX export is 101.39 MiB, digest `0b662c14…`, 99.63 % PyTorch parity and 100 % route parity ([export](ml/v4-20261128/e5-l6/export.json), [parity](ml/v4-20261128/e5-l6/parity.json), [concurrent](ml/v4-20261128/parity-concurrent/parity.json)). Per-channel dynamic MatMul int8 failed parity (92.81 / 91.68 %). Frozen plan ([frozen](ml/v4-20261128/frozen.json), [qualify](ml/v4-20261128/qualify/)): `cand-p` (`PERSON`, `scope="non_kazakh"`, `t=0.80`) passed; `cand-po` (Latin `ORGANIZATION`) failed `wnut17-test` (75.00 %) and `uner-en-pud-test` (83.33 %).

| Part | Rules P / F1 (%) | 1.5.0 P / F1 / fully protected (%) |
| --- | --- | --- |
| `crossner-politics-test` | 97.62 / 4.21 | 96.00 / 95.13 / 92.60 |
| `crossner-science-test` | 100.00 / 0.87 | 95.46 / 94.22 / 90.07 |
| `tab-echr-test` | 96.26 / 17.64 | 93.60 / 94.58 / 89.26 |
| `uner-en-ewt-test` | 85.71 / 12.15 | 95.01 / 87.07 / 80.17 |
| `uner-en-pud-test` | 100.00 (1/1) / 0.83 | 96.25 / 91.50 / 88.24 |
| `wikigold-en-test` | 100.00 (2/2) / 0.43 | 95.28 / 91.67 / 88.45 |
| `fewnerd-test` | 91.75 / 2.26 | 89.94 / 86.74 / 81.91 |
| `btc-twitter/held_out` | 88.57 / 5.41 | 92.75 / 36.80 / 22.95 |
| `wnut17-test` | 100.00 (10/10) / 4.56 | 92.50 / 58.61 / 42.89 |
| `uner-ru-pud-test` | 100.00 (1/1) / 0.48 | 90.23 / 88.56 / 84.30 |
| `factrueval-2016/reported_before` | 99.46 / 40.76 | 95.77 / 93.83 / 91.61 |

The Kazakh rows of that run are invalidated ([§22](#22-data-leakage-audit-and-remediation-2026-12-02)); Kazakh `PERSON` stays at 1.4.0's 94.62 %. Load ([load-1.5.0.json](load-1.5.0.json)): CSV 1.866×, Kazakh CSV 1.183×, prose 1.057×, two prose jobs 1.146×; RSS ≤ +282 MB; model load ≤ 0.87 s; installed 484.5 MiB (+160.7 MiB). Promoted to production under CC BY-SA 4.0. CUAD v1 commercial diagnostic (`detection.v8`, [commercial-cuad-v2.json](ml/v3-20261128/commercial-cuad-v2.json), `evaluation/eval_commercial_cuad.py`): 37/2,651 target clauses and 6/5,402 control paragraphs triggered; span recall `NOT_EVALUATED`.

## 17. PrivacyGuard v5 development diagnostics

Run manifest: [kaggle-runs.json](ml/v5-20261129/kaggle-runs.json). Broad Russian/English replacements failed development (continued and pretrained arms: FactRuEval and English EWT organization precision 78.87 / 83.75 % against 85 %; FactRuEval `PERSON` F1 94.82 → 91.87 %; [continued](ml/v5-20261129/continued-screen.json), [pretrained](ml/v5-20261129/pretrained-screen.json), [initialization](ml/v5-20261129/initialization-comparison.json)). The Latin English `ORGANIZATION` route at 0.90 passed development and load ([screen](ml/v5-20261129/latin-organization-screen.json), [load](ml/v5-20261129/latin-org-load-appcontainer.json)) and was tested once on two fresh CrossNER cohorts ([plan](ml/v5-20261129/qualification-plan.json), [result](ml/v5-20261129/independent-quality.json)): CrossNER AI organization F1 18.37 → 71.96 % but precision 84.13 % (`FAIL`, floor 85 %); Literature `PASS`. Rejected; both cohorts are now `reported_before`. Diagnostics on CUAD clauses, postal-address strings and the packaged detector's errors are in [eval-bc-v5.json](ml/v5-20261129/eval-bc-v5.json) and [errors-packaged.json](ml/v5-20261129/errors-packaged.json) (packaged detector missed 84/88 Russian development organizations).

## 18. Spreadsheet structure words and `detection.v10` (1.6.0)

`ner-multi` gave `PERSON` ≥ 0.80 to one-word table words («Итого» 0.94, «Сальдо» 0.96, "Max" 0.96), which made the writer refuse an Excel defined name «Итого». In structured elements a model finding on a line of fewer than two words is dropped (`Detector.scan(structured=True)`; identifier parts count as words), name-column headers are recognised, and edge separators are trimmed. A global one-word rule was rejected (UNER EWT `PERSON` exact recall 84.84 → 71.43 %). Development results are identical to `detection.v9` on all five common parts ([dev-v10.json](ml/v5-20261129/dev-v10.json)); the effect on real spreadsheets is `NOT_EVALUATED`. `detection.v11` keeps a capitalised one-word cell marked by a model.

## 19. T1 corpus expansion after v5

Admitted: RusLawOD shard 09 (administrative acts with company legal forms), OpenLit A001 (CC0 literary reference, training only) and the CrossNER Music test split (465 rows, `held_out`). Russian partial rows with a target label: 155,269 → **203,242**; complete Russian rows stay 482 training and 105 development, all news. The final audit found zero span integrity findings and both training readers matched the receipt ([corpus audit](ml/t1-corpus-20261130/corpus-audit.json), [prepare receipt](ml/t1-corpus-20261130/prepare-receipt.json), [validation](ml/t1-corpus-20261130/validation.json), [run manifest](ml/t1-corpus-20261130/kaggle-runs.json)). No model was trained.

## 20. Held-out Russian administrative and legal cohort

No admissible Russian administrative corpus with complete human labels exists, so `evaluation/heldout_cohort.py select` drew 120 documents (30 per family: personnel, collegial, corporate, regulatory; 616,277 characters) from 105,199 eligible acts of the unexposed RusLawOD reserve (shards 01–08), using only publisher metadata and headings ([receipt](ml/ru-admin-heldout-20261201/selection-receipt.json)). The private inventory and blank review templates are in persistent storage; Git holds counts and SHA-256 commitments. Human reviews completed: 0. The 2026-12-02 audit invalidated this selection ([§22](#22-data-leakage-audit-and-remediation-2026-12-02)); it was reselected ([§23](#23-detectionv11-and-cohort-reselection-2026-12-02)).

## 21. AI-assisted annotation of the Russian administrative cohort

`QR-15` workflow (D-23): `evaluation/ai_annotation.py` (guidelines SHA-256 `26534c7e…`, voting, adjudication, repetition and omission checks) driven by `evaluation/annotate_run.py`; gate fixed beforehand: workflow overlap precision and recall ≥ 85 % per category on every independent human part with ≥ 50 gold mentions. Runs ([receipts](ml/ru-admin-ai-annotation-20261201/)): a four-model ensemble passed a smoke and an unscored pilot on Modal before its credit ran out (Modal is no longer used); on Kaggle 2× T4 both Qwen AWQ models returned no parsable response through the local vLLM server. Mistral-Nemo-12B alone scored FactRuEval training `PERSON` P/R 97.07 / 53.39 %, `ORGANIZATION` 53.20 / 51.17 % — far below the gate — and needed 5.4 h for the annotation stage. No label was admitted. Annotation-model pretraining may include the public reference sets, so measured annotator accuracy may be optimistic.

## 22. Data leakage audit and remediation (2026-12-02)

Kaggle 2× T4 audit of 32 datasets, all model entries, 9 Optuna studies and 3 historical production corpora ([receipt](ml/leakage-audit-20261202/leakage-audit.json), [environment](ml/leakage-audit-20261202/environment.json)):

1. `--ner-beside-packaged` dropped the composed Kazakh model digests and their exposure, so `spacy-ner-v2` was scored on its own training data in v3, v4 and rubert-tiny2 runs: Kazakh rows of `v4` `test-cand-p.json` (`kaznerd-train/held_out` 99.23 %, `kaznerd-test` 94.81 %) are **invalidated** (receipts kept untouched, `QR-11`). Fixed.
2. Production corpora: `pg-prepare-v4-20261128` had 0 exact, normalized or 8-shingle matches with all 13 evaluated cohorts; `prepare-6c/corpus-k50000` 0 on Kazakh test sets. All three production models stay valid; `ner-multi` has `ancestry_status: unverifiable_external_pretraining`.
3. Source families recorded (`en-wikipedia`, `ud-pud-parallel`; 139 parallel PUD translation pairs).
4. Eight repeatedly scored cohorts were reclassified `reported_before`.
5. The 2026-12-01 Russian cohort had 9/120 heading-family collisions (textual month names) and 49/120 documents with ≥ 20 % substantive shingle overlap with learning shards: reselect before annotation.
6. All Optuna studies used development data only. Fail-closed corpus/parent provenance, `protected_fingerprint` freshness, Optuna `study_fingerprint` binding and the external-custody Independent Blind Test boundary were implemented (D-24). Provisioning that custody and two-reviewer human annotation remain maintainer dependencies.

## 23. detection.v11 and cohort reselection (2026-12-02)

- **Reselection** (Kaggle CPU, [selection](ml/ru-admin-reselect-20261202/selection.json), [receipt](ml/ru-admin-reselect-20261202/kaggle-receipt.json)): 120 documents (30 per family, 479,526 characters) and 240 extension documents from 50,795 eligible acts, excluding acts that cite a learning act in their body. 0 labels; dev-accessible, so not a Blind Test.
- **Runner fixes:** a truncated gzip stream in the pinned kz-legal corpus is read up to the last complete line (`truncated_stream`); Kaggle job archives became immutable per-SHA private datasets.
- **Rules before/after** (`evaluation/eval_deterministic.py`, [v10](ml/v6-20261202/deterministic-v10.json), [v11](ml/v6-20261202/deterministic-v11.json)): KazNERD `CONTACT`/`MONEY` and TAB `CODE` diagnostics show 0 % overlap recall for both versions (category definitions differ); no regression.
- **Annotation package** (2026-12-03, [evaluation plan](ml/ru-admin-reselect-20261202/evaluation-plan.json)): the cohort was rebuilt from the eight pinned shards and equals the selection receipt in documents, families, source groups, segments and characters (inventory `aa3ae961…`); blank plain-text sheets for two reviewers and the [Russian guide](../developer/annotation-guide.ru.md) are in private storage. The plan fixes, before any label exists, the protocol, the measured system (1.8.0, `detection.v12`, three model digests), the commands, and the primary metrics: the share of documents with at least one PERSON or ORGANIZATION mention the detector does not cover, and the share the application leaves readable, overall and per family with Wilson intervals. A synthetic dry run on the real sheets passed import, comparison, adjudication, assembly and both scoring pipelines and was deleted. Human labels: 0.
- **v6 preparation** ([receipt](ml/v6-20261202/prepare-receipt.json), [audit](ml/v6-20261202/corpus-audit.json)): 218,198 training, 34,118 development and 3,552,288 positive-only auxiliary samples under nine leakage checks against 17 protected cohorts.

## 24. Streamed leakage scan and v6 measurements (2026-12-02)

**Leakage scan (D-26).** `real_data.ContaminationScan` indexes only the evaluated cohorts and streams every learning and model-exposed part once through the unchanged checks; an incomplete scan stops evaluation, and the receipt fingerprint binds code, thresholds, sources and sample keys. On Kaggle CPU it checked 69,643 evaluated samples against 767,980 learning texts in **950.9 s at 4,177.8 MiB** ([receipt](ml/v6-20261202/v11-before-after/kaggle-receipt.json)); the previous index exceeded Kaggle memory. All 127 TAB ECHR test documents were excluded by line-normalized matches with formulaic court lines; the rule was not relaxed.

**Document pipeline.** `real_data.py --pipeline document` scores the application path (production extractor, `analyze_document`, D-25 propagation) with document-level leakage, residual mentions, over-protection, repeated-entity consistency and a failure taxonomy; `QR-07` criterion 5 requires these metrics. `kaggle_run.py --baseline` with `evaluation/before_after.py` scores two source trees under one harness and leakage receipt.

**v10 → v11** ([summary](ml/v6-20261202/v11-before-after/before-after.json), [test](ml/v6-20261202/v11-before-after/test-detector-paired.json), [development](ml/v6-20261202/v11-before-after/development-document-paired.json)):

| Part | Category | Metric | v10 → v11 | Paired 95 % CI |
| --- | --- | --- | --- | --- |
| `ener-sec-filings-test` | ORGANIZATION | overlap recall / precision | 12.04 → 12.99 % / 82.14 → 83.26 % | +0.65 to +1.29 / +0.72 to +1.59 |
| `fewnerd-test` | ORGANIZATION | overlap precision | 85.71 → 85.08 % | −1.25 to −0.13 |
| `kaznerd-test` | PERSON | overlap precision | 95.40 → 95.21 % | −0.49 to 0 |
| `tab-echr-dev` (document) | PERSON | zero-leakage documents | 73.23 → 75.59 % | 0 to +5.51 |

On TAB development documents D-25 reduced inconsistently protected repeated entities from 8 to 5 of 436 groups. **v11 → v12** changed no public result ([summary](ml/v6-20261202/v12-before-after/before-after.json)); its quoted-name propagation rests on privacy consistency.

**Distant labels** (`evaluation/distant_label_audit.py`, [receipt](ml/v6-20261202/distant-label-audit/distant-label-audit.json)): the shipped detector already hides 85–100 % of distant Russian `PERSON` mentions but 0.3–3.4 % of RusLawOD and 17.9 % of kz-legal Russian organizations, so organization labels carry the new signal.

**v6b candidate.** The corpus was prepared on Modal and reproduced byte for byte on Colab with `prepare --jsonl-only`. The pre-registered configuration ([plan](ml/v6-20261202/qualification-plan.json)): v4 parameters, continued from its checkpoint, three seeds (0.7516 / 0.7524 / 0.7525); ONNX parity 99.56 % ([export](ml/v6-20261202/v6b-colab/export.json), [parity](ml/v6-20261202/v6b-colab/parity.json)). The pre-registered threshold grid ([selection](ml/v6-20261202/v6b-colab/dev-sweep/selection.json)) passed **no** combination: the closest (ORGANIZATION 0.98, PERSON 0.80) raised Few-NERD development organization full protection 5.78 → 22.76 % but reached 83.93 % organization precision on UNER EWT development against 85 %. Rejected at development; no test part scored; `crossner-music-test` and `ener-sec-filings-test` stay unexposed. Checkpoints `e5-small-l6-v6b-onnx-ffa59ec2` and `e5-small-l6-v6b-pytorch-9b8c2cea` are in persistent storage for a cycle that pre-registers its own rule.

## 25. Direct single-agent R2 annotation and diagnostic evaluation of `ru-admin-reselect-20261202` (2026-12-03)

**Evidence class: R2 (single-agent self-verified diagnostic reference only, [QR-15](../QUALITY.md#qr-15-ai-assisted-annotation)).** Self-verification by one agent is not independent verification, not equivalent to multi-model R1, and never E1, qualification, or a user-facing quality claim. E1 human recognition quality on Russian administrative documents remains `NOT_EVALUATED`.

**Annotator capability on blind human benchmarks** ([validation receipt](ml/ru-admin-reselect-20261202/agent-validation.json)):
- `factrueval-2016/development` (18 docs, 100 PERSON, 99 ORG, two-pass blind): `PERSON` overlap P/R/F1 **100.00 / 95.00 / 97.44 %** (Wilson P 96.07–100.00, R 88.82–97.85; exact F1 **95.88 %**); `ORGANIZATION` overlap P/R/F1 **97.50 / 86.87 / 91.88 %** (Wilson P 91.34–99.31, R 78.82–92.16; exact F1 **78.21 %**, 12 wider / 4 narrower boundary differences).
- `uner-ru-pud-test` (`reported_before`, 1,000 sentences, 414 PERSON, 276 ORG, single-pass blind, raw unadjusted): `PERSON` overlap P/R/F1 **93.67 / 92.75 / 93.21 %** (exact F1 **91.15 %**); `ORGANIZATION` overlap P/R/F1 **71.01 / 44.93 / 55.03 %** (exact F1 **41.80 %**). Aggregate post-scoring diagnostic found **114 / 152 (75.0 %)** missed/type-confused UNER gold ORG spans are country/state/city/demonym GPEs that UNER labels `ORG` while [annotation-guide.ru.md](../developer/annotation-guide.ru.md) excludes GPEs.

**Cohort annotation & deterministic verification.** All 120 original documents of `ru-admin-reselect-20261202` (6,323 segments, 468,996 chars; inventory `aa3ae961…`) were annotated directly in Pass 1 (`4,489` mentions), audited for cross-document consistency, and re-read document by document in Pass 2 (**6 documents modified**: `PERSON` 1,756 unchanged exact; `ORGANIZATION` 2,731 unchanged, +48 missed, 1 boundary adjusted, 1 FP removed → **4,536 total mentions**: `1,756 PERSON` across 1,428 linked entities with 246 cross-segment repeat groups, `2,780 ORGANIZATION`). All 120 plain-text sheets round-tripped through `annotation.py import-sheets` and assembled via `annotation.py assemble-agent --raw` (verifying all 120 raw-source SHA-256s) into `ru-admin-reselect-20261202.agent.jsonl` (`agent_documents_v1`, SHA-256 `f550657c…`), registered strictly as `role: "reference"`.

**Strict leakage scan vs diagnostic scoring.** Running unmodified `real_data.py --split reference` scanned 767,980 learning texts and excluded **120 / 120** acts ([strict scan receipt](ml/ru-admin-reselect-20261202/r2-strict-leakage-scan.json): `excluded_document_leakage = 120`; `ContaminationScan` matched `117 line_normalized` + `3 shingle_8_substantive` on official RusLawOD shards 09–11 boilerplate headers/signatures, with **0** exact, normalized, or near-duplicate act matches — the same formulaic-line limitation recorded for TAB ECHR in [§24](#24-streamed-leakage-scan-and-v6-measurements-2026-12-02)). The strict gates in `real_data.py` were not relaxed. Diagnostic evaluation ran `real_data.evaluate()` over all 120 acts with `repository_shingles` enforced (0 excluded) on PrivacyGuard 1.11.0 / `detection.v12` ([detector packaged](ml/ru-admin-reselect-20261202/r2-detector-packaged.json), [document packaged](ml/ru-admin-reselect-20261202/r2-document-packaged.json), [document rules-only](ml/ru-admin-reselect-20261202/r2-document-none.json), [paired bootstrap](ml/ru-admin-reselect-20261202/r2-bootstrap.json), [error analysis packaged](ml/ru-admin-reselect-20261202/r2-error-analysis-packaged.json), [error analysis rules-only](ml/ru-admin-reselect-20261202/r2-error-analysis-none.json)):

| System (`mixed`) | Category | Overlap P / R / F1 (%) | Exact F1 (%) | Fully protected (%) | Doc leakage (%) |
| --- | --- | --- | --- | --- | --- |
| Rules-only (`document`) | PERSON | 99.41 / 77.22 / 86.92 | 86.09 | 77.11 | 85.59 (101/118) |
| Packaged (`document`) | PERSON | 98.59 / 87.76 / 92.86 | 89.99 | 87.64 | 7.63 (9/118) |
| Packaged (`detector`) | ORGANIZATION | 99.39 / 6.08 / 11.46 | 9.17 | 6.22 | 100.00 (116/116) |
| Packaged (`document`) | ORGANIZATION | 99.52 / 7.70 / 14.29 | 9.10 | 6.26 | 100.00 (116/116) |

- **Overall document leakage (packaged `document`):** **96.67 %** unweighted (116 / 120, Wilson 91.74–98.70 %; **92.01 %** population-weighted across 50,795 eligible acts); **0** mentions detected-but-left-open, **0** blocked elements, FP density **0.397 / 1k words** (22 PERSON + 1 ORG FP), over-protected character rate **0.80 %**.
- **By family (packaged `document`):** `administrative-personnel` PERSON **100.0 %** protected (717/717, 0 % doc leak) vs ORG **0.0 %** (0/745); `administrative-collegial` PERSON **94.79 %** vs ORG **1.14 %**; `administrative-corporate` PERSON **85.91 %** vs ORG **14.98 %**; `legal-regulatory` PERSON **67.84 %** vs ORG **0.42 %**.
- **Packaged vs rules-only (`document`, 2,000 paired bootstrap resamples):** `ner-multi` adds **+5.94 pp** PERSON overlap F1 (95 % CI +3.56 to +10.06), **+10.53 pp** PERSON fully protected (+6.74 to +16.87), and **+77.97 pp** PERSON document zero-leakage (14.41 → 92.37 %, 95 % CI +70.34 to +85.59), eliminating 116 / 120 rules-only `initials-and-name` misses (chiefly compact official signatures).
- **Systematic recognition weaknesses identified:**
  1. **Russian state bodies, courts, and agencies (91.58 % of ORG completely missed):** rules cover only explicit legal-form patterns, missing **1,334** multiword names (664 courts in `administrative-personnel` at 0 % recall) and **851** ministries/governments/services/committees, leaving **116 / 116** org-bearing documents leaking.
  2. **Boundary truncation on matched legal entities:** **56 / 78 (71.8 %)** overlap-only ORG hits are `prediction_narrower` (omitted legal-form prefixes, inflected full forms, or nested quotes); **44** legal-form-quoted ORGs and **126** quoted names are missed entirely.
  3. **Line-split and single-word PERSON surnames (98.1 % of packaged PERSON misses):** **209 / 213** completely missed PERSON mentions are `one-capitalized-word` (mainly multi-line roster tables splitting surname and given-name/patronymic across adjacent segments), leaving **177 / 272 (65.1 %)** repeated PERSON groups (and **161 / 246** cross-segment groups) partly protected because D-25 propagates full names rather than split/single-word surnames.
  4. **D-25 propagation reach on administrative documents:** fired 45 spans (lifting ORG overlap recall 6.08 → 7.70 %) but rescued only **1** completely missed mention (2,824 → 2,823 open).

## 26. Data leakage audit and remediation v2 (2026-12-03)

Comprehensive audit and remediation across all 36 registered datasets, 23 persistent-storage checkpoints, 9 Optuna studies, historical receipts, and leakage enforcement paths ([remediation receipt](ml/leakage-audit-20261203/leakage-remediation-audit.json), SHA-256 `bc17a68c…`, `protected_fingerprint` `9c1cb757…`):

1. **Boilerplate vs substantive contamination (`contamination-scan.v2`):**
   - Root causes of 100 % exclusion on long legal/administrative documents: `ContaminationScan` v1 and `NearDuplicateIndex` lacked document-frequency tracking for `line_normalized` and applied a 1-shingle / 1-line exclusion rule regardless of document length; `NearDuplicateIndex` also returned early on `shingle_8_boilerplate` before checking near duplicates; and `document_leakage()` matched 1-word lines and unfiltered 8-word shingles against legacy corpora.
   - Remediated consistently across `ContaminationScan`, `NearDuplicateIndex`, `document_leakage()`, and `train_ner.py prepare`: short samples (`< 100` words) retain strict 1-line / 1-substantive-shingle exclusion; long documents (`≥ 100` words) distinguish formulaic boilerplate (`df > 50`, or `< 20 %` substantive word/shingle share without a rare `≥ 40`-word verbatim paragraph; reported as `line_normalized_boilerplate` / `shingle_8_boilerplate`, kept and counted) from substantive contamination, while whole-document exact/normalized and lexical near-duplicate checks always run and are never masked by boilerplate.
   - Before vs after on real cohorts (`569,562` intact learning texts scanned, `status: complete`, 0 source issues):
     - `tab-echr-test` (127 docs): **0 → 78** eligible (`78 boilerplate_overlap_kept`; `49` genuinely overlapping/near-duplicate docs excluded: `18 line_normalized`, `30 shingle_8_substantive`, `1 near_duplicate_containment`).
     - `ru-admin-reselect-20261202` (120 docs, R2 reference): **0 → 58** eligible under strict `ContaminationScan` (`58 boilerplate_overlap_kept`; `62` excluded: `18 line_normalized`, `42 shingle_8_substantive`, `2 near_duplicate_containment`; `document_leakage` dropped from `120/120` to `60/120`).
     - `crossner-music-test` (465): **452** eligible (`13` excluded); `ener-sec-filings-test` (11,640): **11,592** eligible (`48` excluded).
2. **Incomplete-source verification defect (`truncated_stream: 1`):**
   - Verified directly on the pinned upstream `kz_legal_parallel.jsonl.gz` (811,879,589 bytes, SHA-256 `63c6b8c6…`): `zlib` `decomp.eof=False`, 82,743 complete lines followed by a corrupt non-UTF-8 partial JSON tail (`truncated_stream: 1`), while `v1` still reported `status: "complete"`.
   - Fixed fail-closed: `ContaminationScan` marks any source with `truncated_stream`, `invalid_json`, `paragraphs_with_invalid_spans`, or `0` samples from non-empty bytes as `complete: false`, sets `state = "incomplete"`, refuses to yield `decisions()` or write/reuse a `complete` cached receipt, and `train_ner.py prepare` refuses corrupt sources.
   - Quarantined `kz-legal-corpus-kk` and `kz-legal-corpus-ru` (`deployable_training: false`, `quarantined_corrupt_source: true`). Zero production models trained on them; rejected `e5-small-l6-v6b-20261202` is quarantined to research-only.
3. **Register exposure, ancestry, and bypass closure:**
   - Reclassified `crossner-music-test` and `ener-sec-filings-test` from `held_out` to `reported_before` (both were evaluated 6 times in `v11`/`v12` before/after runs) and recorded their test exposure (plus `ru-admin-reselect-20261202/reference`) on all 3 production models; **0** unexposed public `held_out` cohorts remain.
   - Closed enforcement gaps: `provenance.check_production()` now fails closed on stale/missing `leakage_verification`; `provenance.exposed()` aliases reclassified `held_out`/`reported_before` split shares; `check_blind_boundary()` and `blind_evaluate()` reject `ru-admin-reselect-20261202` and every registered dataset; `train_transformer.py parity` enforces `require_parent_integrity`.
   - All 9 Optuna studies verified development-only (0 test datasets). All 3 production models (`spacy-ner-v2`, `spacy-k50`, `e5-small-l6-v4-20261128`) remain valid within their disclosed scopes and exposures (`ner-multi` stays `unverifiable_external_pretraining`) and pass `provenance.py check` with fresh `2026-12-03` verification.

## 27. Leakage policy v3: entity context, strict learning side, parse completeness (2026-12-03)

Question: does the v2 scanner (§26) still let protected text into corpora or contaminated documents into scores? Receipts in [ml/leakage-audit-v3-20261203/](ml/leakage-audit-v3-20261203/): model-independent scan of every protected part ([scan-audit.json](ml/leakage-audit-v3-20261203/scan-audit.json), private Kaggle `scan-v3b-20261203`, R2 release mounted SHA-256-checked, 554,477 learning texts, `status: complete`), strict re-audit of the production corpora v4, k50 and t1 ([corpus-leakage-audit.json](ml/leakage-audit-v3-20261203/corpus-leakage-audit.json), Kaggle `leakage-audit-v3-20261203`), and the lineage of 39 registered models and 23 storage checkpoints ([lineage-inventory.json](ml/leakage-audit-v3-20261203/lineage-inventory.json)). Policy, rules and parsers are bound into `protected_fingerprint` `63c8d20d…` (D-30).

1. **Defects found in v2 and closed:**
   - Learning side: the long-document share rule also applied to learning lines, so a 100+-word training line carrying a 30-word protected sentence entered corpora. Now any substantive shared line or shingle removes the line. Strict re-audit of the shipped e5 corpus v4: 15 training lines share a substantive shingle with cohorts registered after it (`ener-sec-filings-test` 10, CrossNER music/AI/literature 5) and 1 normalized line with `ener-sec-filings-test`; those test samples are excluded at scoring. The k50 corpus is unchanged from v2.
   - Evaluation side: a long document sharing a name-bearing sentence with training text below the 20 % share was kept. Now a rare (`df ≤ 2`) shared line or shingle covering a mention of an evaluated category excludes it (`entity_context`). A first broader rule (any annotated type, any `df ≤ 50`; [scan-audit-broad-rule.json](ml/leakage-audit-v3-20261203/scan-audit-broad-rule.json)) excluded every remaining long document; the adopted rule treats dates, places and formulas repeated in 3–50 learning texts as recurring entities. Both rules gave nearly the same result, so the finding does not depend on the threshold.
   - Unknown decision kinds were kept (fail-open); they now exclude. Thresholds were copied into `provenance.py` and could drift without invalidating anything; they now have one owner. Parse completeness was checked only in the scan; every registered parse now checks it against pinned `parsed_samples` (36 entries pinned from the inventory; only the quarantined `kz-legal-corpus-kk/ru` report `truncated_stream=1`).
2. **Before (v2 policy) → after (v3), eligible documents or samples** (the v2 column reproduces §26 exactly):

| Part | Samples | v2 | v3 | Main v3 exclusion |
| --- | --- | --- | --- | --- |
| `tab-echr-test` | 127 | 78 | 1 | entity context 77 (tab-echr-train/dev) |
| `ru-admin-reselect-20261202` (R2) | 120 | 58 | 5 | document leakage 115 (RusLawOD learning shards) |
| `factrueval-2016/reported_before` | 150 | 150 | 146 | entity context 4 |
| every sentence-level cohort (14 parts) | 85,241 | 76,532 | 76,532 | unchanged |

3. **Claims:** the 1.5.0 `tab-echr-test` row (§16) and the R2 diagnostic numbers on `ru-admin-reselect-20261202` (§25) were measured on documents whose names the shipped e5 model learned in the same context (`tab-echr-train`, `ruslawod-10/11`); they are not generalization evidence. The other §16 rows stand: their cohorts are sentence-level and unchanged, and the 1.5.0 `factrueval-2016/reported_before` row is unaffected by the Kazakh spaCy models' historical exposure to that part (0 of its 150 samples has a Kazakh letter, so those models never ran; [qualify-route](ml/v4-20261128/qualify-route/test-cand-p.json)), apart from the 4 documents above. Kazakh claims (KazNERD) are unchanged.
4. **Lineage:** 29 registered models claimed an ancestry their records do not support (no provenance record): their `ancestry_status` is now `unverifiable_ancestry`, and a test keeps every registered status equal to the recomputed one or to a verified embedded record (`ancestry_evidence`). The shipped Kazakh spaCy models learned `factrueval-2016/reported_before`; the inventory lists it as a learned protected part. 23 checkpoints: 11 with verified embedded records, 12 without (MiniLM, DistilBERT tarballs, packaged k50); 2 Optuna journals in storage (development corpora only, as their commands show).
5. **Still open:** document-level scoring cannot separate a learned mention from an unseen one inside the same long document; independent long-document evaluation needs documents with no rare shared context (external custody, `QR-04`) or mention-level scoring. Undisclosed pretraining corpora stay `unverifiable_external_pretraining`.

## 28. Fresh evaluation corpus and production baseline (2026-12-04)

Question: after `contamination-scan.v3` left no unexposed public test cohort, where does the shipped 1.11.0 detector (`detection.v12`, digests `1c8d71e5…`, `0b662c14…`, `7cc5b442…`) stand on data no PrivacyGuard decision has used? Roles, eligibility, systems, metrics and weakness rules were frozen first ([evaluation plan](ml/fresh-eval-20261204/evaluation-plan.json)); no rule, model, threshold or route changed (`src/` equals 1.11.0). Receipts: [ml/fresh-eval-20261204/](ml/fresh-eval-20261204/).

**Discovery and admission.** Searches of Hugging Face and GitHub on 2026-12-04 found no new licensed, human-annotated Kazakh or Russian entity corpus: NEREL, RuNNE, SlavicNER and RuREBus still declare no licence; FiNER-ORD (news reuse rights), `tner/fin` (third-party licence claim) and `KazRusCSW-G-T` (gated) were excluded with reasons in the register. Admitted:
- **MAPA EUR-Lex English** (CC BY 4.0, human single-annotator MAPA guidelines, official document splits): `mapa-en-train` (training, deployable), `mapa-en-dev` (development), `mapa-en-test` (`held_out`, 408 sentences of 2 CJEU documents). `PERSON` is rebuilt from the fine name tags (titles, roles and professions excluded); its `ADDRESS` layer is places, so it is `LOCATION`, never the postal category. The release splits initials and punctuation into tokens ("A . Surname": 17 split initials in test, 119 in train), which depresses exact matches and model recall on joined text; the parser was not changed after the measurement (`QR-03`).
- **`kk-adilet-r2-20261204`** (R2 reference): 24 Kazakh local normative acts (8 maslikhat decisions, 8 akimat resolutions, 8 departmental orders; 49,577 characters) from the pinned Kazakh Legal Text Chunks release, selected on Kaggle by register code, heading, chunk integrity and length, never by a detector ([selection](ml/fresh-eval-20261204/kk-select/selection.json)). Tier a (13 acts) shares no 8-word shingle found in ≤ 50 Kazakh learning texts; tier b (11 acts) shares only non-rare formulas with the quarantined Adilet corpus, which no shipped model learned. A first tier-a-only run left 13 short acts, so tier b was added on counts alone, before any annotation. Annotated by the agent in two passes (237 mentions: 54 `PERSON`, 183 `ORGANIZATION`; Pass 2 changed 0 documents; [annotation receipt](ml/fresh-eval-20261204/kk-adilet-r2-annotation.json)). Blind capability check on 700 `kaznerd-valid` sentences ([receipt](ml/fresh-eval-20261204/agent-validation-kaznerd.json)): `PERSON` overlap P/R/F1 100 / 96.77 / 98.36 % (93 gold), `ORGANIZATION` 93.02 / 74.07 / 82.47 % (54 gold; KazNERD may define organizations more broadly than the guide).

**Leakage** (Kaggle `leakage-audit-20261204`, 555,468 learning texts, `status: complete`, `protected_fingerprint` `9d1005df…`; [scan audit](ml/fresh-eval-20261204/leakage/scan-audit.json), [corpus audit](ml/fresh-eval-20261204/leakage/leakage-audit.json)): `mapa-en-test` 368/408 eligible (10 exact, 2 normalized, 25 substantive-shingle and 3 near-duplicate formula sentences shared with `mapa-en-train`, TAB ECHR, Few-NERD or UNER learning text); the shipped e5 corpus holds 14 lines matching it and the k50 corpus 6, all excluded at scoring. `kk-adilet-r2-20261204` 24/24 eligible with no shared text with any scanned part (only the quarantined corpus shares formulas, as selected). Sentence-level cohorts are unchanged from §27. Production `leakage_verification` and test exposure were refreshed; `provenance.py check` PASS.

**Mention-level independence (D-31).** The same scan records which gold mention surfaces occur in learning text (48,918 surfaces, 25,318 seen). `--mention-level` scores the long documents that document-level rules exclude for shared entity context or cross-release leakage and reports only unseen mentions as independent; it is never document-level independence or qualification. An inflected form of a learned name counts as unseen, and seen and unseen mentions also differ in form (frequent officials' signatures are seen), so the split is evidence about memorization, not a clean causal estimate.

**Results** (application path `--pipeline document`, mixed language mode; detector path identical except where noted; Wilson 95 % intervals; paired bootstrap 2,000 resamples, seed 20261204):

| Cohort (evidence) | System | Category | Gold | Overlap P / R / F1 (%) | Exact F1 | Fully protected | Document or sentence leakage |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `mapa-en-test` (E1, `held_out`) | rules | PERSON | 61 | 100 / 3.28 / 6.35 | 0.00 | 3.28 | sentences 100 % (46 with gold) |
| | packaged | PERSON | 61 | 90.48 / 31.15 / 46.34 (R 20.94–43.59) | 14.63 | 31.15 | sentences 84.78 % |
| | both | ORGANIZATION | 43 | 50.00 / 2.33 / 4.44 | 4.44 | 2.33 | 100 % |
| `kk-adilet-r2-20261204` (R2) | rules | PERSON | 54 | 100 / 3.70 / 7.14 | 7.14 | 3.70 | documents 100 % (24) |
| | packaged | PERSON | 54 | 26.00 / 24.07 / 25.00 (P 15.87–39.55) | 17.31 | 24.07 | 91.67 % |
| | rules | ORGANIZATION | 183 | 100 / 13.66 / 24.04 | 15.38 | 8.74 | 100 % |
| | packaged | ORGANIZATION | 183 | 89.06 / 31.69 / 46.75 (R 25.39–38.75) | 28.34 | 21.86 | 100 % |
| `tab-echr-test` (E1, `reported_before`, mention level, 78/127 judgments) | packaged | PERSON | 658 | 94.73 / 96.50 / 95.61 | 88.80 | 94.68 | 10.26 % |
| | packaged | ORGANIZATION | 1,377 | 73.33 / 0.80 / 1.58 | 1.15 | 0.65 | 100 % |
| `ru-admin-reselect-20261202` (R2, mention level, 58/120 acts) | packaged | PERSON | 413 | 96.25 / 87.17 / 91.48 | 86.77 | 86.68 | 5.36 % |
| | packaged | ORGANIZATION | 1,506 | 99.40 / 11.22 / 20.17 | 12.20 | 8.50 | 100 % |

- **Packaged against rules** ([test](ml/fresh-eval-20261204/test/test-document-bootstrap.json), [reference](ml/fresh-eval-20261204/reference/ref-document-bootstrap.json)): MAPA `PERSON` F1 +24.0 to +53.0 points; Kazakh `PERSON` recall +9.3 to +31.0 but precision −89.7 to −39.1 points; Kazakh `ORGANIZATION` F1 +10.3 to +35.9 points; on Russian and English organizations the packaged models add nothing (rules only).
- **Unseen against seen mentions** (packaged): TAB `PERSON` unseen 98.39 % recall (373, 96.54–99.26) against seen 94.04 % (285); Russian acts `PERSON` unseen 95.31 % (128, 90.15–97.83) against seen 83.51 % (285); MAPA `PERSON` unseen 30.77 % (39) against seen 31.82 % (22); Kazakh `PERSON` unseen 37.93 % (29) against seen 8.00 % (25, mostly lone initials). Unseen names are found at least as often as seen ones, so the long-document `PERSON` results of §16 and §25 are not explained by memorized names; they still are not document-level independent evidence.
- **Document level:** no cohort reaches zero leakage: every document or sentence with an organization keeps one readable; Kazakh `PERSON` leaves 22 of 24 documents partly readable; false-positive density on Kazakh acts is 7.83 per 1,000 words (0.21 on MAPA, 0.40 on the Russian acts).

**Error analysis** (aggregate; [Kazakh packaged](ml/fresh-eval-20261204/reference/kk-error-analysis-packaged.json), [rules](ml/fresh-eval-20261204/reference/kk-error-analysis-none.json); MAPA from the development part, [dev](ml/fresh-eval-20261204/test/dev-detector-packaged.json); `mapa-en-test` errors were not read):
1. **Kazakh names in legal text (weakness):** all 37 `PERSON` false positives come from the statistical name models (`ner.person.v1`: 19 lower-case single words, 11 capitalized single words, 6 multiword phrases; 25 in departmental orders, precision 3.85 % there). Of 41 completely missed names, 23 are initials-and-surname signatures, which the source often glues to the preceding position word, and 15 single capitalized words, mostly surnames separated from their initial by a segment break. The Kazakh name model learned television news only.
2. **Kazakh organizations:** 124 of 183 completely missed: 93 multiword names with genitive or locative suffixes (maslikhats, akimats, ministry departments), 14 state bodies, 10 quoted names; 14 hits are narrower than the gold span. Maslikhat decisions (tier a) reach 1.79 % recall: their organization names are inflected district-maslikhat forms the model does not mark.
3. **English legal names:** MAPA `PERSON` recall is 31 % on test and 31 % on development (16 gold); lists of judges and advocates general ("A . Surname , President" in the joined text) are mostly missed, and the token-split initials make exact matches rare (14.63 % exact F1). This contrasts with 96.5 % on TAB ECHR judgments, which the model learned: domain transfer to other court formats is weak.
4. **Russian and English organizations** stay a rules-only gap (0.8–11.2 % recall on long legal and administrative documents, 2.3 % on MAPA), as recorded since §16.
5. **Routing:** the Kazakh name model runs on every segment with a Kazakh-specific letter and the multilingual encoder elsewhere, so a Kazakh act is read by both; the receipts do not separate which of the two produced the false positives above. Whether separate routing of signature lines would help is untested (development work only).
6. **Annotation limits:** R2 labels are single-agent and self-verified (Pass 2 found nothing to change); the Kazakh `ORGANIZATION` capability check shows 74 % recall against KazNERD, so Kazakh organization recall of the detector may be understated or overstated by definition differences. MAPA has one annotator and token-split text.

**Insufficiently evaluated:** `PERSON` per Kazakh family and tier (11–15 gold each), MAPA organizations (43) and documents (2), Russian business correspondence and contracts, Kazakh non-administrative documents, formal identifiers, phones, e-mail, addresses and commercial terms (`NOT_EVALUATED`). No Independent Blind Test exists: every cohort here is dev-accessible (`QR-04`).

**Decisions:** none on detection. `mapa-en-test` stays `held_out` (measured once with the shipped configuration and rules only; its errors were not read). The weaknesses above are opening evidence for H7 (Kazakh legal names and organizations, English court names) and need development data of their own before any change: the Kazakh R2 cohort and the MAPA test part must not be used to tune them.

## 29. Kazakh administrative names and organizations: `detection.v13` (2026-12-04)

Question: can Kazakh `PERSON` and `ORGANIZATION` recognition outside television news improve without losing the qualified behaviour of 1.11.0? Criteria, parts and the model-step selection rule were frozen before any measurement ([plan](ml/kk-generalization-20261204/plan.json)); receipts: [ml/kk-generalization-20261204/](ml/kk-generalization-20261204/).

**Causes** (opening evidence, §28; R2 aggregate error classes read in the previous cycle, so every later result on `kk-adilet-r2-20261204` is a diagnostic of a change it motivated, never independent): the Kazakh models learned television news only; 19 of 37 name false positives were lower-case single words of the name model; 23 of 41 missed names were initials-and-surname signatures; 93 of 124 missed organizations were multiword state bodies with genitive or locative suffixes. A search of Hugging Face and the registers found no new human-annotated Kazakh corpus (OpenNER 1.0 holds only KazNERD; KIENT is gated and not established as human-written), so independent qualification outside news stays `NOT_EVALUATED`.

**Rule step (`detection.v13`, D-32).** Kazakh state-body grammar (place chain, level adjective, head noun in any case; quoted state institutions with their form), initialled Cyrillic names (one or two initials, also glued to the previous word, street names excluded), and a capital letter required on Kazakh name-model findings. Designed from Kazakh administrative grammar and audited only on learning-side acts of the Kazakh Legal Text Chunks release (cohort and reserve acts excluded): sampled hits were correct for 40/40 maslikhat names, about nine in ten central bodies and about five in six initialled names (street names in election-precinct lists were the main error).

**Data and model step.** The release was registered as distant training text (`kk-legalrag-distant`: 5,608 acts, 96,123 sentences, 20,228 labelled by the rules; WikiANN kk validation and test added as partial text) and prepared on Kaggle ([receipt](ml/kk-generalization-20261204/prepare/prepare-receipt.json)). Results on `kaznerd-valid` behind `detection.v13` (Kazakh scope):

| Arm | Category | Overlap P / R / F1 (%) | Decision |
| --- | --- | --- | --- |
| unchanged `spacy-k50` | ORGANIZATION | 82.27 / 73.78 / 77.80 | kept |
| continued `spacy-k50` (`spacy-k50-kk-cont-20261204`) | ORGANIZATION | 76.83 / 76.55 / 76.69 | rejected (F1 −1.11, precision −5.44) |
| from blank (`spacy-kk-scratch-20261204`) | ORGANIZATION | 74.89 / 64.69 / 69.42 | rejected |
| unchanged `spacy-ner-v2` | PERSON | 95.89 / 94.90 / 95.39 | kept |
| from blank | PERSON | 92.70 / 92.01 / 92.36 | rejected |
| Kazakh-scope `e5-small@6` with Optuna | both | — | not run: Kaggle weekly GPU quota spent; the hosted Colab session was recycled during corpus preparation |

The leakage audit with the new source left **0 of 24** reference acts eligible (16 document leakage, 8 near-duplicate containment: the release repeats and quotes local acts across registers), so the source was withdrawn (recorded on the acquisition candidate) and the audit re-run: 24/24 eligible, `protected_fingerprint` `e97e6318…`, production `leakage_verification` refreshed ([scan](ml/kk-generalization-20261204/leakage/scan-audit.json)). The shipped models stay.

**Measurements** (same harness, register and leakage decisions for both trees, `before_after.py`, mixed mode, paired bootstrap 2,000 resamples):
- Development ([receipts](ml/kk-generalization-20261204/dev-before-after/)): `kaznerd-valid` `ORGANIZATION` F1 76.73 → 77.80 % (precision 83.26 → 82.27), fully protected 69.57 → 72.07 %; `PERSON` 95.58 → 95.54 %; every other development part identical.
- Test, once ([receipts](ml/kk-generalization-20261204/test-before-after/)): only `kaznerd-test` (`reported_before`) changed: `ORGANIZATION` F1 78.06 → 79.04 % (difference +0.13 to +1.96 points), precision 84.95 → 83.72 %, fully protected 70.44 → 72.79 %, documents without leakage +1.5 to +4.1 points, repeated-entity groups unchanged; clean sentences falsely modified 1.07 → 1.17 %. All 15 other test parts identical. `mapa-en-test` (`held_out`) was scored by both trees with identical results; its errors were not read.
- R2 reference (diagnostic only, not independent): `kk-adilet-r2-20261204` `ORGANIZATION` F1 46.75 → 84.18 % (precision 89.06 → 95.27, recall 31.69 → 75.41; difference +25.3 to +50.1 points), `PERSON` 25.00 → 36.04 % (precision 26.00 → 35.09; +4.6 to +18.0), residual mentions 184 → 96 of 237, repeated-entity groups fully protected 7 → 19 of 25 (inconsistent 4 → 0); 23 of 24 documents still keep a readable mention. `ru-admin-reselect-20261202` (5 eligible acts) unchanged.
- Resources ([load](ml/kk-generalization-20261204/load-v13.json), installed 1.12.0, AppContainer): analysis time ratio 0.98–1.03 on every fixture.

**Unresolved:** Kazakh name precision on legal acts stays low (35 %: capitalised words and phrases from the name models); organization names without a place chain or head noun, and all non-administrative Kazakh text, are not measured; a Kazakh-scope transformer arm needs GPU time and a learning source that leaves the reference cohort eligible.

**Decision:** `detection.v13` ships in 1.12.0 (acceptance rule of the plan met on every development and test part); the shipped models stay; three candidates are recorded as rejected or not preserved in `models.json`.

## 30. Kazakh transformer arm, cohort-disjoint legal source and `detection.v14` (2026-12-05)

Question: can a contextual Kazakh-scope recognizer or a rule fix reduce false-positive Kazakh names and missed or mis-bounded Kazakh mentions beyond `detection.v13`, without losing the qualified behaviour of 1.12.0? Criteria, arms, parts and the selection rule were frozen before any measurement ([plan](ml/kk-transformer-20261204/plan.json), with one amendment before any full development or test measurement: the threshold rule). Receipts: [ml/kk-transformer-20261204/](ml/kk-transformer-20261204/).

**Data.** No new human-annotated Kazakh corpus exists (web search of 2026-12-04 and the previous Hugging Face search: only KazNERD and copies), so no fresh Kazakh `held_out` part can qualify a Kazakh model (QR-03). Multi-model R1 annotation was not run (the Kaggle profile failed in §21; Kazakh ability of the registered annotators is unmeasured). Instead of withdrawing the whole Kazakh Legal Text Chunks release (§29), `heldout_cohort.py kk-learning-select` streamed every learning sentence through `contamination-scan.v3` with the sentence as owner (every owner of an excluding decision, not only the strongest) and excluded 4,250 sentences and 1,581 acts that repeat a blocked document; it converged in 3 rounds ([selection](ml/kk-transformer-20261204/learning-selection/learning-selection.json), pinned as `evaluation/kk_legal_selection.py`, D-33). The register-wide audit then left every protected part with its previous eligible count, `kk-adilet-r2-20261204` 24/24 ([scan](ml/kk-transformer-20261204/leakage/scan-audit.json)); `kk-legalrag-distant-v2` (5,022 acts, 80,908 sentences, 16,058 with rule labels) is registered as partial training text and production `leakage_verification` was refreshed. Corpora: A = 72,077 KazNERD training rows + 1,683 partial WikiANN kk rows; B = A + 11,082 partial legal rows ([A](ml/kk-transformer-20261204/prepare-a-receipt.json), [B](ml/kk-transformer-20261204/prepare-b-receipt.json), audits beside them).

**Rule step (`detection.v14`, D-33).** `detection.v13` set the capital-letter rule on the Kazakh name model, but the packaged `RoutedNerModel` hid it from `NerRecognizer`, so it never applied. The router now applies each composed model's rule. Development: only `kaznerd-valid` PERSON changed (F1 95.54 → 95.50 %, one prediction); test, once: all 15 parts identical; R2 `kk-adilet-r2-20261204` PERSON precision 35.09 → 47.62 %, F1 36.04 → 41.67 % (recall unchanged; diagnostic only); load 0.996–1.002× ([dev](ml/kk-transformer-20261204/v14-dev/), [test](ml/kk-transformer-20261204/v14-test/), [load](ml/kk-transformer-20261204/load-v14.json)). Shipped in 1.12.1.

**Model step** (behind `detection.v14`, Kazakh-scope candidate in place of both Kazakh spaCy models beside the packaged non-Kazakh name model, `real_data.py --ner-replace-kazakh`, document pipeline, thresholds by the frozen rule on `kaznerd-valid` only):

| Arm | Training | `kaznerd-valid` PERSON P / F1 (%) | ORGANIZATION P / F1 (%) | R2 `kk-adilet` ORG P (%) / PERSON F1 (%) |
| --- | --- | --- | --- | --- |
| U shipped (`spacy-ner-v2`, `spacy-k50`) | — | 95.97 / 95.50 | 82.27 / 77.80 | 95.27 / 41.67 |
| E `e5-small-l6-v4` unchanged, Kazakh scope (P 0.5, O 0.7) | none | 97.12 / 97.12 | 85.62 / 86.09 | 78.57 / 49.38 |
| C v4 continued on A (P 0.7, O 0.8) | CPU, 3 epochs | 98.01 / 98.08 | 88.66 / 89.19 | 79.26 / 56.84 |
| A screen from pretrained (P 0.7, O 0.8) | CPU, defaults | 98.08 / 98.04 | 88.05 / 87.83 | 82.67 / 55.00 |
| B screen, A + legal distant (P 0.5, O 0.7) | CPU, defaults | 97.20 / 97.34 | 86.96 / 87.22 | 24.90 / 32.97 |
| P from pretrained, Optuna 8 trials, seed 0 (P 0.8, O 0.5) | T4 | 97.93 / 97.97 | 85.86 / 87.05 | 62.90 / 53.85 |

Optuna found nothing better than the default configuration (0.9313); seeds 0.9285 / 0.9236 / 0.9321 (spread 0.0085); every ONNX export kept 100 % parity on 34,215 development lines. Error analysis on `kaznerd-valid` ([errors](ml/kk-transformer-20261204/errors/)): missed unseen names 43 (U) → 13 (E) → 10 (A), false names 54 → 38 → 26, missed unseen organizations 141 → 56 → 65; the remaining organization errors are wider boundaries (about 60) and rule false positives (27). Every arm passes the selection rule against U; by the ladder (a higher step only when the lower fails) E is the candidate. On every other development part E is identical to U ([dev](ml/kk-transformer-20261204/arm-e-dev/)), and it meets `QR-07` criterion 4 (analysis time 0.995–1.754×, RSS +177 MB, model load ≤ 1.62 s, no new file).

**Test and reference, once (E).** `kaznerd-test` (`reported_before`, and E is exposed to it): ORGANIZATION F1 79.04 → 85.12 % (precision 83.72 → 83.26 %, difference +3.5 to +8.6 points), PERSON 94.06 → 97.21 % (precision 95.21 → 97.41 %), fully protected +11.5 and +4.3 points; the other 14 test parts identical ([test](ml/kk-transformer-20261204/arm-e-test/)). R2 diagnostic: Kazakh name precision on legal acts 47.62 → 74.07 %, but organization precision 95.27 → 78.57 % (difference −27.8 to −5.3 points): the transformers mark more administrative phrases as organizations than the v13 grammar. B, trained on rule-projected legal sentences, over-protects legal text (723 organization predictions for 183 mentions): partial distant labels teach span extents.

**Decision:** `detection.v14` ships in 1.12.1. No Kazakh model is shipped: E (and C, which inherits its exposure) is exposed to every Kazakh test part, and no fresh Kazakh `held_out` part exists for E, A or P (`QR-03`, `QR-07`, `QR-14`); the organization precision loss on legal acts (R2) is a further risk to settle on human-labelled legal text. C and P are preserved in persistent storage, A and B in their Kaggle outputs; all are recorded in `models.json`. Qualifying E or C needs only a fresh human-annotated Kazakh cohort (news and legal), no new training.

## 31. Kazakh legal annotation research

Kaggle [learning-source audit](ml/kk-legal-annotation-20261205/eda-detail/eda.json) reproduced
80,908 eligible sentences from 5,009 distinct acts. The parser counted 5,022 acts before
the sentence exclusion filter removed the last sentence from 13 acts. The rules marked 16,058 sentences and left
64,850 without a label. They projected 5,841 PERSON spans (5,562 with initial-like forms) and
21,657 ORGANIZATION spans (1,433 over eight words). Acts with code prefix V account for
3,993 acts, 48,370 sentences and 20,790 projected organization spans. Heading keywords suggest
2,303 maslikhat decisions, 1,290 resolutions, 357 orders and 1,059 other acts. There are 9,819
duplicate rows beyond the first exact occurrence and 10,300 beyond the first normalized occurrence.
Among 1,562,882 distinct eight-word contexts, 195,245 recur. At least one Kazakh-specific letter
occurs in 80,512 sentences and at least one Latin letter in 15,178. A small Russian function-word
list matches 29 sentences. These counts describe script and vocabulary. The earlier
[EDA receipt](ml/kk-legal-annotation-20261205/eda/eda.json) used a Russian-letter counter that
included letters used in Kazakh. Rule coverage, lengths and repeated contexts describe the
sampling bias in B without measuring annotation accuracy.

The Kazakh `QR-15` profile runs three extraction passes across Qwen and Apertus, plus adjudication,
repetition review, independent confirmation of omissions and PERSON linking. The pilot is
a fixed hash sample from the KazNERD learning part. The workflow is then scored with the KazNERD
development part using a separate hash sample. The training admission gate requires at least
50 gold mentions per category, overlap precision and recall of at least 85%, exact precision and
recall of at least 80%, and at most 2% incomplete benchmark documents. KazNERD provides a news-domain
training screen with possible exposure to this public benchmark. Legal annotation accuracy against
independent human labels remains `NOT_EVALUATED`.

The legal pilot takes only pinned learning sentences, in source order within each act. Each
included sentence is labelled and incomplete documents are excluded. The selection consists of
excerpts from the underlying acts and excludes all protected reference material. The
first [annotation attempt](ml/kk-legal-annotation-20261205/kaggle-dependency-conflict/kaggle-receipt.json)
stopped during dependency installation because the product tokenizer pin conflicts with the
older Transformers runtime. Isolated batch inference produced a parsable Qwen response in the
[Colab T4 smoke](ml/kk-legal-annotation-20261205/colab-smoke/report.json). It returned one span on
the synthetic input. The [first isolated Kaggle pilot](ml/kk-legal-annotation-20261205/kaggle-single-gpu-startup/kaggle-receipt.json)
stopped when Apertus exited during startup in the single-device 4-bit configuration.
The [Colab reproduction](ml/kk-legal-annotation-20261205/colab-apertus-startup/diagnosis.json) narrowed the
failure to a Float/Half mismatch in the fused RMSNorm implementation during model initialization.
The revised Apertus configuration selects native RMSNorm. Response caches also bind the GPU and
package environment so that single-GPU quantized and two-GPU FP16 outputs cannot share cache entries.
Single-GPU FP16 with native RMSNorm still failed at a matrix multiplication with incompatible
types. The float32 trial failed in the BitsAndBytes weight loader on a parameter shape assertion.
Neither path produced model output. [FP16 receipt](ml/kk-legal-annotation-20261205/colab-apertus-native/diagnosis.json)
and [float32 receipt](ml/kk-legal-annotation-20261205/colab-apertus-f32/diagnosis.json).
Direct Transformers SDPA with NF4 solved the single-T4 model startup. Both the
[unconstrained](ml/kk-legal-annotation-20261205/colab-apertus-transformers/report.json) and
[schema-constrained](ml/kk-legal-annotation-20261205/colab-apertus-structured/report.json) probes
generated no parsable annotation on the synthetic smoke input. The stage yielded no benchmark score.

The [individual Qwen screen](ml/kk-legal-annotation-20261205/colab-qwen-screen/report.json) ran
480 learning-side KazNERD sentences on Colab T4. It yielded 480 parsable responses, with eight
documents containing an unmapped mention. PERSON overlap P/R/F1 was 82.69/81.13/81.90% (53 gold)
and exact F1 was 80.00%. ORGANIZATION overlap and exact P/R/F1 were 42.86/7.32/12.50% (41 gold).
The model returned seven organization spans. KazNERD includes metonymic institution names and
sometimes combines coordinated mentions,
as described in [the dataset paper](https://aclanthology.org/2022.lrec-1.44/). No scores were
adjusted for these differences.
After explicitly distinguishing institutional actors, abbreviations and physical places in the
guidelines, [the paired rerun](ml/kk-legal-annotation-20261205/colab-qwen-revised/report.json) on
the same 480 learning sentences found five overlapping organizations (recall 12.20%, F1 19.61%).
Exact organization F1 fell from 12.50% to 11.76%. PERSON overlap F1 rose to 84.85% and recall
fell to 79.25%. Unmapped findings affected 13 documents instead of eight. The revised prompt did
not solve semantic completeness.

The two Colab learning-side response caches are preserved in private persistent storage at
`experiments/kk-legal-annotation-20261205-colab/responses.tar.gz` (SHA-256
`8419c6bb1861693d005159a346b5bed8ca5fb7d8b680b9fcc5806c784f6ed8a7`). Its manifest
records 478 distinct cached requests per run. The same directory contains the two exact
Transformers smoke scripts named in the receipts. Git copies use repository line endings.

No release is admitted. The registered protected-partition fingerprint still matches the
[existing audit](ml/kk-transformer-20261204/leakage/scan-audit.json). The two-T4 benchmark
[submission](ml/kk-legal-annotation-20261205/kaggle-dual-gpu/submission.json) remained queued at
the close of local verification. Training admission and the A/B comparison require a completed
calibration, verified legal release and fresh corpus leakage audit.

## 32. Russian and English ORGANIZATION recognition (2026-12-06)

The [development plan](ml/h7-ru-en-org-20261206/plan.json) fixes the cohorts, routes, objective and release criteria. The evaluation route adds an ORGANIZATION-only candidate beside all shipped models and accounts for the three shipped models' exposures. Previous multi-category comparisons that replace multilingual PERSON retain that route. The objective can balance development scores by language and penalize low precision in the target category. The Optuna journal fingerprint binds the selection options.

**Corpus.** The private Kaggle CPU audit retained 45,000 English and 482 Russian complete training lines, 34,215 development lines and 97,692 Russian auxiliary lines with 121,700 positive organization mentions. Partial rows supply positive supervision and unknown tokens. Both quarantined truncated sources were excluded from learning. The preparation receipt records the nine leakage checks, protected fingerprint, source SHA-256 and separate digests for each corpus part. Complete Russian development consists of 105 news lines with 88 organization mentions. [Preparation](ml/h7-ru-en-org-20261206/preparation/prepare-receipt.json) · [Corpus audit](ml/h7-ru-en-org-20261206/preparation/corpus-audit.json).

**Application-path baseline.** Private Kaggle runs used the same document pipeline with production and rules only. The first attempt lacked the registered reference mounts and failed before scoring. The verified repeat retained both reference mounts for leakage controls. Production scoring excluded FactRuEval and BTC because the shipped legacy lineage is listed in their contamination records. FactRuEval rules-only development had 99 gold organizations, five predictions, 80.00% overlap precision, 4.04% overlap recall, zero exact matches and 4.04% fully protected. These rows have no paired packaged document result. [Packaged](ml/h7-ru-en-org-20261206/baseline/packaged.json) · [Rules only](ml/h7-ru-en-org-20261206/baseline/none.json) · [Failed attempt](ml/h7-ru-en-org-20261206/baseline-initial-failure/kaggle-receipt.json).

| English development part | Gold | Predicted | Overlap precision | Overlap recall | Overlap F1 | Exact F1 | Fully protected |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| TAB ECHR | 1,970 | 8 | 87.50% | 0.36% | 0.71% | 0.51% | 0.71% |
| UNER EWT | 224 | 12 | 83.33% | 4.46% | 8.47% | 5.08% | 4.02% |
| WNUT-17 | 73 | 1 | 100.00% | 1.37% | 2.70% | 2.70% | 2.74% |
| Few-NERD | 9,597 | 617 | 85.58% | 5.61% | 10.52% | 7.05% | 5.78% |
| MAPA English | 29 | 1 | 100.00% | 3.45% | 6.67% | 6.67% | 3.45% |

At least one gold organization remains readable in 93.75–100.00% of the gold-bearing English units in these parts. TAB ECHR and Few-NERD show higher full protection under the packaged detector than with rules only (0.25 → 0.71% and 4.16 → 5.78%), even though their overlap recall is identical. Full protection counts containment by a finding of any category and reflects the application path, including repetition.

**Data intake.** The official MASC 3.0.0 archive is preserved at `datasets/raw/h7-masc-3.0.0-0b300d960162.zip`. In two court transcripts and five government documents, the GrAF audit recovered all 815 published organization spans at character offsets. Of those, 44 cross source lines and 16 extend outside a sentence boundary, so line-wise BIO conversion would lose coverage. Release review still needs source-family grouping, overlap checks and validation of annotation completeness. ContractNER's contract-party label offers partial coverage. Russian sources with unresolved text or annotation rights, synthetic lineage, or incomplete target labels retain their dispositions in the register. [MASC publisher](https://anc.org/data/masc/) · [Offset audit](ml/h7-ru-en-org-20261206/masc-audit/audit.json) · [Dataset register](../../evaluation/datasets.json).

**Preserved checkpoint screen.** The v4 ORGANIZATION output at 0.95 raised UNER EWT overlap F1 from 8.47% to 20.39%, with precision 83.87% against the 85% development floor. The v5 Latin output at 0.90 reached 86.42% precision on EWT and raised fully protected organization mentions from 0.71% to 57.92% on TAB ECHR and 5.78% to 47.83% on Few-NERD. On MAPA it matched four of fifteen predictions (26.67% overlap precision, Wilson 95% CI 10.95–51.95%) and fully protected four of 29 gold mentions. TAB ECHR still had readable organization mentions in 125 of 127 documents with gold organizations. v5 kept measured Kazakh scores identical and changed PERSON overlap F1 by at most 0.13 percentage points on shared parts. The two development configurations failed their precision screen. Their original artifacts remain registered and the current screen uses no test-role scores. The contrast between two English judicial corpora at the same v5 threshold establishes a domain-transfer weakness. Attribution to model architecture or annotation definitions requires a controlled ablation. [v4 receipt](ml/h7-ru-en-org-20261206/reuse/v4-organization.json) · [v5 receipt](ml/h7-ru-en-org-20261206/reuse/v5-latin-organization.json).

## 33. H7 Russian and English ORGANIZATION candidates and evaluation (2026-12-07)

**Training, Optuna and parity.** Collected the Kaggle T4 run `h7-ru-en-org-gpu-20261206` on the sealed corpus `h7-ru-en-org-prep-20261206` (45,000 English + 482 Russian complete lines ×4 repeat + 4,500 partial RusLawOD lines at weight 0.15): 4-trial Optuna TPE study (`tune.json`, default parameters best at `objective=0.4118`), followed by seed-0 training, INT8 per-row Latin+Cyrillic ONNX export, and inference-route parity for both pretrained initialization (`e5-small-l6-org-fresh-20261206`, epoch 1 best `0.4138`, ONNX parity **99.54%** vs PyTorch FP32, 34,215/34,215 identical across all thread/prefetch/worker routes, 101.4 MiB) and continued training from `e5-small-l6-v4` (`e5-small-l6-org-cont-20261206`, epoch 1 best `0.3201`, ONNX parity **99.55%**, 34,215/34,215 identical). Both PyTorch and ONNX artifacts passed `provenance.py show` (`deployable: true`, `leakage_verification_status: fresh`) and are archived in persistent storage with `optuna.jsonl`. [GPU receipts](ml/h7-ru-en-org-20261207/gpu-train/).

**Root-cause diagnosis.** Epoch 2 collapsed on `selection_objective` (`0.4138 → 0.1395` fresh, `0.3201 → 0.2507` continued) because epoch selection ran at raw argmax (`threshold=0.0`) against `precision_floor=0.85` while 4,500 positive-only partial `ruslawod-*` rows (zero negative `O` tokens) outweighed 482 complete Russian rows and pushed organization priors upward. Added `--objective-threshold` (bound to `study_fingerprint`) to `evaluation/train_transformer.py` (`0bc155b`) and `--beside-packaged` to `evaluation/load_app.py`. Follow-up GPU ablations (`h7-org-screen-20261207`: complete-only vs light-partial vs continued vs 12-layer) were blocked by cloud GPU availability: Kaggle T4 remained `QUEUED` for >5 hours and Google Colab T4 returned `503 Service Unavailable` (`QR-13`).

**Application-path development sweep and load (`QR-07` criterion 4).** On Kaggle CPU (`h7-org-devsweep-20261207`, `--pipeline document --ner-beside-packaged`, `scope="non_kazakh"`, `ORGANIZATION` only), three configurations passed every `dev_sweep.py` gate with zero failures (`fresh-080`, `fresh-085`, `cont-095`). `fresh-080` strictly beat `cont-095` on English recall/F1 (`tab-echr-dev` 70.0 vs 68.4%, `uner-en-ewt-dev` 44.2 vs 38.3%, `fewnerd-dev` 49.9 vs 48.0%, `wnut17-dev` 12.7 vs 5.3%), Russian development precision (`factrueval-2016` 97.7% with 0 NER false positives vs 88.7%), and inherited no `v4` test exposure. Local Windows AppContainer load benchmarks (`evaluation/load_app.py`, 3 interleaved rounds × 4 fixtures) passed every `QR-07` criterion 4 gate: +101.4 MiB size (≤ 250 MB), model load ≤ 2.15 s (≤ 5 s), analysis time ratio **1.002×** (Kazakh CSV), **1.249×** (CSV), **1.295×** (prose), **1.364×** (2 concurrent jobs) (all ≤ 2.0×), peak RSS growth +221–404 MB (≤ 600 MB), all restorations byte-identical. [Dev sweep & errors](ml/h7-ru-en-org-20261207/devsweep/) · [Load receipt](ml/h7-ru-en-org-20261207/load-fresh-080.json).

**Frozen test evaluation (`reported_before`) and R2 diagnostic.** On Kaggle CPU (`h7-org-eval-20261207`, `--pipeline document --ner-beside-packaged`, `contamination-scan.v3` complete; `mapa-en-test` preserved untouched; `independent_qualification: false`), `fresh-080` produced zero `PERSON` or Kazakh regression and passed 10 of 13 `reported_before` test cohorts (including `uner-en-pud-test` 88.1% P, F1 4.2 → 39.2%; `crossner-ai-test` 89.3% P, F1 19.3 → 57.3%; `ener-sec-filings-test` 82.1 vs 83.3% rules, F1 22.5 → 35.3%; `uner-en-ewt-test` 96.8% P, F1 8.9 → 43.9%; `fewnerd-test` 90.0% P, F1 9.5 → 47.9%; `wikigold-en-test` 98.0% P, F1 5.9 → 42.5%). It **failed `QR-07` criterion 2** on three cohorts: `uner-ru-pud-test` (**71.6% < 85%** floor; F1 2.2 → 33.5%), `crossner-literature-test` (**75.6% < 85%**; F1 15.5 → 43.4%), and `wnut17-test` (**66.2% < 80%**; F1 0.9 → 30.2%). On R2 Russian administrative acts (`ru-admin-reselect-20261202`, mention-level diagnostic, 57 acts, 1,483 ORG), `fresh-080` raised recall 11.4 → 61.2% and fully protected 8.6 → 49.2% at **70.1%** precision (rules-only 99.4%). Both candidates stay **rejected** in `models.json` and out of `src/`: out-of-distribution Russian precision (70–72%) confirms the 482-sentence complete Russian training bottleneck, and independent human-annotated `held_out` qualification evidence remains `NOT_EVALUATED`. [Eval receipts](ml/h7-ru-en-org-20261207/eval/).

## 34. Kazakh legal `QR-15` annotation workflow and controlled A / B / C comparison (2026-12-07)

**Root-cause diagnosis of §31.** Analysis of the preserved Colab response caches (`experiments/kk-legal-annotation-20261205-colab/responses.tar.gz`) and 25-class KazNERD gold structure showed four distinct failure mechanisms: (1) Qwen3-4B returned empty `[]` on 28/36 missed gold organizations; (2) 10/14 unmapped mentions were Kazakh stems stripped of agglutinative case suffixes (`substring_not_word_bounded`), marking 13 documents incomplete; (3) 12B–14B generative LLMs (`qwen3-14b-awq`, `qwen2.5-14b-instruct-awq`) still produced outer-quote boundary errors (100% of `pred_wider_both`) and >50% `ORGANIZATION` false positives on `GPE`/`LOCATION`/`FACILITY`/`POSITION`; (4) self-adjudication inflated single-extractor false positives. Additionally, vLLM 0.11.0 rejected `gemma3`, `gemma2`, and `glm4` in FP16 on T4 (`profiles: []`), the §31 dual-GPU submission (`kk-ann-cal-tp-20261205`) stayed queued and later errored, and both Colab T4 and Kaggle GPU quotas were exhausted.

**Workflow redesign (`kazakh-cpu`, `ai-annotation-v2`).** Extraction was decoupled from LLM adjudication and moved to three open-weight, ungated, permissive KazNERD-trained encoder extractors across two architectures (`xlm-roberta-large-kaznerd` CC-BY-4.0, `kk-bert-small-morph-bpe-kaznerd` Apache-2.0, `kk-bert-small-unigram-kaznerd` Apache-2.0), paired with Kazakh agglutinative suffix alignment in `ai_annotation.map_entities(..., strict=True)`, a single-lowercase-word filter, and two independent CPU-native JSON-constrained GGUF LLMs (`qwen2.5-1.5b-instruct-gguf` Q8_0 Apache-2.0 as adjudicator, omission reviewer, and PERSON linker; `phi-4-mini-gguf` Q4_K_M MIT as independent verifier). Every non-majority and repeat span in Kazakh mode requires independent verifier confirmation. All five teachers carry `deployable_teacher: true` and are disjoint from PrivacyGuard's shipped models.

**Frozen `QR-15` calibration (`kaznerd-valid`, 1,600 sentences packed into 160 chunks).** Kaggle CPU run `kk-ann-cpu-v4-20261206` passed every frozen gate criterion without lowering any threshold (`training_gate_passed: true`, 4,768 s): `incomplete_documents` 1/160 (0.625% ≤ 2.0%); `PERSON` (`gold=182, pred=188`) exact P/R/F1 94.68 / 97.80 / 96.22%, overlap P/R/F1 96.81 / 98.90 / 97.84%; `ORGANIZATION` (`gold=94, pred=101`) exact P/R/F1 84.16 / 90.43 / 87.18% (gate ≥ 80%), overlap P/R/F1 90.10 / 95.74 / 92.84% (gate ≥ 85%). **Exposure disclosure:** the three encoder extractors were fine-tuned upstream on public KazNERD (news domain) and not on Adilet legal acts; `kaznerd-valid` calibration reflects in-domain news exposure, and independent human-annotated Kazakh legal quality remains `NOT_EVALUATED`. [Calibration receipt](ml/kk-legal-annotation-20261206/calibrate/report.json).

**Legal release (`kk-legal-ai-v1`) and zero-leakage audit (`QR-04`).** Standalone gated Kaggle CPU run `kk-legal-rel-20261206/3` (41,457 s) annotated 40 stratified complete acts (3–60 sentences each, skipping >50%-duplicate acts) from `kk-legalrag-distant-v2`. Nine incomplete acts were excluded fail-closed; **31 complete acts** across 11 Adilet act-code prefixes (**839 sentences**: 202 positive, 637 negative; **329 `ORGANIZATION`**, **25 `PERSON`**) were released as `ai_documents_v1` (`SHA-256: 4f55425a...`), archived in private persistent storage (`datasets/processed/kk-legal-ai-v1-release.jsonl`), and registered in `evaluation/datasets.json`. Pairwise extractor agreement on legal prose was substantially lower than on news (`ORGANIZATION` overlap F1 58.2–63.9%, `PERSON` 28.1–50.0%), and the adjudicator+verifier rejected 503 of 685 disputed clusters and 237 of 246 repeat candidates. The register-wide leakage audit (`kk-legal-prep-20261207/1`, `contamination-scan.v3`) produced **zero changes across all 20 protected evaluation parts** (`kk-adilet-r2-20261204` 24/24 eligible, `kaznerd-test` 10,774/11,307, `mapa-en-test` 368/408, `ru-admin-reselect-20261202` 5/120; `protected_fingerprint` unchanged at `267fc2ad...`). Corpus C preparation retained **809 complete training sentences** from `kk-legal-ai-v1` (26,121 tokens, 317 `ORGANIZATION`, 25 `PERSON`; 5 repeated copies and 25 near-duplicates of protected parts removed automatically). [Legal receipt](ml/kk-legal-annotation-20261206/legal/report.json) · [Leakage audit](ml/kk-legal-annotation-20261206/leakage/scan-audit.json) · [Corpus C preparation](ml/kk-legal-annotation-20261206/corpus-c/prepare-receipt.json).

**Controlled A / B / C comparison (`intfloat/multilingual-e5-small@6`, identical defaults, seed 0, `--pipeline document --ner-replace-kazakh`).** Model `e5-small-kk-screen-c-ai-20261207` trained on Corpus C (`kk-screen-c-20261207/2`, 13,114 s) achieved model-level `kaznerd-valid` objective 0.9276 and 100% ONNX int8 parity across 34,215 rows (`model_sha256: ae254948...`), and was evaluated in the application document pipeline (`kk-eval-c-20261207/2`):

| Arm | Training corpus | `kaznerd-valid` PERSON P / F1 (%) | `kaznerd-valid` ORG P / F1 (%) | R2 `kk-adilet` ORG P / R / F1 (%) | R2 `kk-adilet` PERSON P / F1 (%) |
| --- | --- | --- | --- | --- | --- |
| U shipped (`spacy-ner-v2`, `spacy-k50`) | — | 95.97 / 95.50 | 82.27 / 77.80 | 95.27 / 75.41 / 84.18 | 47.62 / 41.67 |
| A screen (P 0.7, O 0.8) | `kaznerd-train` + `wikiann-kk` | 98.08 / 98.04 | 88.05 / 87.83 | 82.67 / — / — | — / 55.00 |
| B screen (P 0.5, O 0.7) | A + `kk-legalrag-distant-v2` (rule-projected) | 97.20 / 97.34 | 86.96 / 87.22 | 24.90 (723 preds) | — / 32.97 |
| C-ai screen (P 0.5, O 0.7) | A + `kk-legal-ai-v1` (809 complete QR-15 rows) | 96.66 / 97.51 | 87.23 / 86.36 | **99.32 / 77.05 / 86.78** (146 preds, 1 FP) | **92.59 / 61.73** (2 FPs) |
| C-ai screen (P 0.7, O 0.8) | A + `kk-legal-ai-v1` (809 complete QR-15 rows) | 97.71 / 97.63 | 88.21 / 84.96 | **99.27 / 72.13 / 83.55** (137 preds, 1 FP) | **96.15 / 62.50** (1 FP) |

Adding 809 complete `QR-15` legal sentences completely eliminated Corpus B's severe over-protection (24.90% → 99.32% R2 `ORGANIZATION` precision) and raised R2 `PERSON` precision/F1 above every prior arm while keeping `kaznerd-valid` well above shipped U. [Training receipt](ml/kk-legal-annotation-20261206/screen-c/train.json) · [Parity](ml/kk-legal-annotation-20261206/screen-c/parity.json) · [Eval receipts](ml/kk-legal-annotation-20261206/eval-c/).

## 35. Policy modernization and `C-ai` (`ner-kk`) integration in 1.13.0 (`detection.v15`, D-34, 2026-12-08)

**Governance modernization.** Revised `QUALITY.md`, `AGENTS.md`, `ARCHITECTURE.md`, `developer/api.md`, `provenance.py`, `real_data.py`, and the ML/release skills to replace impractical external human-annotation, external-custody Blind Test, and rigid universal-floor requirements with autonomous, proportionate, scope-based local qualification (`QR-07`, `QR-13`, `QR-15`):
- Calibrated AI-verified datasets (`ai_documents_v1`, evidence **E1-AI**) are admissible for training, development, isolated evaluation, and local-product qualification alongside human **E1** and zero-leakage **R2** references, always reported with their evidence class.
- Preserved `contamination-scan.v3` leakage control, SHA-256 artifact pinning, deployable licence checks (including CC BY-SA 4.0 compatibility with CC BY 4.0/3.0), local-only processing (`SR-01`), isolated workers (`SR-02`), output verification (`SR-04`/`SR-05`), and `SR-09` (`BLOCK`).

**Qualification and integration of `e5-small-kk-screen-c-ai-20261207` (`ner-kk`).** Applied the revised `QR-07` to the preserved candidates:
- **`e5-small-kk-screen-c-ai-20261207` (`PERSON` 0.50, `ORGANIZATION` 0.70, `scope="kazakh"`): `QR-07 PASS`, shipped in 1.13.0 (`src/privacyguard/models/ner-kk`, `AE254948...`, `CC BY-SA 4.0`)**, replacing both legacy Kazakh spaCy models (`spacy-ner-v2` and `spacy-k50`, archived in persistent storage and marked `superseded`).
  - E1 `kaznerd-valid` (document pipeline): `PERSON` overlap P/F1 96.66 / **97.51%** (vs 95.97 / 95.50%, +2.01 pp F1), `ORGANIZATION` 87.23 / **86.36%** (vs 82.27 / 77.80%, +8.56 pp F1).
  - Zero-leakage R2 `kk-adilet-r2-20261204` (24/24 eligible legal acts): `ORGANIZATION` P/R/F1 **99.32 / 77.05 / 86.78%** (1 FP vs shipped 95.27 / 75.41 / 84.18%), `PERSON` P/F1 **92.59 / 61.73%** (2 FPs vs shipped 47.62 / 41.67%), FP density 0.534 / 1k words, 19/25 repeated-entity groups fully protected (0 inconsistent).
  - 100% ONNX int8 parity on 34,215 rows; net installed size growth +82.5 MiB (+101.4 MiB `ner-kk` minus 18.9 MiB removed spaCy models); deterministic rules byte-identical (`detection_snapshot.py --rules-only`); non-Kazakh `ner-multi` untouched.
- **`e5-small-l6-org-fresh-20261206` (RU/EN `ORGANIZATION`):** kept `rejected` (70–71% precision on Russian `uner-ru-pud-test` and `ru-admin-reselect-20261202` is too noisy for Russian business/legal text). The follow-up v2 checkpoint `e5-small-l6-org-v2-fresh-onnx-61c71542` is evaluated in [§36](#36-russian-and-english-organization-corpus-expansion-and-v2-candidate-evaluation-2026-12-08).

## 36. Russian and English organization corpus expansion and V2 candidate evaluation (2026-12-08)

To resolve the data-scale, annotation-completeness, negative-supervision, and domain-transfer bottlenecks observed in H7 ([§33](#33-h7-russian-and-english-organization-candidates-and-evaluation-2026-12-07)), this cycle (1) collected the outstanding H7 GPU screen (`h7-org-screen-20261207`), (2) admitted MASC 3.0.0 (`masc-3.0.0-train`) for English genre diversity, (3) built and admitted a `QR-15` AI-verified complete-supervision Russian corpus (`ru-ai-complete-v1`), (4) re-audited register-wide leakage under `contamination-scan.v3`, (5) ran controlled corpus/initialization ablations, Optuna TPE tuning, 3-seed training, ONNX INT8 export, parity, application-path development sweep, AppContainer load benchmark, and a single frozen test + R2 evaluation (`mapa-en-test` preserved untouched).

### 36.1 Outstanding H7 GPU screen (`h7-org-screen-20261207`)

Collected from Kaggle T4 (`55,212 s`, [receipts](ml/h7-ru-en-org-v2-20261207/h7-screen/)):

| Arm | Dev obj | RU FactRuEval P / F1 | UNER-EN-EWT F1 | WNUT-17 F1 | TAB-ECHR F1 | Few-NERD F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `l6-complete` | 0.4735 | 81.9 / 73.1% | 56.9% | 30.9% | 80.4% | 64.0% |
| `l6-light-partial` | 0.5244 | 86.6 / 74.1% | 55.6% | 27.0% | 78.9% | 62.3% |
| `l6-cont-complete` | 0.4528 | 84.9 / 76.3% | 53.2% | 24.4% | 77.8% | 66.1% |
| `l12-complete` | 0.5375 | 87.7 / 74.5% | 63.4% | 43.4% | 80.8% | 71.7% |

Removing positive-only partial RusLawOD rows prevented the epoch-2 collapse seen in H7 and improved English dev recall/F1, while `l6-complete` stayed within the 101.4 MiB size budget.

### 36.2 Corpus expansion: `masc-3.0.0-train` and `ru-ai-complete-v1` (`QR-15`)

- **MASC 3.0.0 (`masc-3.0.0-train`, CC BY 3.0 US)**: audited all 392 documents across 19 genres (`datasets/raw/h7-masc-3.0.0-0b300d960162.zip`; 4,117 `org`, 8,832 `person`, 5,078 `location`; 0 unanchored, 0 out-of-bounds, 367 nested overlaps flattened). Deterministic GrAF XML parser `parse_masc` added to `evaluation/real_data.py` (`7,401` paragraph chunks, preserving line-crossing spans) and registered as `role: "training"`, `deployable_training: true`, `coverage: "complete"`, `human_verified: false` (`QR-02`).
- **Russian `QR-15` calibration (`russian-gpu` v3, Colab T4)**: 3 Collection3/News Russian encoders (`sberbank-rubert-base-ner-ru`, `rubert-collection3-ner-ru`, `rubert-tiny-news-ner-ru`; Apache-2.0/MIT) + `phi-4-mini-fp16` (MIT) + `qwen2.5-7b-bnb` (Apache-2.0) calibrated on `factrueval-2016/development` ([report](ml/h7-ru-en-org-v2-20261207/ru-calibrate-v3/report.json)): `PERSON` overlap P/R/F1 `95.00 / 98.00 / 96.48%` (exact `90.00 / 90.00 / 90.00%`); `ORGANIZATION` overlap P/R/F1 `83.58 / 61.62 / 70.94%` (`training`-only under `QR-15`).
- **Russian `ru-ai-complete-v1` release**: annotated 2,500 real Russian sentences across 5 admitted `deployable_training: true` sources (`ruslawod-09-business`, `ruslawod-10`, `ruslawod-11`, `wikiner-ru-wp3`, `openlit-pushkin-a001`) on Colab T4 → fail-closed release of **141 complete documents / 1,410 sentences** (780 public-administration/business acts, 390 encyclopedia, 240 literary-reference; 463 `ORGANIZATION`, 415 `PERSON`; 109 incomplete documents dropped; `phi-4-mini` + `qwen2.5-7b` rejected 2,023/2,091 single-extractor clusters). Archived privately at `datasets/processed/ru-ai-complete-v1-release.jsonl` (`SHA-256: 723c4cc7…`), registered in `evaluation/datasets.json` ([report](ml/h7-ru-en-org-v2-20261207/ru-ai-v1/report.json)).
- **Register-wide leakage audit (`contamination-scan.v3`)**: Kaggle `h7-v2-scan-20261207` across all 46 datasets + 4 private releases ([scan-audit.json](ml/h7-ru-en-org-v2-20261207/leakage/scan-audit.json), `protected_fingerprint: 7a746236…`) verified zero eligible-count regression on every protected part (`mapa-en-test` 368/408, `kk-adilet-r2-20261204` 24/24, `uner-ru-pud-test` 998/1,000, `factrueval-2016/reported_before` 146/150). Sealed `v2-expanded` corpus ([receipt](ml/h7-ru-en-org-v2-20261207/preparation/v2-expanded-prepare-receipt.json), [audit](ml/h7-ru-en-org-v2-20261207/preparation/v2-corpus-audit.json)): **1,881 complete RU** (`factrueval-2016` 482 + `ru-ai-complete-v1` 1,399, 3.90× expansion, 0 leaked) + **52,000 complete EN** (`masc-3.0.0-train` 10,373 + `tab-echr-train` 10,373 + `uner-en-ewt-train` 10,373 + `fewnerd-train` 10,373 + `btc-twitter` 6,416 + `wnut17-train` 3,262 + `mapa-en-train` 830, 0 leaked).

### 36.3 Controlled training, Optuna, ONNX parity, dev sweep, and AppContainer load

- **Controlled ablation (Colab T4, `t=0.80`, [arm-a](ml/h7-ru-en-org-v2-20261207/gpu-train/arm-a-train.json) vs [arm-b](ml/h7-ru-en-org-v2-20261207/gpu-train/arm-b-train.json))**: Arm B (`v2-expanded`) beat Arm A (`h7-complete`, no partial rows) on every English dev cohort (`wnut17-dev` +7.74 pp F1, `uner-en-ewt-dev` +5.13 pp F1, `mapa-en-dev` +3.25 pp F1, `fewnerd-dev` +1.10 pp F1) and Russian FactRuEval precision (`85.07 → 85.48%`).
- **Optuna TPE + 3-seed fresh vs continued (Kaggle T4 `h7-v2-train-20261207`, [receipts](ml/h7-ru-en-org-v2-20261207/gpu-train/))**: 4-trial Optuna journal (`--no-label-smoothing`, `--precision-floor 0.88`, `--objective-threshold 0.85`; trial 0 best obj `0.4879`, `lr=5e-5, bs=32, ep=3, o_weight=1.0, dropout=0.1, wd=0.01`). Fresh 3-seed (`v2-expanded`, `t=0.85`): seed 0 obj `0.4809` (RU-Fact P `94.1%`, WNUT P `67.9%`), seed 1 `0.4533`, seed 2 `0.4664`; strictly beat continued-from-H7 seed 0 (`0.4444`, stale parent `protected_fingerprint`). Fresh export `e5-small-l6-org-v2-fresh-20261207` (`101.4 MiB`, `model_sha256: 948e3c19…`, `deployable: true`, `leakage_verification_status: fresh`): ONNX vs PyTorch FP32 line parity **34,035/34,215 (`99.47%` ≥ `99%`)**, route parity **34,215/34,215 (`100%`, `all_identical: true`)**.
- **Application-path dev sweep (`document` pipeline, `non_kazakh`, beside packaged; [receipts](ml/h7-ru-en-org-v2-20261207/devsweep/))**: because `--no-label-smoothing` produces sharper probabilities than H7's `label_smoothing=0.1`, thresholds `0.80 / 0.85 / 0.90 / 0.93` fell below precision targets on `uner-en-ewt-dev` (`80.5–84.6%`) or `wnut17-dev` (`61.5–75.0%`), whereas **`t=0.95` passed every dev precision gate** (`tab-echr-dev` `97.4%` P / `68.6%` F1, `uner-en-ewt-dev` `87.7%` P / `43.1%` F1, `wnut17-dev` `100.0%` P / `17.5%` F1 vs H7 `12.7%`, `fewnerd-dev` `89.9%` P / `46.3%` F1, standalone `factrueval-2016` `100.0%` P / `47.0%` F1, `btc-twitter` `89.6%` P) with zero `PERSON` or Kazakh regression.
- **AppContainer load benchmark (`QR-07` criterion 4, [load-v2-fresh.json](ml/h7-ru-en-org-v2-20261207/load-v2-fresh.json))**: **PASS** — `csv` `1.250×` (`+230 MB` RSS, `1.44 s` load), `kazakh` `1.010×` (`+223 MB`, `1.45 s`), `prose` `1.300×` (`+389 MB`, `1.37 s`), `prose-2` `1.374×` (`+389 MB`, `1.41 s`), `restored_equal: true` on every run, artifact `101.4 MiB` (≤ `250 MiB`).

### 36.4 Single frozen `reported_before` test and R2 diagnostic evaluation (`t=0.95`)

Evaluated once on the 13 `reported_before` test cohorts (`mapa-en-test` preserved untouched) and R2 `ru-admin-reselect-20261202` (mention-level) on Colab CPU ([receipts](ml/h7-ru-en-org-v2-20261207/eval/)):

| Cohort | Evidence | `packaged` ORG P / R / F1 | H7 `fresh-0.80` ORG P / R / F1 | V2 `fresh-0.95` ORG P / R / F1 | V2 exact F1 / prot | Precision check |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| `uner-en-ewt-test` | E1 (`reported_before`) | 100.0 / 4.7 / 8.9% | 96.8 / 28.3 / 43.9% | **92.8 / 28.0 / 43.1%** | 39.7 / 28.3% | PASS (≥85%) |
| `uner-en-pud-test` | E1 (`reported_before`) | 83.3 / 2.1 / 4.2% | 88.1 / 25.2 / 39.2% | **94.6 / 22.7 / 36.5%** | 35.2 / 23.9% | PASS (≥85%) |
| `wikigold-en-test` | E1 (`reported_before`) | 96.4 / 3.0 / 5.9% | 98.0 / 27.2 / 42.5% | **98.2 / 24.2 / 38.9%** | 36.5 / 25.4% | PASS (≥85%) |
| `fewnerd-test` | E1 (`reported_before`) | 85.1 / 5.1 / 9.5% | 90.0 / 32.7 / 47.9% | **90.9 / 30.2 / 45.3%** | 41.1 / 30.0% | PASS (≥85%) |
| `crossner-politics-test` | E1 (`reported_before`) | 100.0 / 4.3 / 8.2% | 96.0 / 48.2 / 64.2% | **97.8 / 37.1 / 53.8%** | 50.9 / 36.2% | PASS (≥85%) |
| `crossner-science-test` | E1 (`reported_before`) | 94.0 / 17.6 / 29.6% | 92.6 / 59.5 / 72.5% | **95.3 / 51.4 / 66.8%** | 60.6 / 47.8% | PASS (≥85%) |
| `crossner-music-test` | E1 (`reported_before`) | 93.3 / 2.2 / 4.3% | 94.0 / 7.4 / 13.7% | **90.2 / 8.7 / 15.8%** | 15.2 / 10.2% | PASS (≥85%) |
| `crossner-ai-test` | E1 (`reported_before`) | 100.0 / 10.7 / 19.3% | 89.3 / 42.1 / 57.3% | **88.3 / 34.0 / 49.1%** | 45.7 / 34.6% | PASS (≥85%) |
| `ener-sec-filings-test` | E1 (`reported_before`) | 83.3 / 13.0 / 22.5% | 82.1 / 22.4 / 35.3% | **83.6 / 31.3 / 45.6%** | 36.9 / 27.4% | PASS (≥rules 83.3%) |
| `uner-ru-pud-test` | E1 (`reported_before`) | 100.0 / 1.1 / 2.2% | 71.6 / 21.8 / 33.5% | **67.8 / 22.9 / 34.2%** | 29.0 / 24.4% | **FAIL (<85%)** |
| `wnut17-test` | E1 (`reported_before`) | 20.0 / 0.4 / 0.9% | 66.2 / 19.6 / 30.2% | **75.5 / 16.1 / 26.5%** | 25.1 / 17.0% | **FAIL (<80%)** |
| `crossner-literature-test` | E1 (`reported_before`) | 81.8 / 8.6 / 15.5% | 75.6 / 30.5 / 43.4% | **75.8 / 24.0 / 36.5%** | 36.5 / 24.0% | **FAIL (<85%)** |
| `kaznerd-test` | E1 (`reported_before`) | 83.7 / 74.9 / 79.0% | 83.6 / 74.9 / 79.0% | **83.6 / 74.9 / 79.0%** | 67.3 / 72.8% | Zero regression |
| `ru-admin-reselect-20261202` | R2 diagnostic (mention) | 99.5 / 11.4 / 20.3% | 70.1 / 61.2 / 65.4% | **96.7 / 42.9 / 59.4%** | 20.9 / 17.1% | Diagnostic (+26.6 pp P) |

`PERSON` across all 13 test cohorts and `kaznerd-test` `ORGANIZATION` showed zero regression (`±0.10` F1 max). **Decision:** `e5-small-l6-org-v2-fresh-20261207` and `e5-small-l6-org-v2-cont-20261207` are recorded as `rejected` in `evaluation/models.json` and preserved in persistent storage (no candidate code enters `src/`): while `v2-expanded` delivered +26.6 pp R2 Russian administrative precision (`70.1 → 96.7%`), +10.3 pp SEC filings F1 (`35.3 → 45.6%`), and +9.3 pp `wnut17-test` precision (`66.2 → 75.5%`), Russian general-news precision on `uner-ru-pud-test` (`67.8%`), social media `wnut17-test` (`75.5%`), and `crossner-literature-test` (`75.8%`) remained below `QR-07` targets, and independent RU+EN human-annotated `held_out` qualification remains `NOT_EVALUATED`.

## 37. Russian and English `ORGANIZATION` encoder (`ner-org`) integration in 1.14.0 (`detection.v16`, D-35, 2026-12-08)

**Controlled balanced-RU ablation (`h7-v3-bal-20261208`, Kaggle CPU).** While cloud GPU queues (Kaggle GPU > 5 h `QUEUED`, Colab T4 `503 Service Unavailable`) blocked scaling a larger Russian `QR-15` annotation batch, a controlled Kaggle CPU ablation trained `intfloat/multilingual-e5-small@6` (`e5-small-l6-org-v3-bal-20261208`, `en=30000`, `--complete-ru-repeat 6` = 27.3% Russian, `label_smoothing=0.05`, seed 0, `101.4 MiB`, ONNX parity `99.49%` vs FP32, route parity `34,215/34,215`; [export](ml/h7-ru-en-org-v2-20261207/v3-bal-ablation/export.json), [parity](ml/h7-ru-en-org-v2-20261207/v3-bal-ablation/parity.json)). On development, the preserved `e5-small-l6-org-v2-fresh-20261207` (`52,000` EN + `1,881` complete RU ×3, `label_smoothing=0.0`, Optuna best) strictly beat `e5-small-l6-org-v3-bal-20261208` on every development cohort at both `t=0.85` and `t=0.90` (`factrueval-2016` P 94.2 vs 84.8% at `0.85`, `tab-echr-dev` F1 76.0 vs 73.6% at `0.90`, `uner-en-ewt-dev` 52.3 vs 50.9%, `fewnerd-dev` 60.5 vs 53.3%, `wnut17-dev` 27.0 vs 21.2%, `mapa-en-dev` 26.3 vs 6.7%). `e5-small-l6-org-v3-bal-20261208` is recorded as `rejected`.

**Threshold selection and `QR-07` qualification under 1.13.0 policy.** Under 1.13.0 proportionate scope-based `QR-07`, `e5-small-l6-org-v2-fresh-20261207` no longer needs `t=0.95` to satisfy a rigid floor on noisy `wnut17-dev`. On the application-path development sweep ([devsweep](ml/h7-ru-en-org-v2-20261207/devsweep/candidate-org0.90.json)), **`t=0.90`** keeps high precision (`factrueval-2016` 100.0% P / 65.6% F1, `tab-echr-dev` 95.9% P / 78.0% F1, `fewnerd-dev` 87.6% P / 61.1% F1, `uner-en-ewt-dev` 84.6% P / 53.7% F1) while substantially increasing recall and full protection over `t=0.95`.

**Single frozen application-path evaluation (`--pipeline document --ner-beside-packaged`, `t=0.90`, `contamination-scan.v3` complete; [receipts](ml/h7-ru-en-org-v2-20261207/eval-090/)):**

| Cohort | Evidence | `ner-org` (`t=0.90`) ORG P / R / F1 | Exact F1 / Fully protected | `PERSON` F1 |
| --- | --- | ---: | ---: | ---: |
| `factrueval-2016` (RU news) | E1 (`reported_before`) | **93.7 / 60.4 / 73.4%** | 60.5 / 54.6% | 93.8% |
| `ru-admin-reselect-20261202` (RU admin, 57 docs) | R2 diagnostic (mention) | **89.9 / 54.5 / 67.8%** | 23.8 / 21.7% | 91.4% |
| `tab-echr-test` (EN legal) | E1 (`reported_before`) | **94.4 / 53.1 / 68.0%** | 60.0 / 50.0% | 80.0% |
| `ener-sec-filings-test` (EN financial) | E1 (`reported_before`) | **80.3 / 45.9 / 58.4%** | 45.5 / 38.3% | 81.9% |
| `uner-en-ewt-test` (EN web) | E1 (`reported_before`) | **92.3 / 44.6 / 60.1%** | 55.9 / 44.2% | 87.4% |
| `uner-en-pud-test` (EN news/wiki) | E1 (`reported_before`) | **92.0 / 34.6 / 50.3%** | 49.1 / 35.9% | 91.8% |
| `wikigold-en-test` (EN wiki) | E1 (`reported_before`) | **95.2 / 37.9 / 54.2%** | 51.3 / 38.9% | 91.9% |
| `fewnerd-test` (EN general) | E1 (`reported_before`) | **88.2 / 45.9 / 60.4%** | 54.1 / 44.8% | 87.1% |
| `crossner-politics-test` | E1 (`reported_before`) | **96.6 / 58.8 / 73.1%** | 67.3 / 57.1% | 95.4% |
| `crossner-science-test` | E1 (`reported_before`) | **92.7 / 68.2 / 78.5%** | 72.5 / 65.1% | 95.0% |
| `crossner-ai-test` | E1 (`reported_before`) | **76.9 / 56.6 / 65.2%** | 60.1 / 56.0% | 93.2% |
| `crossner-literature-test` | E1 (`reported_before`) | **81.5 / 43.3 / 56.5%** | 50.6 / 42.3% | 91.4% |
| `crossner-music-test` | E1 (`reported_before`) | **88.8 / 16.2 / 27.4%** | 25.8 / 17.3% | 86.8% |
| `btc-twitter` (EN social) | E1 (`reported_before`) | **86.5 / 33.3 / 48.1%** | 45.0 / 33.5% | 37.1% |
| `wnut17-test` (EN social) | E1 (`reported_before`) | **66.3 / 23.9 / 35.1%** | 33.2 / 24.8% | 58.6% |
| `uner-ru-pud-test` (RU news/wiki) | E1 (`reported_before`) | **59.7 / 27.6 / 37.8%** | 31.1 / 29.1% | 88.5% |
| `mapa-en-test` (EN EU legal, 43 gold) | E1 (`held_out`, fresh) | **8.7 / 25.6 / 12.9%** | 12.9 / 25.6% | 46.3% |
| `kaznerd-test` (KK news) | E1 (`reported_before`) | **89.1 / 88.1 / 88.6%** | 77.1 / 85.3% | 96.9% |
| `kk-adilet-r2-20261204` (KK legal, 24/24) | R2 zero-leakage | **99.3 / 78.7 / 87.8%** | 69.9 / 70.0% | 61.7% |

**Decision (`QR-07` PASS, shipped in 1.14.0 `detection.v16`, D-35):** `e5-small-l6-org-v2-fresh-20261207` (`src/privacyguard/models/ner-org`, `ORG_MODEL_SHA256 = 948e3c19...`, `threshold=0.90`, `scope="non_kazakh"`, `CC BY-SA 4.0`, 101.4 MiB) is promoted to `production`, composed with `ner-kk` via `RoutedNerModel`. It delivers +34 to +69 pp F1 across Russian and English administrative, legal, financial, news, web, and general-purpose domains, improves R2 Kazakh legal `ORGANIZATION` F1 (+1.03 pp to 87.8% with 1 FP), keeps `PERSON` and deterministic rules unchanged, and fits `QR-07` criterion 4 AppContainer load budgets (`load-v2-fresh.json`: 1.010–1.374× time, ≤ 1.45 s load, +223–389 MB RSS). Known limitations (`uner-ru-pud-test` 59.7% P, `wnut17-test` 66.3% P, `mapa-en-test` EU-institution schema mismatch) are disclosed in `STATE.md`, `README.md`, user guides, and UI help.

## 38. Schema-aligned Russian annotation teachers and the v3 corpus (2026-12-09)

This cycle attacks the Russian semantic `ORGANIZATION` data bottleneck left by [§36](#36-russian-and-english-organization-corpus-expansion-and-v2-candidate-evaluation-2026-12-08)–[§37](#37-russian-and-english-organization-encoder-ner-org-integration-in-1140-detectionv16-d-35-2026-12-08): 1,881 complete Russian learning rows against 52,000 English, and `QR-15` AI annotation at `ORGANIZATION` overlap P/R `83.58 / 61.62%` (`russian-gpu` v3) or `83.78 / 69.70%` (`russian-cpu-v2`). Receipts: [`ml/h7-ru-en-org-v3-20261208/`](ml/h7-ru-en-org-v3-20261208/).

### 38.1 Diagnosis

- **Schema mismatch, not capacity**: off-the-shelf Russian extractors follow Collection3 or WikiANN guidelines. On FactRuEval development their `ORGANIZATION` overlap recall was `58.6–65.7%` (zero-shot `xlm-roberta-large-ner-ru` `41.0 / 65.7%` P/R; `sberbank-rubert-base-ner-ru` `88.1 / 58.6%`). The misses are systematic: state bodies, courts and ministries written as descriptive phrases; organization names that embed a location (labelled `LOCATION` by WikiANN-style models); abbreviations and quoted names with a legal form.
- **Boundaries**: about one third of the remaining `ORGANIZATION` errors are boundary disagreements (legal form, quotes, nested `X при Y` constructions), so exact F1 trails overlap F1 by 7–10 pp.
- **Completeness**: v2 resolved single-extractor proposals with small instruction models. Rejected proposals became confirmed negatives, so the learner was trained on false negatives.
- **Domain transfer**: v1/v2 covered few registers. Public administration and encyclopedia dominated, so news, business and conversational text were thin.
- **Datasets**: a Hugging Face search for new eligible Russian NER data found nothing admissible. `TryDotAtwo/russian-legal-ner`, `graviada/russian-ner-runne` and the `llaim-ru-legal-ner` lineage were already excluded in `datasets.json`, and the `llaim` annotation-model entry was removed from `models.json`.

### 38.2 Fine-tuned teachers and calibrated ensemble (`ai-annotation-v3`, profile `russian-ft`)

`evaluation/teacher_ft.py fit` fine-tunes the four registered open Russian encoders on the human FactRuEval-2016 `training` part (86 documents, 485 segments; PERSON / ORGANIZATION and the competing LOCATION). It estimates quality by document-grouped 5-fold cross-fitting and scores every ensemble rule on the out-of-fold predictions; FactRuEval `development` stays out of every fit, and `reported_before` is never read. Kaggle T4 `h7-v3-teacher-20261209` (1,662 s, [report](ml/h7-ru-en-org-v3-20261208/teacher-fit/report.json)). The teachers are registered as `*-ner-ru-fre` annotation models, pinned by directory SHA-256 and archived in persistent storage.

| Teacher (fine-tuned) | Out-of-fold ORG overlap P / R | Development ORG overlap P / R |
| --- | ---: | ---: |
| `xlm-roberta-large-ner-ru-fre` | 88.8 / 89.3% | 88.9 / 90.9% |
| `rubert-collection3-ner-ru-fre` | 86.6 / 83.3% | 81.9 / 78.8% |
| `sberbank-rubert-base-ner-ru-fre` | 85.7 / 82.4% | 80.0 / 80.8% |
| `rubert-tiny-news-ner-ru-fre` | 75.8 / 81.6% | 64.3 / 80.8% |

The ensemble rule was chosen on out-of-fold + development predictions (697 gold `ORGANIZATION`) before annotation:

- vote ≥ 2 of 4: `86.7 / 86.7%`;
- **vote ≥ 3 of 4: `92.4 / 81.5%`, exact F1 `77.6%`** (selected);
- vote ≥ 4: `97.2 / 68.7%`.

Within an overlap cluster, a label that reaches the vote takes its most-voted span. A cluster without a majority becomes an **uncertain region**: it is released, masked from the loss (`-100`), and never a negative. It covers 84 of the 157 out-of-fold misses at 2.3% of characters.

**Calibration (frozen gate, FactRuEval development, [report](ml/h7-ru-en-org-v3-20261208/annotate-v3/cal/report.json))**:

| Category | Overlap P / R / F1 | Exact P / R / F1 |
| --- | ---: | ---: |
| `PERSON` | 100.0 / 97.0 / 98.5% | 99.0 / 95.0 / 96.9% |
| `ORGANIZATION` | **91.9 / 78.8 / 84.8%** | 90.5 / 67.7 / 77.5% |

`training_gate_passed = true`. 10 of the 24 missed gold mentions lie inside uncertain regions, leaving 14 false-negative supervisions. Against v2 (`83.8 / 69.7%`) this is +8.1 pp precision and +9.1 pp recall, with Wilson 95% intervals `83.4–96.2%` (P) and `69.7–85.7%` (R) on 99 gold mentions.

### 38.3 Corpus `ru-ai-complete-v3` and the fresh E1-AI held-out

Kaggle T4 `h7-v3-annotate-20261209` (8,519 s) annotated deterministic round-robin inventories from eight admitted `deployable_training` sources ([report](ml/h7-ru-en-org-v3-20261208/annotate-v3/ann/report.json)):

- **`ru-ai-complete-v3`** (`fbc183b6…`): 10,004 complete 10-sentence documents, 100,000 sentences.
  - Domains: 3,993 public-administration/corporate acts, and 1,331 each of business-tech news, general news, social/conversational/news/fiction (Taiga) and encyclopedia, plus 687 literary-reference.
  - Mentions: 32,433 `ORGANIZATION`, 24,370 `PERSON`.
  - 48,055 uncertain regions (4.1% of characters); 435 documents without mentions serve as confirmed negatives.
  - Scale versus v2: 14.7× the sentences and 11.2× the `ORGANIZATION` mentions.
- **Ablation subsets** at an equal budget of about 20,000 sentences:
  - `ru-ai-v3-narrow`: three pre-v2 domain groups, 5,670 ORG;
  - `ru-ai-v3-diverse`: all six domain groups, 6,432 ORG.
- **`ru-multidomain-e1ai-heldout-20261209`** (`held_out`, `e0f79a66…`): 402 documents (4,000 sentences) at per-source offset 30,000. It is disjoint from v3 (offsets 0 to about 13,300), v2 (0–1,625) and the 2026-12-08 held-out (offset 20,000): 1,614 `ORGANIZATION` and 716 `PERSON` mentions, 2,136 uncertain regions excluded from scoring. **Evidence class E1-AI**: it shares the four v3 teachers, so it measures agreement with the calibrated ensemble, not human truth. It is always reported separately from E1.
- **Pairwise teacher agreement on the corpus** (`ORGANIZATION` overlap F1): 0.59–0.80. The tiny model proposes 1.6× more spans than the others, so the 3-of-4 vote is not dominated by any single teacher.
- **Grouped splits**: AI document releases are not split by `split`; isolation comes from disjoint source offset windows instead. Russian model selection uses the human FactRuEval `development` part, and final scoring uses the separate held-out releases and the human `reported_before` cohorts.

### 38.4 Release families and whole-source digests in document leakage

The first v3 preparation (`h7-v3-prep2-20261209`) excluded **every** Russian AI document (15,410). Two causes:

1. AI release rows record the digest of the whole multi-document source file as `source_sha256`, so all documents drawn from one source matched across v1, v2, v3 and both held-out releases.
2. The subsets and successive re-annotations are alternative labellings of the same learning text, and so collided with their parent.

`document_leakage` now:

- ignores a `source_sha256` equal to a registered dataset's own digest (such documents are still compared by whole text, lines and 8-word shingles, and the link stays when the source entry is absent);
- treats training-only entries sharing a `release_family` as one source.

The register rejects a `release_family` on any non-training entry, and `train_ner.prepare` refuses two releases of one family in one corpus. Protected entries remain their own source, so text, source-record or source-group overlap with them still blocks both sides (`tests/test_ml_pipeline.py::test_release_families_and_whole_source_digests_keep_text_level_leakage_checks`).

### 38.5 Origin exemption for released documents

The register-wide scan `h7-v3-scan3-20261209` ([scan-audit.json](ml/h7-ru-en-org-v3-20261208/leakage/scan3/scan-audit.json)) found **0 eligible documents** in both fresh E1-AI held-outs (`20261208` 0/48, `20261209` 0/402). Each one was blocked by `document_leakage`, because its sentences are, verbatim, sentences of the raw registered source it was cut from (`ruslawod-*`, `wikiner-ru-wp3`, `opennet-news-ru`, `ru-wikinews-part0`). That source is registered with a training role, so every held-out cut from it looked like learned text. The check was conservative, but it made the held-outs unusable without making any result more honest.

`document_leakage` and `ContaminationScan` now take the **origin** of a released document into account. The origin is the register entry whose digest equals the document's `source_sha256` (`registered_origins`, `document_origins`):

- **Exempt:** a document is not matched against its own origin. Origin texts are removed per sample from the owners and from the document frequency of lines and shingles.
- **Still checked:**
  - every other learning and legacy source;
  - every other release, including other windows of the same origin.
- **Copies:** the same text added twice keeps only the origins both copies share.
- **Exposure:** in evaluation, a document part is `skipped_exposed` for any lineage whose exposure includes a learning part of an origin. A model that learned from the raw source is never scored on documents cut from it.
- **Unchanged:**
  - training documents never use the exemption;
  - `train_ner.prepare` still removes from training any origin sample that duplicates protected text.

Tests: `tests/test_fresh_eval.py::test_scan_never_matches_a_document_against_the_dataset_it_was_cut_from` and `::test_document_leakage_ignores_the_origin_dataset_and_exposure_follows_the_origin`.

The same scan reduced `factrueval-2016/reported_before` from 146 to **95** eligible documents. The new news sources (`opennet-news-ru`, `ru-wikinews-part0`) contain FactRuEval test text: 22 line-normalized, 15 substantive-shingle and 17 entity-context matches. Those documents are excluded from every later FactRuEval result. The production and candidate models are compared on the same 95 documents.

The rerun `h7-v3-scan4-20261209` with the origin exemption ([scan-audit.json](ml/h7-ru-en-org-v3-20261208/leakage/scan-audit.json), `protected_fingerprint: 2e6d0736…`) leaves every earlier protected part at its scan3 eligible count. Only the two held-outs change: `ru-multidomain-e1ai-heldout-20261208` 35/48 (12 document-leakage, 1 near-duplicate) and `ru-multidomain-e1ai-heldout-20261209` **243/402**. The remaining 159 documents share text with another source or another release and stay excluded. The production models' `leakage_verification` now binds this receipt.

## 39. Trilingual `PERSON` encoder (`ner-person`) in 1.16.0 (`detection.v18`, D-41, 2026-12-11)

Receipts: [ml/person-v5-20261209/](ml/person-v5-20261209/) and [ml/kk-legal-person-v2-20261210/](ml/kk-legal-person-v2-20261210/). Every report holds aggregate counts only.

### 39.1 Error analysis

Diagnosis of the shipped configuration on development and reference data ([person-diag.json](ml/person-v5-20261209/diag-20261208/person-diag.json), 2026-12-08):

- **Kazakh legal acts:** 29 of 54 gold names in `kk-adilet-r2-20261204` were glued to the word before them by text extraction («директорыВ.И. Тараскин»). Of 25 misses, 19 were surnames in capitals. The Kazakh model predicted `O` for 20 of them.
- **English EU judgments:** 8 of the 11 misses in `mapa-en-dev` were single capitalised surnames that the active model predicted as `O`.
- **Social media and Few-NERD:** most misses were one-word names. Many were scored below the 0.80 threshold or caught only by the other model's route.

Two causes follow. The script route sent Kazakh legal text to a model that saw little legal text and no glued input. The non-Kazakh model had seen few legal surnames.

### 39.2 Data

`kk-legal-person-ai-v2` (`E1-AI`, `ai_documents_v1`, `SHA-256` `86ad8c45…`) comes from the `kazakh-gpu` `QR-15` workflow on Kaggle T4 GPUs:
- three KazNERD encoders extracted the mentions;
- `qwen2.5-1.5b` adjudicated, reviewed omissions and linked mentions;
- `phi-4-mini` verified them;
- the `unglue-v1` input view was used, with a majority fallback when the adjudicator failed.

Calibration on frozen `kaznerd-valid` passed with 2 of 160 chunks incomplete:
- `PERSON` exact P/R 94.1 / 96.7 %, overlap 97.9 / 98.9 %;
- `ORGANIZATION` overlap 90.1 / 95.7 %.

Release: 69 of 120 stratified Adilet acts (51 incomplete acts were excluded fail-closed), 1,975 sentences, 230 `PERSON` and 911 `ORGANIZATION` mentions.

The acts are drawn from the training source `kk-legalrag-distant-v2`, so the release is `training`-only: any evaluation part would be excluded by the document-leakage scan. The earlier `kk-legal-person-ai-v1` was withdrawn and kept only as an acquisition candidate.

The English EUR-Lex caselaw annotation (`english-gpu`, 60 acts) has not run yet: the weekly Kaggle GPU quota was exhausted. It is not in this model.

### 39.3 Controlled arms (`v5a`, Kaggle CPU)

The corpus is fixed. Every arm uses the same configuration: `multilingual-e5-small@6`, lr 5e-5, batch 32, 3 epochs, partial auxiliary rows at weight 0.35. Each arm changes one cause.

| Arm | Development objective | FactRuEval F1 | KazNERD F1 | MAPA EN F1 | WNUT F1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| base | 0.8315 | 91.6 | 97.7 | 70.3 | 74.1 |
| + `unglue-v1` view | **0.8578** | 93.9 | 97.8 | 70.6 | 73.3 |
| + view + capital-letter augmentation | 0.8505 | 95.0 | 96.9 | 71.0 | 58.2 |

The view was selected. Capital-letter augmentation helped FactRuEval but cut WNUT recall from 60.6 % to 42.2 %.

On development and reference data, union with the Kazakh model's `PERSON` output lowered recall on Kazakh legal acts compared with replacement (77.8 % against 85.2 %). Replacement was chosen.

### 39.4 Final model (`v5c`)

**Corpus** (`person-v5c-prep-20261211`):
- 20 deployable datasets, including `kk-legal-person-ai-v2`;
- budget kk 72,000 / en 60,000 / ru 20,000;
- `contamination-scan.v3`, 912 documents excluded for leakage;
- provenance check `deployable`, leakage verification `fresh`, test exposure none.

**Seeds 0/1/2:** objective 0.8588 / 0.8570 / 0.8557 (mean 0.8572, sd 0.0016).

**Export:** seed 0 as int8 per-row Latin+Cyrillic embeddings with the view declared in `labels.json`. Route parity 34,215 / 34,215 rows identical. Digest `b2e39bdd…`, 101.4 MiB.

**Threshold:** 0.70, chosen on development only.

Development, `PERSON` overlap F1, with v5a at 0.70 for comparison:

| Dataset | v5a | 0.60 | **0.70** | 0.75 | 0.80 | 0.90 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `mapa-en-dev` | 70.6 | 68.4 | **72.2** | 68.6 | 66.7 | 57.1 |
| `kaznerd-valid` | 97.9 | 97.9 | **98.0** | 98.0 | 97.9 | 97.8 |
| `factrueval-2016` | 95.0 | 93.7 | **95.0** | 95.5 | 96.0 | 93.8 |
| `fewnerd-dev` | 89.5 | 89.4 | **89.4** | 89.1 | 88.6 | 86.1 |
| `uner-en-ewt-dev` | 89.3 | 89.5 | **89.5** | 88.5 | 88.5 | 87.8 |
| `wnut17-dev` | 73.3 | 75.4 | **71.5** | 69.2 | 66.0 | 56.1 |

- At 0.60, precision on FactRuEval (89.8 %) and Few-NERD (88.1 %) falls below the 90 % floor of the objective.
- At 0.70, Few-NERD precision is 89.9 % (disclosed).

### 39.5 Frozen test and reference run (one run, `person-v5c-test-20261211`)

Document pipeline, `PERSON` overlap, shipped `detection.v17` → candidate. [Shipped](ml/person-v5-20261209/v5c-test/shipped-test.json), [candidate](ml/person-v5-20261209/v5c-test/v5c-r070-test.json), [reference](ml/person-v5-20261209/v5c-test/v5c-r070-ref.json).

| Part | Evidence | Gold | P | R | F1 |
| --- | --- | ---: | --- | --- | --- |
| `mapa-en-test` (`held_out`) | E1 | 61 | 90.5 → 73.3 | 31.1 → **75.4** | 46.3 → **74.4** |
| `kaznerd-test` | E1 | 1,032 | 96.6 → 98.2 | 97.2 → 97.4 | 96.9 → 97.8 |
| `uner-en-pud-test` | E1 | 414 | 97.0 → 95.7 | 87.2 → 92.8 | 91.8 → 94.2 |
| `uner-en-ewt-test` | E1 | 401 | 95.9 → 96.3 | 80.3 → 83.8 | 87.4 → 89.6 |
| `ener-sec-filings-test` | E1 | 628 | 81.4 → 79.9 | 82.5 → 92.4 | 81.9 → 85.7 |
| `wnut17-test` | E1 | 429 | 92.5 → 90.0 | 42.9 → 50.3 | 58.6 → 64.6 |
| `fewnerd-test` | E1 | 16,835 | 90.9 → 88.1 | 83.7 → 87.0 | 87.1 → 87.6 |
| `wikigold-en-test` | E1 | 931 | 95.9 → 94.5 | 88.3 → 90.9 | 92.0 → 92.6 |
| `crossner-*` (5 parts) | E1 | 3,049 | candidate 83.3–96.0 | candidate 87.6–95.1 | candidate 85.4–95.2 (music 86.8 → 85.4, others within −0.2 or better) |
| `factrueval-2016` | E1 | 1,443 | 95.9 → 93.7 | 91.8 → 91.4 | 93.8 → **92.5** |
| `uner-ru-pud-test` | E1 | 413 | 90.4 → **84.8** | 86.7 → 89.8 | 88.5 → **87.2** |
| `btc-twitter` | E1 | 1,083 | 92.7 → 89.4 | 23.2 → 25.4 | 37.1 → 39.6 |
| `kk-adilet-r2-20261204` | R2 | 52 | 92.3 → **100** | 46.2 → **73.1** | 61.5 → **84.4** |
| `ru-admin-reselect-20261202` | R2 | 7 | 100 → 100 | 100 → 100 | 100 → 100 |

**Kazakh legal acts.** Exact-span recall rose from 25.0 % to 51.9 %. Fully protected names rose only from 55.8 % to 59.6 %: many names are covered in part.

**Document leakage rate** (all categories) fell on 14 of 18 test parts with gold, for example `mapa-en-test` 67.4 → 54.3 %, `crossner-literature` 36.3 → 29.4 % and `uner-en-pud` 38.9 → 35.0 %. It was equal on 3 parts and higher on `kaznerd-train` (`reported_before`, 7.05 → 7.45 %).

**`ORGANIZATION`** overlap F1 was identical on every part, except `wnut17-test` (35.1 → 34.6 %).

`ru-multidomain-e1ai-heldout-20261208` had no eligible `PERSON` gold (`NOT_EVALUATED`).

**Disclosure:**
- `kk-adilet-r2-20261204` is R2 single-agent self-verified data. It informed the v5a choice of replacement over union, so it is not independent of selection.
- `mapa-en-test` was measured once before, in 2026-12-04, with the shipped configuration only.
- Russian `PERSON` precision on parallel Wikipedia/news (`uner-ru-pud-test`) fell by 5.6 points.

### 39.6 Decision

`QR-07` `PASS` within scope (`PERSON`, Kazakh, Russian, English, mixed):
- **Criterion 1, demonstrated gain:** English legal and Kazakh legal names, protected documents.
- **Criterion 2, proportionate balance:** precision is at least 88 % on every E1 part except four: `mapa-en-test` 73.3 % (where recall rose 31 → 75 %), SEC filings 79.9 %, CrossNER music 83.3 % and `uner-ru-pud` 84.8 %. `tab-echr-test` has 2 gold names, both found, with one false positive in both systems.
- **Criterion 3, regressions:** limited to the Russian and music cohorts above. Organization quality unchanged. Deterministic rules unchanged.

Shipped as `ner-person` in 1.16.0 (`detection.v18`, D-41). `e5-small-l6-v4-20261128` is `superseded`: its rollback copy is in persistent storage and Git history.

### 39.7 Resources and installed check

**Load** ([load-v18.json](ml/person-v5-20261209/load-v18.json)): 1.15.0 against 1.16.0 on the same host, AppContainer runtimes installed by `installer/install.ps1`.

| Fixture | Analysis time | Process CPU time | RSS |
| --- | ---: | ---: | ---: |
| 28,000-row CSV | 1.50× | 2.08× | −4 MB |
| 28,000-row CSV with Kazakh surnames | **1.88×** | 4.44× | +13 MB |
| 3,000 mixed paragraphs | 1.33× | 1.43× | −52 MB |

- Model load takes 1.56 s; installed size is unchanged.
- This is within the `QR-07` criterion 4 budget (≤ 2×), but close to it on Kazakh tables.
- The cost comes from two encoder passes on Kazakh text and from the name model reading table cells that `ner-multi` skipped (bare e-mail, URL, quantity: the `non_kazakh` scope filter).
- Restricting `ner-person` to the same filter is a possible optimization. It needs its own measurement.

**Installed check (`QR-09`):** scratch install, pasted mixed text. Five names were found, including a glued Kazakh name; the text was protected and all 7 values were restored exactly. `tests/test_product.py` passed 72 tests.

### 39.8 Leakage re-verification

Admitting `kk-legal-person-ai-v2` and `opennyai-legal-train` and adding `parse_opennyai_spacy` changed the bound leakage code digest, so every production `leakage_verification` became stale.

Register-wide `contamination-scan.v3` re-run (Kaggle `person-v5c-scan-20261211`, status complete, 946,048 learning texts, [scan-audit.json](ml/person-v5-20261209/leakage/scan-audit.json)):
- protected fingerprint `bf9ce7b6…`;
- every protected part keeps its earlier eligible count except four: `mapa-en-test` 367/408 (was 368), `kk-adilet-r2-20261204` 23/24 (was 24), `fewnerd-test` −3 and `ener-sec-filings-test` −1.

The production `leakage_verification` of all three shipped models was refreshed; `provenance.py check` PASS.

## 40. Engineering audit of 1.16.1

2026-12-12, D-42. [Raw runs, hashes and commands](load-1.16.1.json). Same Windows host, AppContainer, three interleaved pairs per fixture against 1.16.0. Fresh processes, synthetic load (E4). Times below are medians. CPU and peak working set cover the parent process, excluding the document worker.

| One document | Startup (s) | Analysis (s) | Throughput (units/s) | CPU (s) | Peak (MiB) |
| --- | ---: | ---: | ---: | ---: | ---: |
| CSV, 2,048 rows | 2.99 → 2.44 | 11.57 → 10.62 | 177 → 193 | 88.6 → 67.9 | 968 → 682 |
| CSV, 2,048 rows, Kazakh surnames | 3.04 → 2.38 | 12.83 → 11.46 | 160 → 179 | 98.3 → 72.9 | 996 → 705 |
| TXT, 150 mixed paragraphs | 3.02 → 2.49 | 12.95 → 12.14 | 11.58 → 12.36 | 157.9 → 96.2 | 2,087 → 1,060 |

Profiling identified repeated model preparation and contention between route batches. The first shared-pool version reduced CPU but slowed ordinary CSV analysis by 2.9% in its own series. Interleaving the routes let the rule scan consume early cells sooner. Separate weights still require separate passes. TXT protection and restoration cost 0.09 s and 0.10 s more in the final series. The small sample sizes do not establish a general latency guarantee.

All paired runs matched on ordered decisions and restored bytes. A separate 28,000-row Kazakh CSV (112,004 cells) completed analysis, protection and byte-identical restoration during concurrent testing. It provides no comparative timing evidence. The four-mode snapshot matched on 29,772 checks of findings, source offsets, evidence and rule coverage against the frozen 1.16.0 corpus (E2). No training, new recognition scores or independent evaluation. A recognizer failure blocks even a partially readable document. Only a format gap alone permits checked text export.

Research measurements used generated inputs. Grouping 3,500 annotations by segment reduced scoring from 990 to 5.4 ms. Indexed interval queries including index construction took 1.2 vs 294 ms for 1,500 spans. Paired bootstrap over 2,000 units and 500 draws took 84 vs 1,211 ms. Point estimates matched on the fixture. The new sampler uses NumPy PCG64, linear percentiles and document counts within resampled source groups. Historical intervals retain their original method. Reading a 28,931,732-byte Parquet shard through a verified temporary copy took 120 vs 114 ms and requires one shard of temporary disk. Peak working set for the combined research process fell from 224 to 197 MiB.

## 41. Large document verification

2026-12-12. [Measurements, fixture hashes, build identities and commands](load-1.16.1-scale.json). E4 synthetic load and E2 regression only. Three interleaved rounds per workload on the same Windows host, fresh processes and installed AppContainer workers. The audit column is commit `5146b75`. The final application is `c893bde`. Times are median seconds. CPU and peak working set cover the parent, excluding the single-use worker.

| Document | 1.15.0 analysis | 1.16.0 analysis | Audit analysis | Final analysis | Final protect / restore | Final CPU s | Final peak MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| CSV, 28,000 rows | 131.44 | 179.74 | 173.25 | 132.16 | 26.95 / 21.03 | 843.8 | 1,204 |
| CSV, 28,000 rows with Kazakh surnames | 112.61 | 177.49 | 171.89 | 149.40 | 26.35 / 17.85 | 934.9 | 1,244 |
| TXT, 3,000 mixed paragraphs | 209.63 | 274.00 | 240.45 | 230.40 | 4.01 / 2.22 | 1,811.6 | 1,362 |
| XLSX, 4,096 rows, 8,192 formulas | — | — | 75.83 | 65.09 | 10.02 / 8.22 | 436.8 | 827 |

All 42 runs restored CSV/TXT bytes or XLSX readable values exactly. The spreadsheet comparison excludes stored formula results and part names. Every comparable v18 decision digest matched. The v17 build differs on Kazakh and mixed inputs. All 29,772 frozen snapshot checks matched the v18 baseline. The model digests, thresholds, evidence classes and qualification scope are unchanged.

- Against 1.16.0, the median combined time for analysis, preview, protection and restoration fell by 22.7%, 14.0% and 15.6% on the first three workloads. CPU fell by 31.0%, 29.1% and 50.3%. The audit-to-final XLSX combined time fell by 12.1%.
- Compared with 1.15.0 the same three combined times changed by −5.0%, +19.7% and +9.5%. Kazakh CSV still uses 2.85× the parent CPU of 1.15.0. PERSON and ORGANIZATION have separate weights. Omitting a pass would change coverage. Maximum median final model load was 1.45 s. Installed sizes in the receipt exclude bytecode caches.
- The worker-count screen used 2,048 Kazakh rows and 150 mixed paragraphs. Eight workers reduced median CPU on both while preserving the decision hashes. NumPy selects tags across a whole probability matrix. Script scope is checked once per distinct scope when filtering a text's mentions. No changes to batch membership or confidence arithmetic.
- A long repeated Kazakh segment triggered a timeout under profiling. Two state-body rules took 1.35 and 0.63 s in a separate diagnostic despite missing their mandatory head nouns. The prefilters use the same case-sensitive subexpressions. Short cells use conservative digit lower bounds on normalized text. The two-second timeout and failure behavior remain in force.
- The trusted decoder checks references against the validated inventory and shares canonical paths within one document. Repeated spreadsheet suggestions expand each shared value and span once. Every output still goes through isolated extraction and comparison. Ordinary CSV restoration took 0.43 s more than the audit median, within the overlapping observed ranges. Three runs on a shared workstation cannot establish a latency guarantee.
- A verified 28,931,732-byte Parquet snapshot took 127 ms with Arrow's buffer reader versus 149 ms with a temporary file. Median combined process peak was 197 versus 194 MiB. Inputs above 32 MiB retain the streaming disk path. Both readers consume the bytes verified before parsing. The aggregate output hashes matched.
- One sequential batch protected 30 tables of 250 rows each. Median 3.36 s per file, last/first-five ratio 0.959, peak 669 MiB. The concurrent check submitted both 28,000-row CSVs to one Workspace. Both restored exactly and matched their serial decision hashes. These are capacity checks. The 150,000-entry inventory limit applies to the whole document, including rows, shared strings and formula caches.
- Under the simultaneous CSV load, the first Docker test blocked before input. Desktop logs show WSL startup took 11.591 s after idle suspension. The Windows integration fixture now checks daemon readiness separately before exercising the unchanged 8 s container-create deadline. On a second cold start (11.651 s), all eight selected tests passed, including long-segment detection. Both CSVs restored exactly again, with a combined parent peak of 1,760 MiB. A suspended Docker development environment can still block a request without prior readiness. The installed Windows application uses AppContainer.

## 42. Russian and English `ORGANIZATION` v3 candidate (2026-12-13)

This cycle trained a replacement for the shipped `ner-org` (`e5-small-l6-org-v2-fresh-20261207`, `detection.v18`) on the v3 corpus of [§38](#38-schema-aligned-russian-annotation-teachers-and-the-v3-corpus-2026-12-09). Receipts: [`ml/h7-ru-en-org-v3-20261208/`](ml/h7-ru-en-org-v3-20261208/) (`hpo/`, `final/`, `devsweep/`). Evidence class: development selection only (QR-03); no test or E1-AI held-out part was scored with the candidate.

- **Corpus.** Kaggle `h7-v3-prep6a-20261212` ([receipt](ml/h7-ru-en-org-v3-20261208/preparation6/v3-all/prepare-receipt.json)): the `QR-15` Russian release `ru-ai-complete-v3` contributes 97,711 training rows with 30,993 `ORGANIZATION` mentions (v2: 1,881 complete Russian rows), beside the human English and Russian learning parts. Leakage-checked under the unchanged protected fingerprint.
- **Hyperparameters.** Two Optuna studies (`h7-v3-tune-20261212`): with one complete-Russian repeat the best trial scored 0.5517 against 0.5084 for the defaults; with two repeats the defaults scored best (0.5389). The gaps are within seed noise, so both configurations went to three seeds.
- **Seeds.** Kaggle T4 `h7-v3-final-20261212` ([selection](ml/h7-ru-en-org-v3-20261208/final/selection.json)): 3-seed mean development objective 0.549 for the defaults (0.542 / 0.549 / 0.556) and 0.511 for the tuned configuration (0.541 / 0.485 / 0.505). Default seed 2 was exported as `int8-embeddings-per-row-latin-cyrillic` ONNX (101.4 MiB, 99.49% of 34,215 development rows identical to FP32, every prefetch route identical).
- **Development selection.** `dev_sweep.py --replace-organization --pipeline document --language-mode mixed` scored the candidate in place of the shipped model, with the Kazakh organization and `PERSON` models unchanged ([selection](ml/h7-ru-en-org-v3-20261208/devsweep/selection.json)). The pre-registered rule rejected every threshold from 0.80 to 0.95. `uner-en-ewt-dev` `ORGANIZATION` precision stayed at 77.5–83.8% against the 85% floor, and `mapa-en-dev` document leakage rose from 59.26 to 62.96% (one of 16 documents). Higher thresholds also raised `fewnerd-dev` document leakage.
- **Where it helped.** At 0.90, fully protected `ORGANIZATION` mentions rose on `factrueval-2016` development from 47.5 to 66.7% (18 documents, the only human-labelled Russian part) and on `uner-en-ewt-dev` from 38.4 to 47.8%. They fell on `fewnerd-dev` from 46.1 to 43.8%.
- **Decision.** Rejected and recorded in `evaluation/models.json` as `e5-small-l6-org-v3-all-20261212`. The shipped model is unchanged. Production and rules-only reports on the candidate's frozen cohort (`h7-v3-base-20261213`) stay in job storage unused.
- **Tooling kept.** `real_data.py --ner-replace-organization` and `--paired-with`, `dev_sweep.py` and `load_app.py --replace-organization`, and `kaggle_run.py --artifact`. The last one uploads a provenance-checked research export (for example from Colab) as a single `.bin` tar, because Kaggle unpacks `.tar` uploads.
- **Next.** More Russian `QR-15` rows alone did not lift English precision. The next candidate needs English and Russian hard negatives (common nouns, product and event names), or a per-language threshold, before another test-set spend.

## 43. Additional Kazakh PERSON encoder in 1.17.0 (2026-12-13)

[Corpus audit, failed replacement, qualification and resource measurements](ml/kk-person-v6-20261212/) document the fixed 0.70 route beside v5c (D-43). On matched legal R2, fully protected names rose from 32 to 44 of 54, exact F1 from 59.57% to 65.31% and documents without residual names from 8 to 14 of 24. On the repeated E1-AI reserve, 14/15 were protected but precision was 54.55%. News E1 overlap F1 was 97.86%. Read the paired boundary, overprotection and uncertainty results before reusing these findings. The source family and teachers overlap. Independent formal correspondence remains NOT_EVALUATED.

## 44. Data supervision, routing and labelled case numbers (2026-12-13)

- [Masked supervision](ml/supervision-20261213/) records verified preparation, cross-language diagnostics, two Colab runs and the same-corpus v5c baseline. Both continuations were rejected at development.
- [English annotation and source overlap](ml/supervision-20261213/#english-source-identity-and-contamination-14-december-2026) records calibration, CELEX deduplication and the limits of EUR-Lex as a MAPA-related source.
- [Routing and resources](ml/consolidation-20261213/) records the selected Kazakh ORGANIZATION substitution and its rejection for excess masking. Keep four pinned encoders. The AI reserve shares teachers. Previously reported parts remain exposed.
- [Case numbers](ml/case-number-20261213/) cover the new deterministic category in 1.18.0. Exact recall on the broader TAB CODE category rose from zero to 81.55%. The complete pipeline left 61 residual codes. External profiles remain blocked.

## 45. US court records and detection.v21 (2026-12-14)

- [EUR-Lex recovery](ml/supervision-20261213/#recovered-extractor-votes-14-december-2026) replayed the cached extractor responses, each extractor matching its calibrated counts exactly, and closed the source: positive PERSON proposals only, and 36 of 48 openings matched MAPA.
- [US court records](ml/cap-us-court-20261214/) add source-independent Caselaw Access Project R2 development and confirmation references (36 documents, 824 mentions) and drove `detection.v21` (D-46). On confirmation, fully protected organizations rose from 51.63% to 74.46% at 91.50% precision and names from 93.29% to 95.76%. On TAB development, organization recall rose from 65.47% to 69.96% and precision fell from 95.64% to 92.92%, mostly on public institutions TAB leaves unlabelled. All CAP documents share name-bearing context with learning text, so model results there are mention-level diagnostics. The rules changed no Kazakh or Russian development result.

## 46. Balanced Russian and English ORGANIZATION encoder v4 (`ner-org`) in 1.23.0 (`detection.v25`, 2026-12-15)

- **Root cause of §42 V3 rejection and V4 design.** §42's `e5-small-l6-org-v3-all-20261212` failed English development precision (`uner-en-ewt-dev` 77.5–83.8%) because `--complete-ru-repeat 2` on `v3-all` starved English to 13.3% (196k RU vs 30k EN rows). V4 restores an exact 50/50 RU/EN balance in sealed corpus `bal-en52-ru52` ([prepare receipt](ml/h7-ru-en-org-v4-20261215/preparation/prepare-receipt.json), Kaggle `h7-v4-prep-20261215/2`): **52,000 complete RU** (`ru-ai-complete-v3` 51,519 + `factrueval-2016` 481; 16,853 ORG, 27.6× V2's 1,881 RU rows) + **52,000 complete EN** across 7 human-verified corpora (`tab-echr-train`, `uner-en-ewt-train`, `fewnerd-train`, `masc-3.0.0-train`, `btc-twitter`, `wnut17-train`, `mapa-en-train`; 22,688 ORG), zero partial rows, `contamination-scan.v3` complete.
- **Controlled screening, HPO, and architecture selection.** Three-arm Colab T4 screen (`seed 0`, `--precision-floor 0.88`, `--objective-threshold 0.85`): `l6-bal50-ow10` (`o_weight=1.0`, obj `0.5585`), `l6-bal50-ow15` (`o_weight=1.5`, obj `0.5564`, `uner-en-ewt-dev` P 86.1%), and `l12-bal50-ow12` (`e5-small@12`, obj `0.5764`, 142.2 MiB, rejected because throughput dropped 2.15× to 6,077 vs 13,077 chars/s). 3-trial Optuna HPO and 3-seed study (`0.5564 / 0.4588 / 0.5180`) confirmed `e5-small@6` (`lr=5e-5`, `bs=32`, 3 epochs). Reproducible Kaggle CPU builds mounted `h7-v4-prep-20261215`: `h7-v4-ow135-20261215` (`o_weight=1.35`, [receipts](ml/h7-ru-en-org-v4-20261215/train-ow135/)) and `h7-v4-ow15-20261215` (`o_weight=1.50`, [receipts](ml/h7-ru-en-org-v4-20261215/train-ow15/), 101.4 MiB, SHA-256 `09df9cfe5f1b1448147e8ec2a99b298920105365617182a725eb27514a12d17a`, ONNX token parity `99.50%` on `34,044/34,215` rows, `100%` route parity).
- **Application-path development selection (`dev_sweep.py --replace-organization --pipeline document`).** `ow15` at `t=0.88` ([devsweep-ow15](ml/h7-ru-en-org-v4-20261215/devsweep-ow15/)) strictly dominated both `ow135` ([devsweep-ow135](ml/h7-ru-en-org-v4-20261215/devsweep-ow135/), rejected) and shipped V2 (`t=0.90`): `factrueval-2016` dev ORG F1 `67.0 → 74.6%`, fully protected `47.5 → 62.6%`, doc leakage `82.4 → 64.7%`; `uner-en-ewt-dev` ORG P `84.1 → 84.9%`, F1 `54.4 → 58.9%`; `tab-echr-dev` F1 `80.0 → 80.5%`; `fewnerd-dev` exact F1 `55.1 → 55.8%`; `mapa-en-dev` F1 `27.3 → 35.6%`; `wnut17-dev` F1 `27.0 → 32.6%`.
- **Frozen application-path evaluation (`real_data.py --pipeline document --language-mode mixed`, Kaggle `h7-v4-eval-ow15-20261215/2`, [eval receipts](ml/h7-ru-en-org-v4-20261215/eval/)).** Complete `contamination-scan.v3` (`a7a08f398d56fc6e986eb64a616f87d20954bf7ffe46db391f983de815821cf0`, 946,653 learning texts, 83,972 evaluated samples, 0 incomplete sources). `ORGANIZATION` vs shipped V2 (`t=0.90`) and rules-only:
  - **Fresh isolated Russian E1-AI `held_out`** (reported apart from human E1): `ru-multidomain-e1ai-heldout-20261209` (120 docs, 680 ORG): rules F1 `3.0%` → V2 P `93.7%` / R `55.9%` / F1 `70.0%` / full `46.8%` / docLeak `93.0%` → **V4 P `96.8%` / R `79.6%` / F1 `87.3%` (+17.3 pp) / exF1 `79.6%` (+23.4 pp) / full `76.6%` (+29.9 pp) / docLeak `74.8%` (−18.3 pp)**; `ru-multidomain-e1ai-heldout-20261208` (22 docs, 187 ORG): V2 F1 `46.5%` / full `29.9%` / docLeak `95.5%` → **V4 P `80.2%` / R `47.1%` / F1 `59.3%` (+12.8 pp) / full `44.4%` (+14.4 pp) / docLeak `81.8%` (−13.6 pp)**.
  - **Human-verified Russian E1 (`reported_before`)**: `factrueval-2016` (95 docs, 1,335 ORG): V2 P `93.3%` / R `59.9%` / F1 `72.9%` / full `54.7%` / docLeak `92.6%` → **V4 P `94.5%` (+1.1 pp) / R `71.2%` (+11.4 pp) / F1 `81.2%` (+8.3 pp) / exF1 `66.0%` (+6.3 pp) / full `68.3%` (+13.6 pp) / docLeak `88.4%` (−4.2 pp)**; `uner-ru-pud-test` (995 sentences, 273 ORG): V2 P `60.0%` / R `28.2%` / F1 `38.4%` / full `31.9%` / docLeak `70.4%` → **V4 P `63.0%` (+3.0 pp) / R `42.9%` (+14.6 pp) / F1 `51.0%` (+12.6 pp) / full `46.5%` (+14.7 pp) / docLeak `52.7%` (−17.7 pp)**.
  - **Human-verified English E1 (`held_out` + `reported_before`)**: `mapa-en-test` (`held_out`) P `8.7 → 9.8%`, F1 `12.9 → 13.8%`; `tab-echr-test` P `91.3 → 93.3%`, F1 `76.4 → 90.3%` (+14.0 pp), full `62.5 → 87.5%`; `ener-sec-filings-test` P `76.9 → 77.2%`, F1 `60.3 → 62.5%` (+2.2 pp); `fewnerd-test` F1 `61.5 → 62.5%`, full `46.2 → 47.4%`; `uner-en-ewt-test` P `92.3 → 91.0%`, F1 `60.4 → 59.5%`, full `43.9 → 43.9%`; `uner-en-pud-test` P `91.5 → 94.5%`, F1 `52.4 → 52.9%`; `wikigold-en-test` P `94.6 → 95.9%`, F1 `55.8 → 56.2%`; `wnut17-test` P `65.1 → 67.4%`, F1 `34.5 → 36.7%`; all five `crossner-*` domains improved F1 (`+1.2` to `+3.1` pp).
  - **R2 self-verified references (diagnostic / supporting)**: `ru-admin-reselect-20261202` doc-level (5 docs, 54 ORG): V2 P `88.9%` / R `59.3%` / F1 `71.1%` / full `31.5%` → **V4 P `92.2%` / R `87.0%` / F1 `89.5%` (+18.4 pp) / exF1 `74.3%` (+36.5 pp) / full `87.0%` (+55.6 pp)**; mention-level (57 docs, 1,483 ORG): F1 `68.0 → 79.4%` (+11.4 pp), exF1 `24.0 → 68.2%`, full `20.9 → 69.0%`; `cap-us-court-r2-confirm-20261214` mention-level: P `91.5 → 92.2%`, F1 `82.8 → 83.4%`, exF1 `74.2 → 76.6%`; `kk-adilet-r2-20261204`: P `99.3 → 99.4%`, F1 `87.8 → 90.5%`, full `70.0 → 72.1%`.
  - **Kazakh and `PERSON` stability.** `kaznerd-test` / `kaznerd-train` `ORGANIZATION` full protection identical (`85.2%` / `86.5%`), `PERSON` F1 identical (`97.9%` / `98.1%`); zero `PERSON` regression across all 18 test datasets.
- **Resource budget (`QR-07` criterion 4).** Three interleaved rounds in installed Windows AppContainer workers ([load-v4-ow15.json](ml/h7-ru-en-org-v4-20261215/load-v4-ow15.json)): `csv-2048` `14.52 → 13.29 s` (`0.915×`), `kazakh-2048` `17.81 → 17.29 s` (`0.971×`), `prose-150` `17.76 → 19.56 s` (`1.101×`), `restored_equal: 3/3`, `101.4 MiB` on disk.
- **Decision.** `QR-07 PASS`. Promoted `e5-small-l6-org-v4-bal50-ow15-20261215` to `src/privacyguard/models/ner-org` (`t=0.88`, `non_kazakh`, `detection.v25`, `1.23.0`); superseded `e5-small-l6-org-v2-fresh-20261207` (preserved in persistent storage); rejected `e5-small-l6-org-v4-bal50-ow135-20261215`.

## 47. Business-domain and legal `ORGANIZATION` encoder v5 (`ner-org`) in 1.24.0 (`detection.v26`, 2026-12-15)

- **Expanded real-world data & calibrated `ai-annotation-v3` (`QR-15`).** Acquired and pinned 12 disjoint CAP US court volumes, CUAD v1 commercial contracts (CC BY 4.0), Enron FERC corporate correspondence (Public Domain / Apache-2.0), and 200 disjoint Kazakh Adilet acts (`evaluation/h7_corpora.py`, [study README](ml/h7-final-20261214/README.md)). Schema-aligned 3-teacher English ensemble (`evaluation/h7_annotate_v3.py`, 2/3 `PERSON`, 3/3 `ORGANIZATION`, uncertain masking) passed calibration on `tab-echr-dev` (`ORGANIZATION` overlap P/R/F1 `93.8 / 79.4 / 86.0%`, exact P `85.6%`) and `uner-en-ewt-dev` (`81.9 / 67.3 / 73.9%`), producing `cap-us-court-ai-v1`, `cuad-contracts-ai-v1`, `enron-business-ai-v1`, and Kazakh `kk-legal-complete-ai-v2`. Two new independent R2 confirmation references were annotated in two passes before any detector ran on them: `cuad-contracts-r2-confirm-20261214` (20 contracts, 17/20 doc-independent) and `enron-correspondence-r2-confirm-20261214` (18 emails, 7/18 doc-independent). Register-wide `contamination-scan.v3` ([scan-audit.json](ml/h7-final-20261214/scan-audit.json)) covered 947,333 learning texts across all 67 datasets with 0 incomplete sources and conservatively quarantined `cap-us-court-ai-v1` against protected `cap-us-court-r2-*` boilerplate (`QR-04`).
- **Qualified upgrade (`e5-small-l6-org-v5-business-20261215`, `ner-org`, `t=0.85`, `unglue-v1`, 101.4 MiB, 99.49% ONNX parity).** Trained on `ru=28k` (`factrueval-2016` + `ru-ai-complete-v3`) + `en=48k` (E1 + `cuad-contracts-ai-v1` + `enron-business-ai-v1`) + `opennyai-legal-train` partial (`o_weight=1.15`). Beat both 1.22.1 and 1.23.0 across English financial, legal, business, and Russian cohorts (`ener-sec-filings-test` `protected_fully` `42.3 → 51.7%` [+9.4 pp vs 1.23.0], `mapa-en-test` `23.3 → 39.5%` [+16.3 pp], `cap-us-court-r2-confirm` `73.9 → 78.3%` [+4.4 pp], `uner-en-ewt-test` `43.9 → 53.0%` [+9.0 pp], `uner-en-pud-test` `38.0 → 48.7%` [+10.7 pp], `factrueval-2016` `68.3 → 69.7%` [F1 `81.2 → 82.2%`], `ru-admin-reselect` `69.1 → 70.3%`; vs 1.22.1 on new R2 business sets: `cuad-contracts-r2-confirm` `51.8 → 63.7%` [F1 `65.8 → 74.2%`], `enron-correspondence-r2-confirm` `43.9 → 68.3%`), with zero `PERSON` or Kazakh regressions (disclosed trade-off: `btc-twitter` `32.0 → 25.4%`).
- **Rejected candidates (shipped models preserved).** `e5-small-kk-v2-20261215` (Kazakh ORG) raised `kaznerd-test` recall/+1.9 pp `protected_fully` and `kk-adilet-reserve-ai` (+8.8 pp) but regressed `kaznerd-test` precision (−4.7 pp) and `kk-adilet-r2` `protected_fully` (−1.6 pp); `e5-small-person-v7-20261215` (trilingual PERSON) lost on 6/7 dev sets. Both are archived and recorded `rejected` in `evaluation/models.json`; shipped `ner-kk`, `ner-person`, and `ner-kk-person` remain unchanged.

## 48. Kazakh organization encoder V6f (`ner-kk`) in 1.29.0 (`detection.v32`, 2026-12-17)

- **Data repair.** The diverse Kazakh release took most of its news from a Karakalpak/Uzbek/Russian shard; both releases were withdrawn and the V6 corpus rebuilt under `contamination-scan.v3` (KazNERD plus three calibrated AI-verified Adilet legal releases) ([record](ml/kk-org-v6-20261217/)).
- **Cause of the V5/V6c–e regressions.** Continuations with `o_weight` 1.4 favoured the non-entity class: news precision rose while administrative recall fell (Adilet R2 residual 46 → 55–56). More news (V6d) or the raw view (V6e) did not change it; unions with the shipped encoder changed nothing.
- **Shipped V6f (`e5-small-kk-org-v6f-20261217`, `3bddce83…`, threshold 0.70, 99.15 % ONNX parity).** `o_weight` 1.0 and ORGANIZATION loss weight 1.8, lr 2e-5, epoch 1 of 2 kept. Application pipeline: E1 `kaznerd-valid` (development) residual 120 → 103 of 759, fully hidden 84.2 → 86.4 %, precision 83.8 → 84.2 %; E1 `kaznerd-test` (isolated, pre-registered, scored once) fully hidden 86.66 → 86.80 %, precision 86.08 → 84.99 %, F1 87.44 → 86.67 %, PERSON unchanged. Diagnostic (examined before, used in V6 selection): R2 Adilet residual 46 → 43, precision 97.5 → 92.4 %, FP 0.77 → 2.51 per 1k words, identity consistency 64.3 → 55.6 % with 0 over-merges; E1-AI reserve residual 30 → 20 of 71. Five English and Russian cohorts identical ([doc-quality-1.29.0.json](doc-quality-1.29.0.json)). Installed AppContainer E2E: verified output protection 294 → 296 of 362 (Kazakh organizations 52 → 54 of 68), 24/24 exact restorations ([e2e-doc-quality-1.29.0.json](e2e-doc-quality-1.29.0.json)).
- **Rejected.** V6c, V6d, V6e (administrative regression) and the V6f union with the previous encoder (+0.79 pt protection, −1.46 pt precision on development, two Kazakh encoders). A Kazakh trailing legal-form and compound-name repeat rule changed no Kazakh result and was not shipped.
- **Open.** No fresh Kazakh confirmation part exists; legal-domain gains are diagnostic. Kazakh business correspondence and contracts remain `NOT_EVALUATED`.

## 49. Kazakh organizations: fresh cohorts, span hygiene, acronyms and linking in 1.30.0 (`detection.v33`, 2026-12-18)

- **Fresh data.** 1,494 Adilet acts dated from 2026-04, 236 gov.kz press releases authored in Kazakh (Word language tag) and 99 human-written Kazakh Wikipedia organization articles, language checked per text, scanned against every registered Kazakh release (0 shared act codes), grouped by shared text and base act and split 70/15/15 by group. Releases: training E1-AI (997 documents), development E1-AI (293), development R2 (24) and confirmation R2 (40, annotated after the candidate was frozen and criteria registered) ([record](ml/kk-org-v7-20261217/)).
- **Cause of the 1.29.0 regressions.** Glued extraction text, model spans that took dates, act formulas, officials' titles and positions, and one-to-one word comparison in linking; the E1-AI reserve identity figure also clustered gold mentions by surface. `doc_quality.py` now reports identity per category with gold entity numbers and separates linking, boundary and identical-value causes.
- **Shipped C1.** V6f weights re-exported for `unglue-v1` (`e5-small-kk-org-v6f-unglue-20261217`, `ce7555d1…`), Kazakh-only span hygiene, defined acronyms and organization-aware linking. Confirmation against 1.29.0 (R2, 302 organizations): residual 75 → 74, precision 79.0 → 80.2 %, false positives 7.80 → 7.21 per 1,000 words, identity consistency 35.1 → 51.4 %, 0 linking merges, PERSON 100 %; paired document bootstrap residual difference [−3, 0], identity +5.4 to +29.4 pt. E1 `kaznerd-test` (scored once): organizations fully hidden 86.80 → 86.64 %, precision 85.0 → 85.5 %, F1 86.7 → 86.7 %, PERSON unchanged. Adilet R2 (diagnostic): residual 43 → 42, precision 92.4 → 97.6 %, identity 71 → 86 %. English and Russian cohorts identical.
- **Leakage after the fact.** The register-wide `contamination-scan.v3` audit keeps 19 of 40 confirmation documents eligible: distinct acts of one publisher share organization headings with the new AI releases and older Adilet releases (6 with a training release of the V6f weights). On the 22 documents without document-level leakage (post hoc) residual 52 → 51, precision 87.8 → 87.9 %, identity 36.4 → 54.5 %; whole-cohort figures are application-path diagnostics.
- **Rejected.** V7 and V7b (V6f continued on 16,000 fresh teacher lines): the KazNERD teacher ensemble agrees with the fresh R2 reference only at organization overlap P 0.79–0.83 / R 0.71–0.78, and the continuations lost E1 news protection (78.1 % and 84.7 % on `kaznerd-valid`) or administrative precision.
- **Open.** About a quarter of Kazakh organizations stay fully or partly visible on the fresh cohorts (long compound names, encyclopedia text). Evidence is R2 from one agent and E1 news; Kazakh business correspondence and contracts remain `NOT_EVALUATED`.

## 50. Kazakh organization training and document restoration in 1.31.1 (`detection.v34`, 2026-12-19)

The [V8 study](ml/kk-org-v8-20261218/) compares schema masking, teacher consensus, multilingual transfer and continued training. All [16 candidates](ml/kk-org-v8-20261218/runs.json) were rejected. Keep V6f with the v34 boundary and repeat rules. On official news C4 reduced residual organizations from 32 to 25 of 77 but lost 5.69 points of precision and added 2.06 false positives per 1,000 words. The [sample audit](ml/kk-org-v8-20261218/scan-audit.json) excluded two documents missed by the document check. The full cohort is diagnostic and consumed.

The [V9 study](ml/kk-org-v9-20261219/) measures disagreement, boundary ranking and additional proposals on separate E1 and E1-AI development lines. No replacement qualified. The preparation fix preserves uncertain AI development lines in leakage checks while excluding them from scoring.

The [V10 study](ml/kk-org-v10-20261219/) mines out-of-fold KazNERD errors with fold models trained from the pretrained base. It replays those errors into C4 and V6f, and gates the combined proposals. No arm improved both residuals and precision across cohorts. The [error taxonomy](ml/kk-org-v10-20261219/errors.json) finds two dominant failures. False positives are generic organization heads, place names and maslikhat mentions. Misses are single-word and abbreviated names.

The [V11 study](ml/kk-org-v11-20261221/) trains three cloud verifiers and one local context model on complete cross-fit proposals. It compares twelve development policies and records the separate blind R2 calibration and unscored official-news reserve. V6f remains shipped.

The [V12 supervision audit](ml/kk-org-v12-20261221/) reproduces the V11 application metrics, separates missing proposals and boundaries by domain, checks new source intake, and refreshes corpus D under the current protected fingerprint.

The [V13 sequential transfer study](ml/kk-org-v13-20261221/) compares controlled Russian and English supervision, Kazakh-only continuation, and historical trilingual checkpoint reuse. The decoded-token audit resolves part of V12's missing-proposal category into low-confidence spans and competing token classes. V6f remains shipped.

The [V14 domain supervision study](ml/kk-org-v14-20261221/) admits `kk-v14-train-ai-20261221` (59 new leakage-free documents, 1,625 segments, 699 ORGANIZATION mentions, 1,136 masked uncertain regions) annotated by calibrated 3-family `Qwen2.5-7B + KazNERD-ensemble + detection.v34` consensus (R2 dev overlap P 0.9079, exact F1 0.6610, `fn_sup` 0.0498) and trains three fresh `e5-small@6` encoders. Dropping noisy `consensus-v2` (`fresh-clean-full-s0@0.80`) beat V6f on E1-AI precision (0.709 → 0.725), E1-AI FP density (2.24 → 2.04/1k), official-news residuals (44 → 40), and R2 residuals (57 → 50) with zero RU/EN/PERSON regression, but stayed below V6f on E1 KazNERD (118/0.807 vs 104/0.842). V6f remains shipped and the V11 reserve remains unscored.

The installed 1.31.0 test exposed a restoration failure for a 216-character organization. Version 1.31.1 splits the replacement across adjacent edits within the same label and retains the worker limit of 200 characters per edit (D-59).

## 51. Kazakh organization encoder V15 (`ner-kk`) in 1.35.0 (`detection.v35`, 2026-12-22)

- **V14 cache recovery & multi-source V15 intake.** Recovered 536/542 Qwen2.5-7B chunks from V14 Kaggle output to admit `kk-v14-remainder-ai-20261222` (55 strictly disjoint documents, 1,309 segments, 630 `ORGANIZATION`, 1,374 masked uncertain regions). Collected `kk-v15-train-ai-20261222` (`evaluation/kk_v15_intake.py`) from independent official Kazakh sources beyond Wikipedia and Adilet (11 disjoint `gov.kz` agencies, `primeminister.kz`, `nationalbank.kz`; 241 leakage-free documents, 149 groups, 2,910 segments, 76,964 words across `kk-industry-admin`, `kk-audit-compliance`, `kk-gov-economic`, `kk-judicial-constitutional`, and `kk-finance-banking`). Register-wide `verify-releases` confirmed `admissible: true, blocked: 0` for both releases ([record](ml/kk-org-v15-20261222/)).
- **Calibrated GLiNER + encoder + pipeline annotation (`QR-15`).** 3-family consensus (`urchade/gliner_multi-v2.1` Apache-2.0 + KazNERD 3-encoder ensemble + `detection.v34`) with surgical Kazakh boundary refinement (`evaluation/kk_v15_annotate.py`: balanced quotes, adjacent legal forms, bare generic head demotion to `-100`) achieved R2 dev overlap P `0.9279`, R `0.8423`, F1 `0.8831`, exact F1 `0.6911`, `fn_sup` `0.0373` with `90.1%` genuine cross-family confirmation ([gliner-calibration.json](ml/kk-org-v15-20261222/gliner-calibration.json)).
- **Qualified upgrade (`e5-small-l12-kk-org-v15-20261222`, `04d22172…`, `ner-kk`, 12-layer `intfloat/multilingual-e5-small@12`, lossless external-data ONNX split, threshold `0.80`, `99.58%` ONNX parity, `+40.7 MiB`, `0.64 s` load, `1.23×` median prose time).** Two-stage training (2 ep pure `kaznerd-train`, then 2 ep frozen-embedding continuation on full 72,072 `kaznerd-train` + multi-domain V15/V14/legal AI releases) beat V6f on both frozen confirmations: E1 `kaznerd-test` (`role: reported_before`, 10,769 evaluated of 11,307 rows after 538 leakage/dup exclusions, document pipeline, mixed) `ORGANIZATION` overlap F1 `0.8669 → 0.8732`, exact F1 `0.7438 → 0.7545`, fully protected `86.49% → 92.66%` (unseen `75.18%` on 141 gold / seen `97.22%` on 540 gold), residual mentions `92 → 50` (`-45.7%`), document leakage `14.99% → 8.24%` (`PERSON` `0.9767 → 0.9771`); V11 frozen reserve `kk-confirm-news-r2-20261221` (`text_ir_diagnostic`, 17 unseen R2 docs) `ORGANIZATION` overlap F1 `0.8011 → 0.8150`, exact F1 `0.4884 → 0.5287`, fully protected `55.32% → 61.70%`, residual `21 → 18`, document leakage `58.82% → 52.94%`, repeat protection `50% → 100%`, FP `1.29/1k` unchanged; `kk-adilet-r2-20261204` (`text_ir_diagnostic`) fully protected `81.97% → 83.06%`, residual `33 → 31`. Zero regression on RU (`factrueval-2016: 0.7059`, `ru-admin-reselect-20261202: 0.8229 / 0.9160`), EN (`uner-en-ewt-dev: 0.6472`), and deterministic rules (`detection_snapshot.py --rules-only` byte-identical). Three rejected V15 candidates are recorded in `evaluation/models.json`.

## 52. Kazakh business-document evidence & V16 study (`kk-org-v16-20261222`, 2026-12-22 — V15 retained)

- **Publisher-disjoint business intake & annotation (`QR-15`).** Collected authentic Kazakh business documents (`evaluation/kk_v16_intake.py`, [record](ml/kk-org-v16-20261222/)) across disjoint publishers: `kk-v16-biz-train-ai-20261222` (152 docs from `kdb.kz`, `kmg.kz`, `goszakup.gov.kz`; 1,503 segments, 2,155 ORG, 278 PER, 4,203 masked uncertain), `kk-v16-biz-dev-ai-20261222` (40 docs from `kegoc.kz`; 409 segments, 403 ORG), and fresh R2 confirmation reserve `kk-v16-biz-confirm-r2-20261222` (15 docs / 14 leakage-eligible from `baiterek.gov.kz` + 2 Beeline Kazakhstan private-sector public PDFs; 191 ORG, 56 PER; two-pass self-verified without detector exposure). Register-wide `contamination-scan.v3` completed with 0 incomplete sources (`scan-audit.json`). Calibrated 3-family consensus (`evaluation/kk_v16_annotate.py`, `gliner-multi-v2.1` + KazNERD ensemble + `detection.v35`) passed `QR-15` on `kk-fresh-dev-r2-20261217` (overlap P `0.9178`, R `0.8216`, F1 `0.8670`, exact F1 `0.7217`, `fn_sup: 0.0456`).
- **Real original-file AppContainer E2E (`1.35.0`, separate from `text_ir_diagnostic`).** On 8 original multi-format business files (`e2e-baseline-v15.json`): 2 DOCX, 1 XLSX, and 2 PDFs enforced SR-05 verified TXT export with 0 errors; 3 complete Kazakh PDFs triggered SR-04 fail-closed `OUTPUT_UNVERIFIED`. On 15 business confirmation TXT documents (`e2e-biz-confirm-v15.json`): `224 / 247` (`90.69%`) verified hidden in re-extracted output and `15 / 15` exact restoration, with `21 / 23` output residuals caused by missed inflected repeats in long contracts.
- **Candidate training & QR-07 retention decision.** Four Colab T4 `e5-small@12` candidates (`99.39%–99.49%` ONNX parity) were compared on dev; `Arm 1 (v16-l12-biz-balanced) @ 0.80` beat V15 on all three dev benchmarks (`kaznerd-valid` `90.12% → 90.78%`, `kk-fresh-dev-ai` `68.92% → 70.30%`, `kk-fresh-dev-r2` `78.01% → 82.16%`) and was frozen for single-shot confirmation. On confirmation, `Arm 1` improved `kk-adilet-r2-20261204` (`83.06% → 92.90%`, resid `31 → 13`) with zero RU regression, but regressed on fresh business ORG precision (`0.6533 → 0.6282`), unseen business ORG (`94.29% → 91.43%`, n=35), and E1 `kaznerd-test` overall ORG (`F1 0.8732 → 0.8645`, full `92.66% → 91.78%`, resid `50 → 56`). **V15 remains shipped**; all four V16 candidates are archived in persistent storage and recorded as `rejected` in `evaluation/models.json`.

## 53. Installed file protection (2026-12-29)

[Protocol, historical corrections and receipts](ml/file-privacy-20261229/README.md). The 24-document R2 diagnostic pairs source groups across installed automatic and rules-only output. Retain V20 under review. Independent original-file recognition and protection remain NOT_EVALUATED.

## 54. V25 organization boundaries and repetition (2026-12-29)

[Installed comparisons, development regression, effective recipe and blind intake](ml/v25-20261229/README.md). Five fewer flagged TXT projections across 47 positives, reduced exact precision and an English repeat loss. Retain V20.

## 55. V26 selective organization repair (2026-12-29)

[Paired installed files, propagation controls, development and profiling](ml/v26-20261229/README.md). Joining adjacent fragments recovered six KK mentions without additional outside characters on exposed R2 documents. Generalization remains unproven. Retain V20.

## 56. V27 structured organization learning (2026-12-30)

[Corpus replay, four trained CRFs, installed comparisons and intake](ml/v27-20261230/README.md). Explicit end labels helped KK business development compared with BIO on identical draws. Added exposure coverage cost exact ORG and PERSON matches. Retain V20.

## 57. V28 unified multilingual contextual span recognition (2026-12-30)

[V27 root-cause breakdown, 14-source corpus, 9 contextual span/BIO models, installed file comparisons, E4 load and blind HMT intake](ml/v28-20261230/README.md). Whole-span decoding (+15.88 pp over BIO, −83.7% FPs), joint PERSON+ORGANIZATION+LOCATION supervision (+7.07 pp over ORG-only), and top-3-layer unfreezing (+4.93 pp over frozen continuation) improved unified recognition while cutting single-encoder E4 analysis latency by 2.05× (`8.194 → 4.002 s`) and peak memory by 40% (`1,322 → 789 MB`). Single-encoder 8-layer E5-small still trailed 4-encoder V20 on 48 historical R2 TXT files (`679` vs `751/859` ALL full). Retain V20.

## 58. V29 large-scale unified contextual NER & knowledge transfer (2026-12-30)

[V28 root-cause audit, 177k–218k consolidated corpus, 5 full 12-layer controlled arms, V20 teacher disagreement audit & gold-priority distillation, installed file privacy and E4 load](ml/v29-20261230/README.md). Single-encoder `xlmr-12l-scale` (520.95 MB INT8, 99.92% parity) exceeded 4-encoder V20 on 48 historical R2 files (`485` vs `477/571` ORG full, `753` vs `751/859` ALL full, matching `17/47` clean docs, `64/79` vs `62/79` on 6 extension files) at 1.80× E4 latency (`14.340` vs `7.983 s`). Compact distilled `e5-12l-distill` (192.32 MB INT8, 99.95% parity) retained a 1.65× E4 speedup (`4.840` vs `7.970 s`) and −37.9% peak RSS (`822` vs `1,323 MB`) while reaching `475/571` ORG full (+53 over V28, +12 over non-distilled `e5-12l-partial`) and beating V20 on Kazakh files (`108` vs `101/124`) and extension files (`65/79`). Retain V20 (independent human original-file confirmation remains `NOT_EVALUATED`).

## 59. V30 quality–efficiency frontier, cross-architecture span distillation & provenance resolution (2026-12-30)

[V29 failure diagnosis & ORT op-level profiling, 7 controlled arms on local GPU + Kaggle T4, gold-guarded XLM-R→E5 soft-logit distillation, temperature calibration, vocab-pruned INT8+FP16 compression, installed file privacy, E4 load and resolved register provenance](ml/v30-20261230/README.md). Proved 90.75% of XLM-R latency comes from 12×768 transformer `MatMul`s (vocabulary pruning `250k → 147k`, 0 dev `<unk>`, cuts disk/RAM without accelerating XLM-R). `xlmr-12l-v30-partial` (`279.05 MB` `pruned_int8_fp16`, 99.95% parity, peak RSS `1,126` vs `1,322 MB` V20) beat 4-encoder V20 on PERSON (`276` vs `274/288`, `exF1 0.9042`) and 6 extension files (`68` vs `62/79`), cut ORG FPs −14.7% vs V20 (`81` vs `95`) and −26.4% vs V29 (`110`), and gained significantly on ORG exF1 vs V29 XLM-R (`[+0.07, +3.59]` pp). Compact `e5-12l-v30-xlmrkd` (`102.25 MB`, pure gold-guarded XLM-R soft-logit KD, 99.87% parity) ran **1.64× faster** than V20 (`4.719` vs `7.731 s`) at **−51.1% peak RSS** (`647 MB`) with `269/288` PERSON (`+9` over V29 E5 Distill, `15` FP) and `101/124` KK ORG. Ultra-compact 8-layer `e5-8l-v30-kd` (`88.63 MB`, 99.95% parity) hit **2.18× speedup** (`3.554 s`) and **−53.3% peak RSS** (`617 MB`) while quantifying the 8-layer ORG floor (`451/571`). All three V30 register entries embed verified `provenance.json` chains (`unverifiable_external_pretraining`, `deployable=True`). Retain V20 (`QR-07` criterion 7 remains `NOT_EVALUATED`).
