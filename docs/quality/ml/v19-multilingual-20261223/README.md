# V19 historical evaluation and correction

The 1.38.0 configuration in `b6133d5` fails QR-07. Its non-Kazakh ORGANIZATION encoder
(`3bae2f93a7e592f575bb128514d9991cc728f1edad913bce1cd82ecc9d8c1202`, threshold 0.60)
changed together with the generic-name filter. The V18 comparator in `e471677` used
`f5fada70adef087023877531ce10428575c25acda93608b9531727df47167b9c` at 0.80.
The historical pairs cannot isolate their individual effects.

## Evidence limits

The [reconciled results](historical-pairs.md) supersede the original summary. Run
`python evaluation/v19_reconcile.py` to check the table against the [baseline references](confirm-v18-ref.json),
[candidate references](confirm-v19-ref.json), [baseline tests](confirm-v18-test.json),
[candidate tests](confirm-v19-test.json) and paired intervals for [references](bootstrap-ref.json)
and [tests](bootstrap-test.json). Published JSON is unchanged.

- [Intake](confirm-intake.json) collected 226 segments in 30 documents. After exclusions, KK contributed
  7 documents and 53 ORGANIZATION mentions, RU 10 and 91, EN 4 and 41. All are consumed R2.
  The [register scan](scan-audit.json) describes the original 89 entries only.
- Business precision improved in KK and RU. ORGANIZATION residuals increased on EN V19,
  RU V18, CUAD and both UNER tests. WNUT17 gained coverage but lost precision.
  CUAD documents fully protected across categories fell from 8/17 to 7/17.
  PERSON weights stayed fixed, but overlapping findings changed the final outcomes.
- All 18 CAP documents failed leakage screening. FactRuEval has no paired row.
  The [installed test](e2e-v19-installed-1.38.0.json) restored 30/30 files byte for byte.
  This does not establish semantic coverage. The [load sample](load-1.38.0.json) is a single run,
  insufficient for QR-10. Independent recognition remains `NOT_EVALUATED`.

## Training

[Selection replay](training-selection.json) checks the archived training file, dataset counts,
positive counts and ordered text hashes for both arms. Run
`python evaluation/v19_training_audit.py <private-study-root> --output <scratch.json>`.
The [recipe](../../../../evaluation/v19_train.py) repeats selected complete rows and adds
case views. The continuation has 150,912 rows from 118,591 distinct source texts.
The fresh arm has 152,470 rows. Neither count measures independent examples.
