# Kazakh ORGANIZATION encoder V6 (`ner-kk`, 1.29.0, `detection.v32`, 2026-12-17)

Type: measurement record. Aggregate counts and hashes only (`QR-04`). Model register: [models.json](../../../../evaluation/models.json).

## Data

- **Withdrawn source.** `kk-diverse-ai-v1` took 318 of 566 training and 75 of 121 development documents from `kaa-ml/kknews-dataset`, whose `kk` code denotes Karakalpak; the pinned Parquet holds 15,959 `uz` and 5,530 `ru` rows, confirmed on Colab CPU and Kaggle CPU ([source-audit.json](source-audit.json)). Both releases were withdrawn and V6a was stopped before its first checkpoint.
- **Corpus.** Rebuilt with `contamination-scan.v3` against protected fingerprint `ed08bba1…` ([corpus.json](corpus.json), [corpus-prepare.json](corpus-prepare.json)): KazNERD training (72,076 lines, 8,000 sampled per run), `kk-legal-ai-v1` 796, `kk-legal-complete-ai-v3` 1,216 and `kk-legal-person-ai-v2` 1,863 lines; development parts only for selection. No protected part is in training or development.
- **Ancestry.** Every V6 run continues the production parent checkpoint `e5-small-kk-c-ai-pytorch-2cd5beb4` (directory digest verified), `intfloat/multilingual-e5-small@6` base (`unverifiable_external_pretraining`).

## Evidence classes and exposure

| Set | Class | Role in this study |
| --- | --- | --- |
| `kaznerd-valid` | E1 | Development: epoch selection and application-pipeline comparison |
| `kaznerd-test` | E1, `reported_before` | Isolated regression check, scored once after criteria were fixed; no V6 decision used it |
| `kk-adilet-r2-20261204` | R2 | Diagnostic only: examined before and used to reject V6c–V6e |
| `kk-adilet-reserve-ai-20261212` | E1-AI | Diagnostic only: examined before; shares KazNERD teachers with the training corpora |

No fresh Kazakh confirmation part exists. Legal-domain gains below are therefore diagnostic, not independent confirmation.

## Candidates

All runs: lr and epochs as listed, batch 16, frozen embeddings, threshold 0.70, Kazakh ORGANIZATION development objective.

| Run | Change | KazNERD dev ORG F1 (model) | Adilet R2 residual ORG (of 183) | Reserve residual ORG (of 71) | Decision |
| --- | --- | --- | --- | --- | --- |
| production `c-ai` | — | — | 46 | 30 | baseline |
| V6c | lr 8e-6, 1 epoch, `o_weight` 1.4, `unglue-v1` | 87.80% | 56 | 30 | rejected ([v6c.json](v6c.json)) |
| V6d | V6c on all 72,076 KazNERD lines | 88.28% | 56 | 30 | rejected ([v6d.json](v6d.json)) |
| V6e | V6c on the raw view | 87.61% | 55 | 30 | rejected ([v6e.json](v6e.json)) |
| **V6f** | lr 2e-5, 2 epochs (epoch 1 kept), raw view, `o_weight` 1.0, `org_weight` 1.8 | **88.60%** | **42–43** | **20** | **shipped** ([v6f.json](v6f.json)) |

V6c–V6e raised news precision but lost recall on administrative acts. Their `o_weight` 1.4 penalises missed non-entity tokens and so favours predicting no entity; more news lines (V6d) and the input view (V6e) did not change that. Unions of each with the production encoder left both cohorts unchanged. V6f weights ORGANIZATION tokens 1.8× and is the first candidate that lowers residual leakage on both legal cohorts. The union of V6f with the production encoder was rejected on development: +0.79 pt fully protected over replacement, −1.46 pt precision, lower F1 and two Kazakh encoders per segment ([dev-v6f-union.json](dev-v6f-union.json)). A Kazakh trailing legal-form and compound-name repeat rule left both Kazakh cohorts unchanged and was not shipped.

## Qualification (`QR-07`)

Application pipeline (`real_data.py --pipeline document --language-mode mixed`), overlap match:

| Set | Metric | Production 1.28.0 | V6f |
| --- | --- | --- | --- |
| `kaznerd-valid` (dev) | ORG fully protected / residual (of 759) | 84.19% / 120 | 86.43% / 103 |
| | ORG overlap P / R / F1 | 83.78 / 86.56 / 85.15% | 84.18 / 88.01 / 86.05% |
| | PERSON fully protected | 98.15% | 98.15% |
| `kaznerd-test` (E1, isolated) | ORG fully protected / residual (of 682) | 86.66% / 91 | 86.80% / 90 |
| | ORG overlap P / R / F1 | 86.08 / 88.86 / 87.44% | 84.99 / 88.42 / 86.67% |
| | PERSON fully protected | 96.80% | 96.80% |

Pre-registered test criteria (ORG fully protected ≥ shipped; ORG precision ≥ shipped − 2 pt; PERSON fully protected ≥ shipped − 0.5 pt) all pass ([test-baseline.json](test-baseline.json), [test-v6f.json](test-v6f.json)). On news the model is neutral; its gain is on administrative text.

Document-quality harness on the shipped tree, same harness against clean `e416f40` ([doc-quality-1.28.0-baseline.json](doc-quality-1.28.0-baseline.json), [doc-quality-1.29.0.json](../../doc-quality-1.29.0.json)):

| Cohort (diagnostic for Kazakh) | Production | 1.29.0 |
| --- | --- | --- |
| Adilet R2 ORG residual / fully protected / precision / FP per 1k words | 46 / 74.86% / 97.52% / 0.77 | 43 / 76.50% / 92.35% / 2.51 |
| Adilet R2 docs without residual organization | 4 / 24 | 6 / 24 |
| Reserve ORG residual / fully protected | 30 / 57.75% | 20 / 71.83% |
| PERSON residual in any category (R2 / reserve) | 10 / 3 | 10 / 2 |
| Distinct organizations merged under one label | 0 / 0 | 0 / 0 |
| Identity consistency (R2 / reserve) | 64.3% / 53.8% | 55.6% / 21.4% |
| CUAD, Enron, CAP, Russian admin, Russian multidomain | — | identical on every metric |

Installed program (`installer/install.ps1`, AppContainer, [e2e-doc-quality-1.29.0.json](../../e2e-doc-quality-1.29.0.json) vs [installed-baseline.json](installed-baseline.json)): verified output protection 294 → 296 of 362 mentions; Kazakh organizations 52 → 54 of 68; English cohorts unchanged; 24/24 exact restorations; 0 extraction, write or output-verification failures.

Further gates: ONNX parity 99.15% (33,922 / 34,213 development rows); `provenance.py check` PASS; `detection_snapshot.py --rules-only` byte-identical to `e416f40`; same encoder architecture and size as the replaced model (resources in [load-1.29.0.json](load-1.29.0.json)).

## Limitations

- Precision on the Kazakh administrative reference falls from 97.5% to 92.4%: more words around organization names are hidden.
- One organization more often receives two labels in a document (lower identity consistency); distinct organizations are never merged.
- Kazakh business correspondence, contracts and non-news informal text remain `NOT_EVALUATED`; legal-domain gains lack a fresh confirmation part.

## Artifacts (persistent storage)

- ONNX `models/checkpoints/e5-small-kk-org-v6f-onnx-3bddce83` (directory digest `3bddce83…`), PyTorch `models/checkpoints/e5-small-kk-org-v6f-pytorch-52621140`.
- Rejected exports `e5-small-kk-org-v6{c,d,e}-onnx-*`; rollback copy of the previous encoder `e5-small-kk-c-ai-onnx-ae254948`.
