# Labelled case numbers, detection.v20

[The baseline](baseline-v19.json) missed all 336 TAB-ECHR codes.
The rule uses a multilingual case, application or complaint label and a numbered
shape. A bare registry citation after "no." or "nos." requires 3–6 digits, a
slash and a two-digit year. A list can share a label. All-zero placeholders are
rejected. Shape does not establish the issuing authority or the sensitivity of
the number. The legal profile requires masking.

[Development](development.json) was used to design these rules. TAB codes include
legal references beyond application numbers. The [reported test](test.json) is
an E1 diagnostic on previously measured human annotations, with each text passed
through the document policy in mixed mode, without statistical recognition.

| Measure | v19 | v20 |
| --- | ---: | ---: |
| Exact matches / predictions | 0/0 | 274/276 |
| Exact P/R/F1 | undefined / 0 / undefined | 99.28 / 81.55 / 89.54% |
| Overlap P/R/F1 | undefined / 0 / undefined | 100 / 82.14 / 90.20% |
| Fully protected codes | 0/336 | 274/336 |
| Documents with a residual code | 127/127 | 9/127 |
| Repeated surfaces fully protected | 0/6 | 3/6 |

The 95% Wilson intervals are 97.4–99.8% for exact precision, 77.05–85.33%
for full protection and 3.77–12.92% for document leakage. Sixty codes were
missed completely and two only partly covered. No repeated group mixed covered
and uncovered occurrences. The two non-exact matches had overlap with a code.
No inference about all formal identifiers, national registries or QR-06 follows.

KazNERD CONTACT and MONEY are deliberately broad proxies. The rules fully covered
0/20 contacts and 0/441 amounts. None of those contact labels contained an at
sign or a scheme URL, and the seven numeric labels had at most four digits.
A public amount need not be contractual. Treating arbitrary short quantities
as phone numbers or every reported amount as confidential would change policy.
KZ/RU business-document coverage still lacks a matching independent benchmark.

The [E2 comparison](final-snapshot.json), [repeated after the annotation tests](post-annotation-snapshot.json), checks all four language modes
after the all-zero rejection fix. It reproduced all reported diagnostic counts.
Only the nine positive case-number examples acquired findings, in each of four
language modes. No example contributes to recognition evidence.

The [rejected three-encoder pipeline](rejected-three-encoder.json) found the same 274 exact and
276 overlapping TAB codes. Coverage by *any* category rose to 275/336, leaving
61 residual codes in the same nine documents. One of six repeated groups was
inconsistent with the models enabled. The repeat rule applies to names and
organizations, and a matching number elsewhere may have a different meaning. Similarly, 3/20 KazNERD contacts
were fully hidden by other categories, while the named contact detectors had
zero overlap. MONEY coverage remained 0/441. These are sensitivity checks on all
publisher samples, without model-lineage exclusions. They cannot qualify a model.

The [final four-encoder pipeline](packaged.json) kept the 274 exact and 276
overlap matches, with 275/336 codes hidden by any category. Of six repeated
groups, three were fully protected and one inconsistent. The 61 residual codes
occur in nine documents. One of 20 CONTACT and zero of 441 MONEY mentions were
fully hidden. This is the packaged diagnostic for 1.18.0.
