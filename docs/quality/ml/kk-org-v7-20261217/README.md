# Kazakh organizations: fresh cohorts, span hygiene, acronyms and linking (1.30.0, `detection.v33`, 2026-12-18)

Type: measurement record. Aggregate counts and hashes only (`QR-04`). Registers: [datasets.json](../../../../evaluation/datasets.json), [models.json](../../../../evaluation/models.json).

## Why 1.29.0 regressed

Diagnosis on the examined Adilet references (development use only):

- The LegalRAG text behind both Adilet references lost spaces and line breaks (a lower-case word glued to the next capitalised name, a name glued to the following year). V6f reads the raw view, so a recognised name took the glued neighbour; the same organization then got several spellings and labels (identity 64.3 → 55.6 %) and extra hidden words (precision 97.5 → 92.4 %). On fresh text with normal spacing V6f is not less precise than its predecessor: on the fresh development reference the predecessor had precision 0.65 and 18.75 false positives per 1,000 words, V6f 0.86 and 5.36.
- Model spans kept dates, operative formulas («ШЕШТІ», «ҚАУЛЫ ЕТЕДІ»), officials' titles and positions («... әкімінің», «... вице-министріне»), lone generic and document words («Ұйым», «Регламентін») and Roman numerals.
- The linker compared organization words one to one: a territorial prefix, «аудандық»/«ауданы», a possessive-case chain, a spelled-out legal form or a glued word kept one organization under several labels.
- The E1-AI reserve's identity figure counted gold clusters by surface; differently named gold mentions with the same surface (a newspaper and an akimat named after the same town) inflated over-splits. Identity is now reported per category with gold entity numbers where they exist, and over-splits and merges are separated into linking, recognition-boundary and identical-value causes (`doc_quality.py`).

## Data (fresh, disjoint)

[intake.json](intake.json) (`evaluation/kk_fresh_intake.py`): 1,494 Adilet acts dated 2026-04-01 or later (after LegalRAG, 2026-03-10), 1,550 gov.kz press releases, 99 Kazakh Wikipedia organization articles. Language checked from each text (76 Adilet, 17 press, 13 Wikipedia texts rejected); press releases kept only with a Kazakh Word authoring tag and no other (1,314 rejected, translation guard); Wikipedia only human-created, without Content Translation tags, with at least two editors; 11 acts about private persons removed. `contamination-scan.v3` against every registered Kazakh entry and the withdrawn `kk-diverse` releases (the quarantined Adilet corpus read to its last complete record), plus a document-side containment test for long documents; 0 of 1,344 fresh act codes among the 671 codes of registered releases. 1,648 documents in 1,136 source groups (shared non-boilerplate shingles ≥ 20 %, Jaccard ≥ 0.75, same base-act title), split 70/15/15 by group; press releases development/confirmation only.

| Release | Role | Class | Documents | Annotation |
| --- | --- | --- | --- | --- |
| `kk-fresh-train-ai-20261217` | training | E1-AI | 997 | KazNERD 3-encoder ensemble on `unglue-v1` + `kk-org-curate-v1`; 37,032 ORG, 3,410 PERSON, uncertain regions masked |
| `kk-fresh-dev-ai-20261217` | development | E1-AI | 293 | same ensemble, uncurated (5,711 ORG, 1,104 PERSON) |
| `kk-fresh-dev-r2-20261217` | reference (development use) | R2 | 24 | direct two-pass agent annotation with PERSON and ORGANIZATION identity numbers (241 ORG, 28 PERSON) |
| `kk-fresh-confirm-r2-20261217` | reference (confirmation) | R2 | 40 | same, annotated after the candidate was frozen and criteria registered, no detector run before scoring (360 mentions) |

Calibration: the ensemble passed the `kaznerd-valid` gate (ORG overlap P 0.90 / R 0.96, PERSON 0.98 / 0.99; [ai-train-calibration.json](ai-train-calibration.json)) but agrees with the fresh R2 reference only at ORG overlap P 0.79–0.83 / R 0.71–0.78 and exact ≈ 0.4 ([ai-domain-agreement-dev-r2.json](ai-domain-agreement-dev-r2.json)). The agent's blind KazNERD check: PERSON P 0.96 / R 0.98; ORGANIZATION disagreements are KazNERD schema choices (organizations inside POSITION spans, facilities, products) except three bare «Үкімет», which the guide now marks ([agent-validation-kaznerd.json](agent-validation-kaznerd.json), [annotation guide](../../../developer/annotation-guide.ru.md)). Teacher correlation: all Kazakh AI releases and the `ner-kk` ancestry share KazNERD; the R2 cohorts do not.

Not covered: Kazakh business correspondence and contracts (no rights-cleared public source; the court-decision bank was unreachable), informal and social text. They stay `NOT_EVALUATED`; acts naming companies are the business-subject proxy.

## Candidates (development only, [development.json](development.json))

All under the `detection.v33` pipeline unless stated. Fresh dev R2: residual of 241 / precision / identity; Adilet R2: residual of 183 / precision / identity; `kaznerd-valid` E1: fully hidden / residual of 759.

| Candidate | Fresh dev R2 | Adilet R2 | kaznerd-valid | Decision |
| --- | --- | --- | --- | --- |
| 1.29.0 (pipeline and encoder) | 80 / 0.864 / 37 % | 43 / 0.924 / 71 % | 86.43 % / 103 | baseline |
| V6f raw | 70 / 0.901 / 59 % | 43 / 0.975 / 71 % | 86.43 % / 103 | alternative |
| **C1: V6f weights, `unglue-v1`** | **70 / 0.901 / 59 %** | **42 / 0.976 / 86 %** | **86.17 % / 105** | **selected** |
| V7: V6f + 16k fresh teacher lines, lr 2e-5, ORG ×1.8 | 70 / 0.884 / 80 % | 32 / 0.773 / 68 % | 78.13 % / 166 | rejected |
| V7b: same, lr 1e-5, ORG ×1.0 | 72 / 0.922 / 70 % | 38 / 0.907 / 68 % | 84.72 % / 116 | rejected |
| predecessor c-ai | 67 / 0.706 / 56 % | 46 / 1.000 / 82 % | — | reference |

Retraining on teacher labels of new domains lost news protection and administrative precision: the teacher is weaker in-domain than the student. C1 matches the raw view on fresh text and keeps glued administrative text consistent (identity 71 → 86 %), at 2 KazNERD mentions (camel-case brand names split by the view).

## Confirmation (scored once, [preregistration.json](preregistration.json), [confirmation.json](confirmation.json))

`kk-fresh-confirm-r2-20261217`, 40 documents, 302 organizations, application pipeline:

| | Candidate 1.30.0 | 1.29.0 | c-ai on 1.29.0 pipeline |
| --- | --- | --- | --- |
| ORG residual / fully hidden | 74 / 75.5 % | 75 / 75.2 % | 75 / 75.2 % |
| ORG overlap precision / FP per 1k words | 80.2 % / 7.21 | 79.0 % / 7.80 | 51.3 % / 28.56 |
| ORG identity consistency (gold numbers) | 51.4 % (19/37) | 35.1 % (13/37) | 31.6 % |
| Linking merges of distinct organizations | 0 | 0 | 0 |
| PERSON fully hidden | 100 % | 100 % | 100 % |

Paired document bootstrap (10,000): residual difference [−3, 0], precision +0.2 to +3.0 pt, identity +5.4 to +29.4 pt. By domain the residual is equal or lower (administrative 8/8, acts naming companies 13/13, press 13/13, encyclopedia 40/41). All six criteria pass; the gain is mainly identity and precision, not leakage: about a quarter of organizations stay fully or partly visible, most in long compound names and encyclopedia articles.

**Leakage after the fact.** The register-wide `contamination-scan.v3` audit run after confirmation ([scan-audit.json](scan-audit.json)) keeps only 19 of 40 confirmation and 10 of 24 development R2 documents eligible. Distinct acts of one publisher repeat its organization headings, so the document policy finds entity-bearing lines shared with the training and development AI releases of the same intake and with older Adilet releases; 6 confirmation documents share such context with `kk-legal-complete-ai-v3`, a training release of the V6f weights that both builds use. The intake's sample-level scan and group split did not catch this. Post hoc and not preregistered ([confirmation.json](confirmation.json) `post_hoc_eligibility`): on the 22 documents without document-level leakage residual 52 → 51, precision 87.8 → 87.9 %, identity 36.4 → 54.5 %; on the 34 documents without overlap with the model's lineage residual 67 → 66, precision 80.5 → 80.8 %, identity 30.8 → 46.2 %. Whole-cohort absolute figures are application-path diagnostics; the paired direction holds on both clean subsets.

## Regression checks

- `kaznerd-test` (E1, `reported_before`, scored once): see [test-candidate.json](test-candidate.json) and the summary in [quality README §49](../../README.md).
- English and Russian `doc_quality` cohorts (CUAD, Enron, CAP, Russian administrative and multidomain): identical on every metric ([doc-quality-1.30.0.json](../../doc-quality-1.30.0.json) against [doc-quality-1.29.0-baseline.json](doc-quality-1.29.0-baseline.json)). A first run changed CUAD and Russian results because the hygiene ran on all text; it is now limited to segments with Kazakh letters.
- `detection_snapshot.py --rules-only`: byte-identical to `047229a` (`65dbfc31…`).
- ONNX parity of the re-export: 99.15 % (35,955 / 36,264 development rows).

## Artifacts

`models/checkpoints/e5-small-kk-org-v6f-unglue-onnx-ce7555d1` (production); rejected `e5-small-kk-org-v7-onnx-474feee5`, `e5-small-kk-org-v7b-onnx-3540b08f`; rollback `e5-small-kk-org-v6f-onnx-3bddce83`. Private releases under `datasets/processed/kk-fresh-20261217/`.
