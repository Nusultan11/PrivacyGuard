# US court records and detection.v21, 14 December 2026

## Why this source

The previous cycle closed EUR-Lex as an English legal source: it shares its origin with
MAPA, and the GPU annotation workflow could not finish 60 openings in 19.6 hours
([recovery](../supervision-20261213/#recovered-extractor-votes-14-december-2026)). Every
other English legal part in the register is ECHR (TAB) or EU (MAPA) text, so no measurement
covered US filings, bankruptcy, tax or government contract litigation.

The Caselaw Access Project publishes the official US reporters as static volume archives.
Published opinions are public domain, the project redacted publisher headnotes in volumes
still under copyright, and its Hugging Face release is marked CC0 1.0. The text is raw OCR
without human review, so hyphenated line breaks and replacement characters remain.

## Selection

[`evaluation/cap_cohort.py`](../../../../evaluation/cap_cohort.py) pins twelve volume archives
by SHA-256 ([selection](selection.json)). Each of six reporters (B.R., F. Supp. 2d, F.3d,
Cal. App. 4th, T.C., Fed. Cl.) contributes one volume to development and a later volume to
confirmation, so the parts share no case. Three cases per volume are ranked by a seeded hash
of the case identifier. A document is the caption (parties, attorneys, judges) and whole
opening paragraphs, at most 2,400 characters. Family, juvenile, vaccine and pseudonymous
cases, and openings about minors or sexual offences, were excluded before reading.

| Part | Documents | Characters | PERSON | ORGANIZATION |
| --- | ---: | ---: | ---: | ---: |
| Development (`cap-us-court-r2-dev-20261214`) | 18 | 36,069 | 205 | 152 |
| Confirmation (`cap-us-court-r2-confirm-20261214`) | 18 | 37,288 | 283 | 184 |

## Annotation and its limits

One agent annotated both parts in two passes. The first pass lists every entity with its
exact surface and occurrence; the converter refuses a missing surface or an overlap. The
second pass audits unmarked repeats and capitalised words and re-reads each document.
`annotation.py assemble-agent --raw` verified every source hash. The confirmation part was
annotated before any detector ran on it. Both are R2 references in private storage.

The guide is the project's annotation guide applied to English: courts, agencies, offices,
divisions and firms are organizations; party surnames in case citations are names; titles,
positions and generic replacements ("the Court", "the County") are not marked.

Blind calibration on human labels ([UNER EWT](agent-validation-uner-en-ewt.json),
[MAPA](agent-validation-mapa-en.json)) found PERSON 26/26 and 4/4 exact. ORGANIZATION was
81.82% precise and 94.74% complete on UNER EWT. On MAPA, precision was 23.68% because all
28 unmatched marks name EU institutions or courts, which MAPA leaves unlabelled. The same
definitional difference applies to TAB below. These are single-agent labels, never E1.

## Development errors

On the development reference, the 1.18.0 application covered 182 of 205 names and 72 of
152 organizations (47.4%). Encoders split firm names into surnames, missed government
bodies in capitals and their units, and left defined short forms such as an acronym in
parentheses unprotected. Judges listed after "Before" were missed one by one.

## Change

`detection.v21` (D-46) keeps the four encoders and adds English prose rules for partner
firms of three or more names, firms with "& Associates" and US professional forms, government
bodies and units (corporate organs, functional departments, ordinals, statutes and
one-word services excluded), judge panels and opinion headings, and the first party of a
case citation. A short form defined in parentheses after a found name is propagated when it
repeats the name's words or the initials of its capitalised words; role nouns are refused.
Registry case numbers in parentheses and joined ranges extend D-45.

| Development part | Category | 1.18.0 | detection.v21 |
| --- | --- | --- | --- |
| CAP R2 (agent script, 18 documents) | ORGANIZATION covered | 72/152 | 122/152 |
| CAP R2 | ORGANIZATION exact | 65/152 | 115/152 |
| CAP R2 | PERSON covered | 182/205 | 194/205 |
| CAP R2 | false positives, ORG / PERSON | 6 / 5 | 7 / 5 |
| TAB CODE, rules only | fully protected / documents leaking | 93.25% / 7.87% | 94.55% / 5.51% |

On the same development samples ([1.18.0](development-1.18.0.json), [v21](development-v21.json),
[paired bootstrap, 2,000 resamples](development-paired.json)), overlap results changed as follows.
Kazakh and Russian development parts were identical in a full run.

| E1 development part | Category | Precision | Recall | Fully protected | Documents leaking |
| --- | --- | --- | --- | --- | --- |
| TAB-ECHR | ORGANIZATION | 95.64 → 92.92% | 65.47 → 69.96% | 62.21 → 66.27% | 90.60 → 89.74% |
| TAB-ECHR | PERSON | 93.58 → 92.84% | 96.83 → 97.00% | 93.58 → 93.66% | 25.64 → 24.79% |
| Few-NERD | ORGANIZATION | 87.66 → 86.59% | 46.84 → 48.73% | 46.05 → 47.74% | 63.00 → 61.41% |
| UNER EWT | ORGANIZATION | 84.62 → 84.11% | 39.29 → 40.18% | 38.39 → 38.39% | unchanged |
| MAPA | ORGANIZATION | 50.00 → 40.00% | 20.69% | 20.69% | unchanged |

The TAB organization precision difference interval is −3.81 to −1.82 points and the recall
interval lies above zero. Most added TAB and MAPA predictions name public institutions,
ministries and courts that these publishers leave unlabelled, while the project guide and
the Kazakh state-body rules (D-32) protect them. The remaining TAB names are parties of cited
precedents. Development rejected one-word services, ordinal court sections, statutes and
lower-case company nouns before the final run. These choices were fixed before confirmation.
