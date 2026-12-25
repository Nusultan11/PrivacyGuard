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

## Attribution on development data

The [factorial comparison](dev-ablation.json) uses eight configurations on the same
416 development units. Each run uses the V19 document pipeline, with the two original
encoder packages, two thresholds and the V19 filter switched on or off.
The Kazakh and non-Kazakh routing predicates did not change. The 100 KazNERD
validation rows all contain Kazakh letters. The remaining 316 units do not.

| Weights | Threshold | Filter | FactRuEval residual / 99 | MAPA residual / 29 | FactRuEval overlap precision | MAPA overlap precision |
|---|---|---|---|---|---|---|
| V18 | 0.80 | Off | 22 | 13 | 0.8889 | 0.6538 |
| V18 | 0.80 | On | 22 | 13 | 0.9091 | 0.6538 |
| V18 | 0.60 | Off | 18 | 10 | 0.7917 | 0.5556 |
| V18 | 0.60 | On | 18 | 10 | 0.8132 | 0.6061 |
| V19 | 0.80 | Off | 31 | 25 | 0.9254 | 0.5000 |
| V19 | 0.80 | On | 31 | 25 | 0.9254 | 0.5000 |
| V19 | 0.60 | Off | 22 | 14 | 0.8795 | 0.6667 |
| V19 | 0.60 | On | 22 | 14 | 0.9000 | 0.6667 |

With the threshold fixed at 0.80, changing weights increased residuals in both cohorts.
Lowering the threshold recovered much of this loss. The filter improved FactRuEval
precision in three comparisons without changing residual counts. UNER EN development
PERSON residuals increased from two to three with V19 weights at both thresholds.
These are small development comparisons. They cannot establish the cause of each
test-set regression or the safety of dropping an ambiguous organization name.

## Stabilization and Final Qualification (`1.38.1`, `detection.v39`)

- **Qualification decision (`QR-07`, `QR-14`)**: `e5-small-l12-org-v19-20261223` (`3bae2f93…`, threshold `0.60`) and `_non_identifying_org` are **rejected** under `QR-07` criterion 3 due to statistically significant E1 `uner-ru-pud-test` full-protection regression (`51.65% → 47.99%`, 95% CI `[-6.07, -1.61]` pp), E1 `wnut17-test` precision collapse (`0.7473 → 0.6066`, 95% CI `[-20.91, -7.88]` pp), E1 `uner-en-ewt-test` F1 regression (`0.7211 → 0.6993`), R2 full-coverage dips (`cuad`, `ru-v18`, `en-v19`), indirect `PERSON` regression (`uner-ru-pud-test` `39 → 42` resid), and overly broad lexical matching. Shipped **`1.38.1` (`detection.v39`, `690ac19`)** restores the qualified V18 encoder `e5-small-l12-org-v18-20261223` (`f5fada70…`, threshold `0.80`) without `_non_identifying_org`, preserving V19 checkpoints in persistent storage for reproducibility.
- **Reproducible clean-tree verification (`src_modified=false`, `deployable=true`, `v19s-scan-audit.json` across 91 datasets / 951,364 learning texts)**:
  - **E1 human-verified (`v19s-confirm-e1-1.38.1.json`)**: 0% regression vs V18 on `uner-ru-pud-test` (ORG F1 `0.5212`, full `51.65%`, `132` resid; PERSON full `90.56%`, `39` resid), `uner-en-ewt-test` (ORG F1 `0.7211`, full `62.62%`, `120` resid; PERSON full `88.80%`), and `wnut17-test` (ORG P `0.7473`, F1 `0.4237`, FP/1k `2.246`; PERSON full `48.25%`).
  - **Fresh E1-AI held-out (`v19s-confirm-e1ai-1.38.1.json`, `v19s-confirm-intake.json`; teacher correlation disclosed under `QR-15`, reported separately from human E1)**: `en-v19s-confirm-e1ai-20261224` (14/15 eligible Federal Reserve press releases, 81 ORG / 28 PER) ORG P `0.9863`, R `0.8889`, F1 `0.9351`, exF1 `0.8052`, full `80.25%`, FP/1k `0.444`, PERSON P `1.0000`, F1 `0.9434`, full `85.71%`; `kk-v19s-confirm-e1ai-20261224` (8/15 eligible KASE disclosures, 128 ORG) ORG P `0.9104`, R `0.7266`, F1 `0.8082`, full `63.28%`, FP/1k `5.888`.
  - **R2 parity (`v19s-confirm-r2-1.38.1.json`)**: exact V18 parity on `cuad-contracts`, `ru-v18/v19-biz-confirm`, and `en-v18/v19-biz-confirm` (0 full-coverage regression).
  - **QR-10 3× interleaved AppContainer load (`load-qr10-1.38.1.json`, V18 `e471677` vs `1.38.1`)**: `prose_200` `23.97 → 24.33 s` (`1.015×`), peak RSS `1,239 → 1,246 MiB`, model load `1.31 s`; `csv_5000_kazakh` `24.25 → 24.23 s` (`0.999×`), `981 → 978 MiB`; `csv_5000_non_kazakh` `19.03 → 19.04 s` (`1.001×`), `925 → 926 MiB`; packaged model size delta `0.000 MiB`; deterministic rules 100% byte-identical (`37,032` scans).
  - **Installed AppContainer E2E (`e2e-v19s-installed-1.38.1.json`)**: `30/30` fresh documents extracted, protected, SR-04 verified, and restored byte-exact in `55.37 s`. Full test suite: `1,246 passed`, 0 failed, 0 skipped (14 Docker tests `NOT_VERIFIED` locally). Independent human E1 confirmation remains `NOT_EVALUATED`.
