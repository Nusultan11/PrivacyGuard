# V25 · Organization boundaries in exported files

**Reject the three inference probes. Retain V20 under review.** The strongest probe helped fragmented Kazakh mentions. In English it could remove the seed needed to find another occurrence. The additional panel showed no net gain in protected mentions. Latency exceeded the [QR-07 budget](../../../QUALITY.md#qr-07-local-product-statistical-model-qualification). Independent quality remains **NOT_EVALUATED** and external dispatch **BLOCK**.

## What changed in the files

[Paired results](results.json) compare automatic Workspace exports on 1.40.0 with a research hook in the installed host. AppContainer extraction, policy, writer, verification and same-account restoration ran unchanged. The [baseline](../file-privacy-20261229/README.md) replay matched every published cell, inventory, status and source hash, including rules-only results. Package, four model digests, policy and rule inventory matched. Fresh runtime tree and Git hashes differ. These runs used the dirty 4c874e7 checkout. No product code, policy, weights or thresholds changed.

The fixed first eight records per source reproduce the earlier 24 R2 files. The next eight per source add 24. These are historical self-verified TXT projections. One original-panel document is negative. A flag means incomplete writer coverage or a case-folded literal anywhere in the re-extracted file or name. A literal can be a substring unrelated to the entity. False positives below are unmatched evaluated predictions, so overextension can cost precision without increasing that count.

| Arm | Original flagged / 23 | Additional flagged / 24 | Fully protected / 859 | ORG protected / 571 | Unmatched PERSON + ORG |
|---|---:|---:|---:|---:|---:|
| V20 | 14 | 16 | 751 | 477 | 110 |
| Single extension | 13 | 15 | 754 | 480 | 110 |
| Extension plus exact repeats | 13 | 15 | 754 | 480 | 141 |
| Overlap bridge | 10 | 15 | 760 | 486 | 110 |

The bridge cleaned five documents and newly flagged zero. The descriptive change in clean-document rate was +10.64 percentage points (95% interval +2.13 to +20.45, paired bootstrap over 38 source groups, PCG64 seed 0, 2,000 draws). Original-panel protection rose from 326 to 335 of 360. Additional-panel protection stayed at 425/499 with a clean-rate interval of 0 to +15 points. Candidate design used exposed diagnostics and intermediate observations. The panels share sources. Neither interval establishes generalization.

| ORG by language | Fully protected | Flagged positive files | Exact F1 | Overlap F1 |
|---|---:|---:|---:|---:|
| KK | 101 → 108 / 124 | 7 → 4 / 15 | .7729 → .8361 | .8720 → .8689 |
| RU | 261 → 263 / 313 | 10 → 9 / 16 | .7519 → .7201 | .8497 → .8484 |
| EN | 115 → 115 / 134 | 11 → 10 / 16 | .8346 → .8000 | .9098 → .9057 |

Pooled ORG exact F1 fell from .7750 to .7624 and directional overlap precision from .8445 to .8414. The paired difference interval for overlap F1 was −.0049 to −.0006. Partial coverage fell from 33 to 22, unmasked rose from 52 to 53 and literal hits rose from 63 to 65. ORG unmatched density stayed at 0.80036 per thousand characters. PERSON counts were identical across arms (274/288 fully protected). Every arm restored 47/47 applicable files by ordered text. Mask-only regions have no independent reversibility claim. Other category gold, reviewed operation, true mixed-language documents, Edge and native-format effectiveness remain unmeasured.

## Mechanism and controls

The [trace](../../../../evaluation/v25.py) compares shipped raw ONNX decoded spans with the final edit union on the original panel. Of 23 unsafe ORGs, 13 were partial, eight unmasked and two covered locally with a residual elsewhere. No extraction mismatch, policy gap or verification failure explained this panel. The following exclusive classification uses a separate forward pass on each affected line. Document counts overlap.

| Earliest visible limitation | Mentions | Files |
|---|---:|---:|
| ORG output too narrow | 12 | 7 |
| No overlapping decoded span | 4 | 3 |
| Other class only | 3 | 2 |
| Covering ORG below shipped threshold | 2 | 2 |
| Literal elsewhere | 2 | 1 |

One unsafe line occurrence had both script routes active. On 11 unsafe mentions the inactive encoder returned a covering ORG above its own cutoff, including seven in KK. None required tokenizer overflow in the first active route probe. This cannot distinguish subword errors from learned BIO decisions. No complete above-threshold raw ORG disappeared solely downstream on the 21 local failures. Two had overlapping predictions of a different type. The detector resolves connected evidence by union. A contained or conflicting type can change recognition without causing exposure.

Surface probes overlap. Unsafe counts were 10/146 repeated mentions, 5/125 with another exact predicted anchor, 2/12 short uppercase forms, 1/12 legal-form matches, 3/53 institution cues, 4/28 suffix matches and 3/20 on mixed-script lines. Four unsafe values contained quotes. These are lexical proxies. Neither shared identity, grammatical case nor true bilingual content follows from a string match.

* [Single extension](../../../../evaluation/v25_run.py) accepts an inactive encoder span up to 160 characters containing exactly one accepted ORG. The repeat arm adds non-overlapping case-sensitive whole occurrences of uppercase or multiword anchors, bounded to 3–100 characters. It added 31 unmatched predictions with zero extra protected mentions. The application already learns aliases, acronyms and inflected variants in [document_names.py](../../../../src/privacyguard/document_names.py).
* [Bridge](../../../../evaluation/v25_bridge.py) permits partial intersections and multiple fragments if every intersected primary finding is ORG. Both methods use original character offsets, unchanged .80 KK and .75 multilingual cutoffs and the existing union resolver. These are isolated diagnostic injections outside the shipped registry. They cannot ship as implemented. The single-extension plan uses baseline predictions from a first pass. The bridge has no cross-file state or access to gold.
* The gain came from KK business acts (+7 mentions) and RU legal-regulatory (+2). US tax (+2) offset US federal claims (−2). A [paired propagation probe](../../../../evaluation/v25_context.py) on the English loss observed equal overlap hits before propagation. Only V20 gained a further hit during propagation. Loss of a repeated literal also removes credit at a covered occurrence. Wider boundaries can change which seed the document pass learns. Keep the original seed available in the next experiment.

## Data and alternative hypotheses

[Recipe replay](recipe.json) verifies the archived V24 corpus SHA-256, prepared stream hashes, per-source caps, repeats, coverage, masked rows and ordered training text digest. It reproduced 287,185 selected draws plus 19,212 uppercase views across 18 sources. The trainer reported 309,415 windows. The reconstructed fit digest adds labels and offsets, absent from the old receipt. No independent per-step optimizer log survives. No V25 fitting or export took place.

**CAP v2 attrition resolved.** Replaying document leakage with CAP training and just CAP R2 development blocked 180/180 training documents by shared source group. No matching source record or source hash was needed. The archive requested CAP, yet none reached sampling at the planned two repeats. Keep the exclusions. Source new disjoint groups. The current effective recipe guard refuses an empty requested pool.

In complete draws before uppercase views EN had 74,318 ORG spans, RU 25,760 and KK 3,127. KK included 821 suffix matches and 322 institutional cues. RU had 11,973 LOCATION-bearing draws without ORG. These are imperfect hard-negative candidates with uncertain spans masked. The [V24 enrichment](../../../../evaluation/v24_annotate_loc.py) preserved existing PERSON and ORG labels and rejected overlapping LOCATION proposals. It could not repair systematic boundary disagreement. V24 shared three teachers per historical AI panel. Neither that evidence nor language imbalance isolates a causal effect of negative supervision or multilingual interference. Direct complementary spans and costly overextension justified testing routing before further unified training, distillation or changing encoders.

[Development regression](dev.json) used the first 256 SHA-256 ordered eligible V24 development lines per selected source, or all if fewer, on identical installed Detector inputs. Historical exposure applies. E1 exact ORG hits changed by −1 on KazNERD, zero on MAPA and +1 on TAB. E1-AI KK business was unchanged. RU lost two exact hits on only eight eligible lines. These recognition-only checks do not measure document coverage. No fresh leakage scan, protected reserve, confirmation, threshold search or model selection claim.

## Operations and independent preparation

[Serial E4](load-serial.json) measured three interleaved fresh hosts per arm on 40 multilingual load_app prose paragraphs after other ML jobs ended. Median analysis grew from 7.70 to 16.49 s (2.14×), throughput fell from 3,489 to 1,630 characters/s, peak host working set rose from 1,322 to 1,341 MB and model initialization stayed near 2 s. [Concurrent run](load.json) also exceeded 2×. No additional model bytes. The exact production ONNX files were reused directly. There is no new export to compare, no fresh training-framework parity result and no production qualification.

[Intake register](intake.json) tracks unadmitted originals separately until a release and fresh register-wide scan are available. The original [CMA financial CSV](https://www.gov.uk/government/publications/cma-spending-over-25000-september-2026) contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). Keep personal and third-party material out of redistribution. Installed confirmation.prepare produced 208 elements, identical inventories and two verified blank PERSON/ORG forms. No predictions, reviewer assignments or disclosures. Two Federal Register PDF originals failed extraction with FORMAT_INVALID and remain excluded. Source URLs and digests are retained. Independent visual comparison, private reviewer ACLs and identities, double review, adjudication and release remain outstanding. Follow the [custodian workflow](../file-privacy-20261229/README.md#blind-original-file-intake). One issuer cannot power a cell. Apply the existing frozen protocol and multiplicity budget before any confirmation.

## Reproduction

Use the project venv, fresh scratch runtime R and a fresh private directory P outside Git. From the repository root run the following with local storage configured. O is a new aggregate directory. The serial benchmark runs without competing research jobs. Use the repository version of the harness with the pinned source package. Later register and Git metadata change build hashes.

```text
python evaluation/file_privacy.py R P/baseline --limit 8
python evaluation/v25.py R P
python evaluation/v25_recipe.py P/recipe.json
python evaluation/v25_run.py R P --limit 16
python evaluation/v25_bridge.py R P
python evaluation/v25_context.py R P
python evaluation/v25_dev.py R P/dev.json
python evaluation/v25_load.py R P/load.json
python evaluation/v25_load.py R P/load-serial.json
python evaluation/v25_report.py P O
```

The initial route probe assumed exclusive routing and stopped. Its corrected dual-route rerun matched all baseline rows. The first paired driver wrote all 48 immutable shards before an invalid Windows RSS handle stopped summary creation. The report uses those shards, cross-checks all original rows and pairs the bridge by group and ordinal. The driver now uses the tested pointer-width handle. The original hash is recorded separately. Both E4 receipts use fresh dedicated runs. Replay the report against the same private counts to verify aggregate equality. Keep private rows and review files outside Git.

Production provenance passed. With the scratch runtime, pytest passed 609 tests across test_v25, test_file_privacy, test_ml_pipeline, test_provenance, test_ai_annotation, test_ner, test_doc_quality, test_detection and test_heldout_cohort. All five V25 tests passed after adding the script and intake pin check. No full release suite or release claim.
