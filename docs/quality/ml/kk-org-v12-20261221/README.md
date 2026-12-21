# Kazakh ORGANIZATION domain supervision audit

**Decision. Keep V6f, detection.v34 and 1.31.1.** No new model was fitted. The available intake and labels do not support the domain expansion required for a replacement. Independent qualification remains `NOT_EVALUATED`.

## Development errors

The [diagnostic](../../../../evaluation/kk_org_v11_diagnostic.py) reproduced the published [V11](../kk-org-v11-20261221/development.json) Linear guarded results and [V10](../kk-org-v10-20261219/development.json) V6f baseline. It rejoined the original AI development release to exclude uncertainty and ambiguous domains, then replayed 24 changed lines through the mixed application path. Evidence is human E1 for KazNERD validation and teacher-correlated E1-AI for the other rows. Business-subject acts are a proxy for business-domain documents.

| Cohort | Gold | Complete miss | Partial coverage | Wider than gold | Exact | Unmatched predictions |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| KazNERD E1 | 737 | 91 → 86 | 13 → 14 | 70 → 70 | 563 → 567 | 121 → 125 |
| All E1-AI | 328 | 94 → 90 | 30 → 30 | 90 → 92 | 114 → 116 | 90 → 94 |
| Official news E1-AI | 150 | 29 → 26 | 15 → 15 | 42 → 43 | 64 → 66 | 16 → 16 |
| Business-subject acts E1-AI | 73 | 34 → 33 | 5 → 5 | 19 → 20 | 15 → 15 | 27 → 29 |

Counts are V6f → Linear guarded. An unmatched prediction has no same-category overlap. The published precision uses one-to-one matching. Official news residuals fell from 44 to 41 and overlap precision rose from .8760 to .8788. KazNERD residuals fell from 104 to 100 and precision fell from .8416 to .8383. Business-subject precision fell from .5909 to .5797. Maslikhat lines had 19 → 20 unmatched predictions for eight gold mentions, including eight one-word false alarms in both runs. [Per-domain taxonomy](development-taxonomy.json).

Missing proposals dominate. V6f had 84 KazNERD and 80 E1-AI complete misses inside the Kazakh scope with no overlapping raw V6f proposal. Outside-scope lines account for seven and twelve complete misses respectively in both runs, including seven of the business-subject misses. Scope is an association. These results do not isolate causation or establish a safe routing change. In official news, one added V11 raw proposal fully covered a gold mention that was still absent from final organization findings. The replay does not trace the stage responsible. PERSON metrics reproduce the prior results. Single-line replay provides no evidence on cross-line identity linking. [Taxonomy](development-taxonomy.json).

The [V10 taxonomy](../kk-org-v10-20261219/errors.json) shows 27 E1-AI misses beginning with an abbreviation and 22 of the 30 partial spans containing four or more words. Gold case morphology was not labelled. A next training comparison should use exact-boundary positives and verified contextual negatives for generic heads, places and short forms. Expanded supervision should cover in-scope misses and ambiguous mentions in text from different learning publishers before a routing or boundary-policy change is evaluated.

On the earlier full-document fresh-development R2 cohort, v34 assigned consistent identities to 21 of 35 evaluated organization groups. The report attributed nine splits to linking and five to boundaries. Of eight distinct entities involved in merges, three were attributed to linking, three to boundaries and two to identical values. The Adilet comparison used repeated-surface clusters and had three boundary splits among 23 clusters. This evidence describes the shipped baseline and cannot measure V11 identity changes. [V8 document development](../kk-org-v8-20261218/document-development.json).

## Intake and corpus integrity

- Adilet collection with `--pages 6 --after 2026-12-18` found 200 listing entries and collected zero documents. The broader collection with `--pages 5 --after 2026-11-01` retrieved 381 unique acts from 880 listing entries. The leakage and publisher checks kept two akimat and two maslikhat acts in a provisional training pool. All four act identifiers occurred in the V8 raw archive. None of the 38 new act identifiers survived. Article 8 covers eligible official acts and factual news reports. Original authorship and document scope are separate admission checks. [Intake](adilet-intake.json), [gov.kz copyright summary](https://www.gov.kz/org/abay-boroduliha/documents/details/301416?lang=en).
- The gov.kz collection fetched 1,550 entries. The Kazakh authoring-tag gate excluded 1,309. The checksum, language, leakage and publisher checks left 51 provisional documents in seven groups, split into 41 development and 10 confirmation. This pool has zero training documents and no new annotation. [Intake](govkz-intake.json).
- [KazakhLawCorpus-clean](https://huggingface.co/datasets/Arailym-tleubayeva/KazakhLawCorpus-clean) is a CC BY 4.0 metadata inventory of legal acts and a source discovery aid. It supplies no validated NER labels. [ISSAI KSC2](https://issai.nu.edu.kz/kz-speech-corpus/?version=1.1) supplies transcripts with broadcast and parliamentary material. The reviewed release supplies no entity spans or original publisher-separated document roles suitable for this run. [KazNERD](https://issai.nu.edu.kz/kaznerd-eng/) is already registered and is television news. This search found no admissible Kazakh correspondence or signed-contract release with complete organization labels.
- The previous corpus D correctly failed the freshness check after reserve admission. The local refresh used the original training source list, current protected fingerprint and `--jsonl-only --positive-auxiliary-only`. The standard integrity gate passed for training, development and auxiliary files. KazNERD retained 72,070 training rows and 4,709 organization mentions. The consensus-v2 source retained 68,977 rows and 18,715 organization mentions. The fresh AI development source decreased from 3,773 to 2,856 prepared lines under current filtering. This refresh adds no training supervision. [Corpus receipt](corpus-refresh.json).

The [register-wide V11 audit](../kk-org-v11-20261221/scan-audit.json) binds the current protected fingerprint. Both intakes scanned against registered Kazakh and withdrawn sources. No new dataset was admitted, and no revised registry-wide audit was needed. The V11 reserve (17 documents, 47 organization mentions) participated only in leakage and corpus integrity checks. It was neither scored nor used in calibration, fitting or selection. Hard-negative supervision for administrative, legal and business text remains open. The previous [consensus calibration](../kk-org-v8-20261218/teacher-calibration-v2.json) measured sensitivity to negative supervision against R2 and does not verify negatives on new publishers. Complete human-labelled training lines remain the source for weighted hard negatives.

## Additional human-verified negatives

The [inventory](kaznerd-negative-inventory.json) checks the fresh corpus and mines at the shipped .70 threshold. The first 16,000 eligible KazNERD training lines match the V11 mining input text and spans. V6f produced 3,473 proposals on the remaining 54,872 completely labelled lines, including 67 disjoint from every gold organization across 66 lines. Of these, 46 are single-word spans, 13 overlap a gold location and one overlaps a gold person. The 112 boundary proposals were excluded from the negative index. The scanned subset includes 3,568 gold organizations, 512 of four words or more. V6f previously trained on KazNERD, so these negatives are in-sample evidence. Their labels come from the publisher's human annotation. They expand the news-domain negatives available for training, with no evidence of coverage across unseen administrative, legal or business publishers.

## Reproduction and verification

Run with the immutable historical corpus and original pinned AI development release, V10 repair proposals, the versioned Colab CPU verifier receipt and V10 cached baseline outputs. Run the refresh separately with the recorded source list (`--training-dataset` once per ID), current register, dataset cache and a new private work directory.

~~~powershell
$env:PYTHONPATH = 'src;evaluation'
.venv\Scripts\python.exe evaluation/kk_org_v11_diagnostic.py $v8 $aiRelease $repairProposals $cpuReceipt $cache $output
.venv\Scripts\python.exe evaluation/kk_org_negative_inventory.py $refreshedCorpus $privateIndex
~~~

Production V6f provenance passed. The full unchanged-product suite passed 1,152 tests with `--require-no-skips`, the 1.31.1 scratch AppContainer runtime and Docker parser image `sha256:d3ad6ed539d17dcb014c0077c2aceff4ababb1285ce6a745f205fd05da98db0e`. No new candidate file, multilingual quality, identity-linking, runtime parity, resource or installed comparison was performed.
