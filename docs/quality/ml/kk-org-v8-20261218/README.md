# Kazakh organizations: error-driven data cycle, consensus teacher and independent intake (kk-org-v8, 2026-12-18)

Type: measurement record. Aggregate counts and hashes only (`QR-04`). Registers: [datasets.json](../../../../evaluation/datasets.json), [models.json](../../../../evaluation/models.json). Predecessor: [kk-org-v7](../kk-org-v7-20261217/).

## 1. Why organizations stay visible (development evidence only)

Every gold organization of the development cohorts was classified under the 1.30.0 application path (`detection.v33`, V6f weights on `unglue-v1`): fully covered, missed, or cut on the left or right. Examined parts: `kk-fresh-dev-r2-20261217` (R2, 24 documents, 241 organizations), `kk-adilet-r2-20261204` (R2, development use, 183), `kaznerd-valid` (E1, 759). The confirmation cohorts were not examined.

| Cause | Evidence | Share of fresh-dev residuals |
| --- | --- | --- |
| Compound names cut at the first part: a quoted name without its type word («…» партиясының, "…" мемлекеттік мекемесі, «…» қайырымдылық қоры), a chain without its unit (… министрлігінің Заң қызметі департаменті), the country prefix, commissions under a body | 18 of 50 fresh-dev residuals were partial, 15 of them cut on the right | 36 % |
| Unseen names without an organization word in encyclopedia lists (enterprises, plants), international bodies and acronyms with case endings (ЕҚЫҰ-ға, СІМ) | 32 fresh-dev organizations missed entirely; encyclopedia 15, official news 9 | 64 % (missed) |
| Source-schema conflict in the main human corpus: KazNERD labels «"Ақ жол" партиясының төрағасы», «Ақтөбе қалалық мәслихатының депутаты» as one POSITION and hospitals or clubs as FACILITY, so the student learns that organizations inside them are not organizations — the annotation guide labels them | 326 POSITION, 125 FACILITY, 110 EVENT spans of `kaznerd-train` contain an organization head word; 1,883 such spans in the prepared training lines | — |
| Weak teacher boundaries: the KazNERD encoder ensemble that labelled the 1.30.0 fresh training release agrees with the development R2 reference at organization exact F1 0.36 (overlap P 0.83, R 0.67) | [teacher-calibration.json](teacher-calibration.json) | — |
| Text glued by old extraction (Adilet LegalRAG): lower-case words joined to the next word | 22 of 36 Adilet residuals | Adilet only |

`kaznerd-valid` residuals (103 of 759) are mostly news names the model never saw; the boundary causes above are rare there.

## 2. Pipeline boundaries (`detection.v34`)

A Kazakh model organization now runs to the type word of its compound name: a quoted name with its descriptor adjectives and type word, the country prefix before a capitalised body, a subunit after a genitive body, and a commission or council «жанындағы» a body. Extension crosses only adjectives (or one quoted name), never a verb, a sentence end or a person's position. A one-word organization core is no longer propagated onto the same word followed by a territorial noun (the newspaper «"Қарқаралы"» does not hide «Қарқаралы ауданы»). On the development cohorts (application path, `doc_quality.py`, [document-development.json](document-development.json)) the shipped weights under `detection.v34` fully hide 184 of 241 fresh-dev organizations (1.30.0: 171) at precision 0.900, and 150 of 183 Adilet organizations (147) at precision 0.976; `kaznerd-valid` (E1, `real_data.py --pipeline document`) is unchanged: 86.17 % fully hidden, 105 of 759 residual.

## 3. Supervision: calibrated consensus teacher (`kk-org-consensus-v1`)

`evaluation/kk_org_teacher.py` combines two annotators of each training document — the KazNERD encoder ensemble (independent of the student, strong on news) and the shipped application path (stronger in-domain) — by a rule fixed on the development R2 reference before annotation. Spans one annotator proposes alone become uncertain regions, never negatives (`QR-02`). Gate: accepted-span overlap precision ≥ 0.90 and at most 10 % of reference organizations left as negative supervision; selection: highest exact F1.

| Rule | Exact F1 | Overlap P | Overlap R | Organizations taught as negatives |
| --- | --- | --- | --- | --- |
| ensemble (the 1.30.0 teacher) | 0.362 | 0.831 | 0.668 | 13.3 % |
| **pipeline** (chosen) | **0.678** | **0.900** | **0.863** | **5.0 %** |
| agree | 0.650 | 0.942 | 0.780 | 5.4 % |
| union | 0.649 | 0.825 | 0.905 | 5.0 % |

Release `kk-fresh-train-consensus-20261218` (E1-AI, the same 997 documents as `kk-fresh-train-ai-20261217`, one `release_family`): 36,802 ORGANIZATION, 3,278 PERSON, 31,562 uncertain regions ([teacher-annotation.json](teacher-annotation.json)). Limits: the calibration reference is R2 (single agent) and only 24 documents; the pipeline teacher was developed on the same development reference, so its agreement is optimistic; candidates trained on the release inherit the exposure of `ner-kk` and `ner-org`.

## 4. Independent intake (`kk-fresh-intake.v2`)

The 1.30.0 intake passed the sample-level scan, yet the register-wide document audit kept only 19 of 40 confirmation documents eligible: acts of one publisher share headings, signature blocks and organization names. Version 2 (`evaluation/kk_fresh_intake.py`) checks document independence before any annotation: a rare line or 8-word shingle (document frequency ≤ `entity_context_max_df`) shared with a registered Kazakh evaluation or development document excludes a document; context shared only with learning documents keeps it in training; publishers, near duplicates and rare shared context join documents into one group; publishers already learned from stay in training and publishers already evaluated stay out of it. After annotation, `verify-releases` runs the register's own `real_data.document_leakage` over the register plus the candidate releases. Receipt: [intake.json](intake.json).

Kazakh Wikipedia could not be collected on 2026-12-18 (the API rate-limits clients without contact details, which are not sent); the business correspondence and contract question stays open: the court-decision bank was unreachable again and approved model contracts are templates without real organizations (`QR-02`). Both remain `NOT_EVALUATED`.

## 5. Learning experiments (development only, [development.json](development.json))

All candidates are `multilingual-e5-small@6` token classifiers on the `unglue-v1` view, scored on the application path. Continued runs start from the V6f checkpoint (lr 2e-5, 2 epochs); "from the base model" runs start from the public base (lr 5e-5, 3 epochs). Corpora: A (1.30.0 fresh release, ensemble labels), B (consensus v1), C (consensus v2). Fresh / Adilet: residual organizations of 241 / 183 and overlap precision (`doc_quality.py`, Windows); `kaznerd-valid` (E1): fully hidden and overlap precision of 759.

| Arm | Data | Fresh R2 | Adilet R2 | kaznerd-valid |
| --- | --- | --- | --- | --- |
| shipped weights, `detection.v34` | — | 57 / 0.908 | 33 / 0.994 | 86.17 % / 0.844 |
| A0 | V6 recipe + schema masking | 58 / 0.892 | 31 / 0.877 | 88.14 % / 0.814 |
| A1 | all KazNERD (masked) + legal releases | 70 / 0.931 | 42 / 0.987 | 87.09 % / 0.827 |
| A4 | A1 + 1.30.0 ensemble labels of the fresh documents | 42 / 0.890 | 20 / 0.772 | 88.14 % / 0.823 |
| B1 | A1 + consensus v1 | 34 / 0.894 | 19 / 0.845 | 88.01 % / 0.838 |
| B2 | KazNERD + consensus v1, no legal releases | 43 / 0.843 | 18 / 0.882 | 85.11 % / 0.831 |
| A1s, B2s, B3s | base model: A1 data; KazNERD + consensus; + Russian and English | 72, 56, 43 | 38, 21, 17 | 86.17, 77.47, 83.14 % |
| C1 | A1 + consensus v2 | 36 / 0.853 | 20 / 0.924 | 89.46 % / 0.813 |
| **C2** | **KazNERD (masked) + consensus v2, no legal releases** | **45 / 0.877** | **15 / 0.907** | **86.17 % / 0.834** |
| C3 | C1 + Russian and English organization corpora | 45 / 0.859 | 21 / 0.919 | 86.96 % / 0.817 |
| C3s | base model: C2 data + Russian and English | 34 / 0.851 | 17 / 0.898 | 85.90 % / 0.780 |

What the arms show:

- **Schema masking and the full KazNERD** help news: every continued arm with the whole masked KazNERD reaches 87–89 % on `kaznerd-valid` (V7 fell to 78 % without masking and with 16,000 teacher lines).
- **Supervision quality decides the fresh domains.** With the same documents, the 1.30.0 ensemble labels (A4) cut fresh residuals 57 → 42 but drop Adilet precision to 0.772; consensus labels (B1) reach 34 at 0.894 and 0.845. Consensus v2, made after the development analysis showed state names learned as organizations, removed most of the remaining Adilet false positives (B1 → C1 precision 0.845 → 0.924).
- **Old ensemble-labelled legal releases cost precision**: dropping `kk-legal-*` (C2 against C1) raises fresh precision 0.853 → 0.877 and lowers Adilet residuals 20 → 15, at fewer fresh-domain gains (45 against 36).
- **Multilingual data**: adding the Russian and English organization corpora helps a model trained from the base (B2s → B3s: fresh residuals 56 → 43, `kaznerd-valid` 77.5 → 83.1 %) but not a continuation of the Kazakh V6f (C1 → C3: 36 → 45). Models from the base model stay below the shipped weights on news (≤ 86 %); the specialized continued encoder is retained.
- **Seed variance**: C1 with seed 1 differs from seed 0 by 7 fully protected organizations on each development cohort (about 3 points); smaller differences are noise.

Selection ([selection-rule.json](selection-rule.json), fixed before the C-arm news results): lowest fresh + Adilet residual among arms with `kaznerd-valid` fully hidden ≥ 86.17 %, its overlap precision ≥ 0.824 and fresh precision ≥ 0.85. C1 (precision 0.813), C3 (0.817) and C3s (85.9 %, 0.780) fail; **C2 is selected** (60 against 90 residual). The selected arm was trained in a Colab runtime that was reclaimed with its PyTorch checkpoint, so the recipe was retrained on the workstation from the re-prepared corpus D (the confirmation cohort registered) for a complete artifact chain; that model is the candidate.
