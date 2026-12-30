# V27 · Can explicit end labels recover whole organizations?

**Reject replacement. Keep V20 under human review.** More complete business training helped a small Kazakh sequence model. Joint learning lost much of that gain. Additional protection in exported files came with substantial overmasking. Independent quality **NOT_EVALUATED**. External dispatch **BLOCK**.

## Experiment

The local V20–V24 audit, [V25 sampler](../v25-20261229/recipe.json) and [V26 trace](../v26-20261229/README.md) motivate separating coverage, boundary encoding and cross-language effects. The shipped BIO decoder opens a new mention at B, breaks at O or a category switch, then expands words. A confident sequence can thus fragment a name. On the historical panel only three of 94 failures had an active covering output below threshold. There were 30 narrow decodes and 46 with no decoded overlap. Nine were residual-only. More permissive cutoffs alone have little observed headroom. This does not identify the cause of any particular logit.

The [training code](../../../../evaluation/v27.py) fits linear-chain CRFs from scratch on whole sequences, without model predictions, gold prompts, gazetteers, route restrictions or additional encoders. Features use ±2 token context, shape, hashed case-folded word and affixes. Hashing is not a privacy guarantee. Keep weights private. The default CRFsuite L-BFGS trainer uses 30 iterations maximum, L2 0.25, minimum feature frequency 2 and all possible transitions. BIOES explicitly represents a closing token and a singleton. Unconstrained Viterbi output uses the same deterministic span decoder across arms. This is a low-cost test of structured learning, not a controlled change to XLM-R.

The design draws on [chunk representation](https://aclanthology.org/W09-1119/), [latent missing tags](https://aclanthology.org/2021.tacl-1.78/) and [negative context in GNER](https://aclanthology.org/2024.findings-acl.206/). Their experiments do not establish a gain here. No generated examples, perturbed inputs, synthetic negatives or machine translations entered training or scoring.

## Actual inputs

[Training receipt](train.json) and [independent draw replay](audit.json) bind the V24 tar, prepared hashes, contamination-scan.v3, complete source releases, licenses, row order including labels and model SHA-256. The replay counts all exclusions. Trainer exclusion counters stop at the cap. Verify the pinned register, current protected fingerprint and corpus integrity before use. No split changes, partial data, CAP, uppercase copies or new evaluation exposure for training. Exclude every unknown region by dropping its line, require 1–128 tokens and representable ORG boundaries, take the first 7,000 eligible rows per source by text SHA-256, then merge in digest order. One draw per line. All 23,352 draws distinct. The new mixture is a derived view of registered data, with no new training release.

| Source | Evidence | Rows | ORG | ≥4 words | Form cue | ORG-negative with LOCATION |
|---|---|---:|---:|---:|---:|---:|
| KazNERD | E1 | 7,000 | 490 | 69 | 0 | 794 |
| KK V15 v2 | E1-AI | 1,060 | 403 | 98 | 23 | 150 |
| KK business v2 | E1-AI | 533 | 340 | 85 | 112 | 28 |
| RU complete v4 | E1-AI | 7,000 | 1,807 | 339 | 3 | 1,158 |
| TAB | E1 | 7,000 | 6,122 | 1,381 | 9 | 428 |
| MAPA | E1 | 759 | 52 | 3 | 0 | 49 |

All six sources contain LOCATION labels. PERSON and LOCATION supply non-ORG contrast, without separate prediction heads. Of 4,592 case-folded ORG surfaces, 47 also carried another type. Contextual homonyms and inconsistent annotation remain confounded. KK official and business releases share teacher families including KazNERD-derived and PrivacyGuard models. AI agreement is correlated. Unknown regions excluded 878 of 1,412 business lines. Audit those regions before requesting additional releases. The V25 form, institution, suffix, acronym and mixed-script cues are proxies. They cannot establish morphology or bilingual coverage.

## Development

[Counts and rates](dev.json) include all five eligible historical development sources on identical rows. The 3,321 isolated lines include the V26 prefixes, 1,522 extension lines and another 1,024 KazNERD lines. No independent document inference. Full here means continuous local union. LOCATION is outside the admitted scoring labels. E1-AI RU has only six organizations. Numbers below are exact matches, with standalone arms first.

| Source | Gold | News BIOES | KK BIO | KK BIOES | Joint BIOES | V20 | Bridge | Multi | V20 + Joint |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| KazNERD first | 61 | 26 | 29 | 24 | 17 | 54 | 53 | 54 | 52 |
| KazNERD next | 64 | 36 | 35 | 32 | 16 | 57 | 55 | 57 | 56 |
| KK business | 156 | 9 | 41 | 56 | 34 | 145 | 145 | 145 | 138 |
| TAB | 1,073 | 0 | 24 | 8 | 615 | 725 | 722 | 725 | 736 |
| MAPA | 27 | 0 | 3 | 6 | 0 | 7 | 7 | 7 | 6 |
| RU | 6 | 0 | 2 | 0 | 3 | 5 | 3 | 5 | 5 |

On KK business, adding official and business supervision to news raised standalone BIOES exact F1 from .0753 to .4516. With identical draws, BIO scored .3293. BIOES cut overlap boundary errors from 50 to 29 but increased outright misses from 65 to 71. Joint added RU and EN and fell to .3009. Language interference, relative domain frequency and training size cannot be separated by this comparison. TAB alone contributes 6,122 of 9,214 Joint ORGs. The news-only model retained more news exact hits than KK BIOES. No universal advantage from end tags.

All 1,387 development ORGs fit CRF token boundaries. Only 53/156 KK business surfaces occurred as ORG in Joint training. Across sources, 58/114 V20 boundary errors had four or more words versus 162/993 exact hits and 10/280 without typed overlap. Standalone multilingual tokenizer pieces per mention averaged 7.42, 4.27 and 2.62 respectively. These are isolated strings, not active-route offsets. Length and domain confound fragmentation. The diagnostic does not show subword causality. The new model cannot use distant document context. V26 already showed only nine failed occurrences had exact anchors elsewhere.

Joint independently matched 38 of the 114 boundary errors exactly. After additive union only 16 became exact. Another 25 exact gains came from missing typed detections, offset by 41 losses of previously exact spans. Thus 993 exact hits remained, while predictions grew from 1,209 to 1,330, unmatched predictions from 95 to 191 and negative-line false positives from 48 to 92. Complete misses fell from 279 to 235. PERSON exact hits fell from 568 to 554. Sixteen lines changed non-ORG findings. Mixed-script lines contain 156 gold ORGs, without an independently verified bilingual subset. These pooled diagnostics mix evidence classes and are dominated by TAB.

## Installed exports

[Paired results](results.json) use the [file evaluation](../file-privacy-20261229/README.md) on fresh 1.40.0. Compare identical automatic Workspace TXT exports with AppContainer, re-extraction, literal checks and same-account restoration. The private V26 report replay matched published results. Fresh V20, Bridge and Multi counts and restoration matched all 144 historical records. The report checks both Bridge and Multi pooled comparisons. Keep these 48 previously examined R2 projections separate from original-file verification. Exact literal matching can flag unrelated substrings. No claim about tables, hidden text or other formats.

The [research hook](../../../../evaluation/v27_eval.py) evaluates every joinable line up to 512 CRF tokens independently after normal propagation. It adds all direct CRF spans via the existing resolver, even without a V20 anchor. No inference threshold, fragment test, alias expansion or alternate neural call was added. The hook reuses the V26 research evidence identifier. Only the measurement host loads CRFsuite. The default product remains unchanged.

| Arm | ORG full / 571 | All full / 859 | Flagged positives / 47 | Unmatched PERSON + ORG |
|---|---:|---:|---:|---:|
| V20 | 477 | 751 | 30 | 110 |
| Bridge | 486 | 760 | 25 | 110 |
| Multi | 483 | 757 | 28 | 110 |
| Joint added | 490 | 765 | 27 | 187 |

Against V20, Joint increased ORG full coverage by 2.28 percentage points (paired 95% interval +0.68 to +4.51). The change in clean-document rate across both types includes zero (0 to +14.58 points). ORG outright misses fell 52 → 49 and residual literals 63 → 61, but boundary errors rose 52 → 105 and unmatched ORG predictions 95 → 174. ORG exact F1 fell .7750 → .6629 (difference −15.98 to −6.72 points). PERSON exact hits fell 263 → 247. The additional masking triggered restoration even on the negative file. All 48 restored. The controls restored 47 applicable files each.

Excluding the three files where Multi improved coverage leaves 45 files. Joint covered 473/551 versus 464/551 ORGs (+0.45 to +3.13 points). EN contributed three extra covered mentions, RU six, KK zero. Unmatched ORGs rose 94 → 170. Only two more positive files became clean across both categories. Intervals use 2,000 paired source-group resamples with seed 0, 38 groups overall. This selected exclusion is descriptive. Source dependence, multiple comparisons and historical exposure preclude independent inference.

[KK BIOES](../../../../evaluation/v27_kk.py) was additionally screened after development. Across 16 KK files it matched Joint at 105/124 full versus V20 at 101/124 but lost 13 exact hits versus V20. Outside the three files all three covered 88/104, with 16 misses each. KK BIOES doubled unmatched predictions from 13 to 27 there. All 16 restored. Neither learned candidate establishes better KK protection outside the known cases.

## Independent intake

[Private intake record](intake.json) adds an English finance source from the [Department for Business and Trade](https://www.gov.uk/government/publications/dbt-spending-over-25000-april-2025). AppContainer extracted 4,537 elements. Both blank PERSON and ORGANIZATION packets have identical inventory digests. The [HMRC original](https://www.gov.uk/government/publications/hmrc-spending-over-25000-april-2025) failed ingestion and stays excluded. Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). Keep personal and third-party content private.

No reviewer identities, custody, independent visual checks, adjudication, release or new scan. Neither file was scored or admitted. Follow the [one-use protocol](../file-privacy-20261229/README.md#blind-original-file-intake) before any confirmation. No protected reserve was opened. The [dataset register](../../../../evaluation/datasets.json) remains unchanged.

## Reproduction

Start at 39d240d with the V27 scripts, original model register and same registered private storage. P is a new private local folder outside Git. Install python-crfsuite==0.9.12 into a private research-only directory on PYTHONPATH with src and evaluation. Windows CPython 3.12 extension SHA-256 8354f0d8b434e3b78e1bdf1beb08027fe8c6bf96fdd5c9c30676eeb5cc98800c. Use the project venv. R is the runtime of an isolated installer/install.ps1 installation with -NoLaunch -NoShortcuts. O is a new aggregate directory. Run E4 serially on an idle host. The six original script digests include a final CRLF after an otherwise LF body. For byte-exact replay of the archived private shards, replace only the last LF with CRLF on each V27 script in a scratch checkout. Fresh LF runs use their own consistent hashes. Digests of fresh installations, working trees and timings can differ.

~~~text
python evaluation/v27.py P
python evaluation/v27_audit.py P
python evaluation/v26_files.py R P base bridge
python evaluation/v26_multi.py R P files
python evaluation/v27_eval.py R P dev
python evaluation/v27_eval.py R P files
python evaluation/v27_kk.py R P
python evaluation/v27_load.py R P
python evaluation/v27_report.py P O
~~~

## Qualification

[Installed E4](load.json) alternated three fresh hosts per arm on the same 26,871-character prose fixture. V20 and V20 + Joint median analysis took 9.193 and 9.192 s (2,923 characters/s each), model load 2.420 and 2.421 s, peak host working set 1,323 and 1,342 MB. Joint weights add 15,802,416 bytes before packaging. The native extension was installed separately for research. No speedup claim. Timing, load and memory met the measured limits on this fixture. Total distribution size, other fixtures, a locked runtime with CRFsuite, packaged parity, mixed-language accuracy and independent confirmation remain unverified.

[QR-07](../../../QUALITY.md#qr-07-local-product-statistical-model-qualification) fails on precision and regression. No change to product detection, policy, runtime or deployment. Four private [registered models](../../../../evaluation/models.json) remain rejected. The register recomputes unverifiable_ancestry for each standalone CRF because the private files lack embedded deployment provenance. The ordered draw receipt and file digests support research replay only. The python-crfsuite distribution includes its MIT license. The source licenses recorded in train.json include attribution and share-alike terms. No permission to redistribute weights is inferred from local eligibility.

The next experiment should distinguish learning a span from accepting it. Use a single contextual encoder with competing complete spans and multi-type supervision on the same balanced draws as a BIO control. Count loss of correct PERSON and ORG decisions and complete misses separately. Keep unseen source groups and genuine neighboring entities in the design. The observed trade-off makes further additive union a poor replacement strategy.

## Verification

Production provenance passed. All 720 distinct targeted tests passed. The initial integration run passed 465 and skipped seven Docker cases without a configured image. Those seven passed separately with the local image. The ML run first caught missing ancestry fields. After recording the recomputed status all 248 ML, annotation, provenance and V27 tests passed. No full release suite. The aggregate report reproduced from private shards after registration. All six V27 script digests matched.
