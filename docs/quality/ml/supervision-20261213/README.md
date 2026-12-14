# Masked multilingual supervision, 13 December 2026

## Development diagnosis

[Private Kaggle v1](ner-shape-audit/kaggle-receipt.json) ran the packaged v19 detector on
development lines from kkp6-prep3. [Counts by source, language and shape](ner-shape-audit/errors.json)
use that corpus for seen/unseen surface forms. Groups overlap. They are selection diagnostics.

* KazNERD names had 20 misses among 567 unseen surfaces and 3 among 624 seen ones.
  The detector extended 30 predictions past the annotated span and shortened two.
  Organizations had 80 misses among 307 unseen occurrences and 23 among 430 seen ones.
  In the mixed-script subset it missed 11 of 58 organizations.
* In Russian FactRuEval development text, 36 of 59 unseen and 8 of 29 seen organization
  mentions were missed. Only 98 names support the Russian precision comparison.
* English lines triggering the spacing transform account for 547 missed names out of
  742 mentions in that slice. The trigger also occurs in noisy handles. This association
  cannot establish that inserting a space caused a miss. MAPA dev supplies just 16 names.

## Corpus and experiment

[Preparation](guarded-ner-prep/prepare-receipt.json) used private Kaggle v1 with
the [recorded invocation](guarded-ner-prep/environment.json). The scan excluded 310
documents for leakage. Training includes 56,000 complete rows (16,000 kk, 14,000 ru,
26,000 en), including 1,904 complete Kazakh legal rows and 13,519 Russian v3 rows.
The 4,316 partial Kazakh legal rows contribute known labels only at weight 0.35.
The reader counted 432 cross-line mentions in MASC and 161 nested mentions in
FactRuEval. Unknown regions outside the retained annotation never supply negative labels.
The learning data and development coverage changed from v6. Historical objectives alone
do not isolate the effect of preprocessing.

The [screen](plan.json) compares two single-seed continuations on hosted Colab T4.
Both Kaggle receipts bind the source archive to environment.json and exit code zero.
The training run used the clean 6fd7118 data-only bundle and the verified v5c
checkpoint. We verified the corpus provenance, all three JSONL hashes and the
protected partition fingerprint on both hosts. Commands, parameters, elapsed time,
device, source and model lineage are in the adjacent JSON files.

| PERSON development metric | [v5c](parent-score.json) | [Control](control/train.json) | [Double weight](hard/train.json) |
| --- | ---: | ---: | ---: |
| Equal-language objective | 0.8588 | 0.8592 | 0.8476 |
| FactRuEval precision | 91.92% | 90.20% | 90.20% |
| FactRuEval fully covered | 93.88% | 95.92% | 95.92% |
| KazNERD fully covered | 97.57% | 97.65% | 97.48% |
| MAPA precision | 68.42% | 68.42% | 63.16% |
| MAPA fully covered | 81.25% | 81.25% | 75.00% |
| TAB precision | 87.84% | 87.99% | 88.50% |
| TAB fully covered | 87.80% | 87.80% | 86.84% |

The extra penalty applied to 4,171 false entity tokens in complete human-annotated
training rows. It failed the objective, Kazakh coverage and MAPA precision conditions.
The control traded away Russian precision with no MAPA coverage gain. Its organization
head lowered covered mentions on all eight development parts compared with v5c.
Keep both checkpoints for research only. Neither was exported or scored on test or
reference data. Training metrics refer to the model in isolation. Neither the narrow
Russian sample nor the single MAPA development judgment establishes cross-domain quality.

## Evidence limits

A previously scored held-out part remains exposed even when a new category is requested.
Shared origins and shared annotation teachers prevent independent qualification. Additional
EUR-Lex documents share the MAPA source family. Contracts, private correspondence and
mixed administrative workflows lack a new source-independent complete cohort. Public
text without aligned human or calibrated labels cannot supply a negative benchmark.

## English court annotation recovery

[Private Kaggle en-legal v1](en-legal/kaggle-receipt.json) exceeded the maximum
runtime. Its [environment](en-legal/environment.json) matches the submitted
source SHA-256 but lacks a final exit code. [Calibration](en-legal/report.json)
covered 25 development documents (one incomplete). PERSON exact P/R was
92.18/91.06% with 246 gold names. English ORGANIZATION is outside that gate.
The run stopped during the subsequent 60-act job. The last reported first-pass
adjudication batch reached 6,016 of 6,596 requests. No document was admitted
from this incomplete run.

[Input audit](en-legal/inventory.json) on the pinned EUR-Lex source found a
19,940-character maximum against a 71-character median. A whole line can be
repeated in every disputed mention prompt. The previous generator silently
truncated long inputs at 3,072 tokens. The revised path skips oversized prompts
and marks their documents incomplete. It changes the cache key and binds the
prompt budget to calibration. The initial run retained all 60 inventory rows in
the denominator and excludes 11 openings with a segment beyond the offline
1,600-character chunk budget. This leaves 49 candidate openings and 201 chunks.
The resulting sample is length-selected. All outputs remain private annotation
research, with no training or scoring permission for this source.

## English source identity and contamination, 14 December 2026

[Bounded calibration](bounded-calibrate/report.json) on [Colab T4](bounded-calibrate/environment.json)
reproduced the PERSON gate on TAB-ECHR development text. Exact precision and
recall were 92.18% and 91.06%, overlap precision and recall were 99.18% and
97.56%. One of 25 documents was incomplete. These metrics evaluate annotation
against 246 human-labelled names, with honorifics removed from the gold boundary.
They do not measure PrivacyGuard or establish complete EUR-Lex labels.

The [original inventory](en-legal/source-overlap.json) had 60 distinct text
hashes but only 59 CELEX identifiers. Of 79 matching source rows, 20 identifiers
had multiple openings. The line-sharing filter alone accepted two different
openings of one case. Both passed the length screen. The session ended before
the annotation output could be recovered. No release was accepted from it.

Starting at c46b1c7, the reader requires English metadata and keeps at most one
opening per CELEX in deterministic order. We kept the original 59 distinct
cases without backfilling a new case. The verified inventory is in private
storage at `datasets/processed/research/eurlex-en-bounded-20261214/inventory.jsonl`.
The [overlap audit](unique-en-legal/source-overlap.json) uses the pinned
EurlexResources English case law and MAPA English splits, attributed in
`evaluation/datasets.json`. Of 59 openings, 11 exceeded the segment limit.
Of the remaining 48, 33 shared substantive eight-word sequences with training,
14 with development and 14 with test, with 36 matching at least one part.
Shared phrases can include court formulas. They cannot establish identical
judgments. Even the 12 without a detected match share the source family.
English publication metadata does not establish the language of proceedings.
No original-language or independent confirmation claim follows.

## Recovered extractor votes, 14 December 2026

The stopped en-law-gate job left its private response cache on Kaggle. All 368
responses of each of the three pinned extractors were downloaded and replayed
with `evaluation/court_recovery.py` against the archived source (9366c194…).
Each extractor reproduced its calibrated TAB-ECHR development counts exactly.
The [report](court-recovery/report.json) scores an exact two-of-three rule in
which any competing boundary or type vetoes the mention.

| Majority rule on TAB development | Gold | Exact P/R (%) | Overlap P/R (%) |
| --- | ---: | --- | --- |
| PERSON | 246 | 96.67 / 70.73 | 98.89 / 72.36 |
| ORGANIZATION | 416 | 47.82 / 55.29 | 56.96 / 65.14 |

Only categories with at least 90% exact precision are proposed, so the 48
length-eligible openings carry 360 PERSON proposals and no organization.
They are positive-only partial labels (`coverage: partial`) and were not
admitted. The LLM adjudication and verification stages never finished, so no
complete label or negative supervision exists for these openings.

Decision: close the EUR-Lex direction. Of 48 openings, 36 matched MAPA text and
all share its source family, so training would remove them under the leakage
scan or expose MAPA development and test parts. A complete re-run of the GPU
workflow cost more than 19.6 hours without finishing 60 openings. Proposals and
report are kept in private storage at
`datasets/processed/research/eurlex-en-court-recovery-20261214/` (SHA-256
`d433b240…`). Source-independent English legal text is taken up in the next cycle.
