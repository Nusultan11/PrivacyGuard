# Kazakh ORGANIZATION cross-fit verification, 2026-12-21

**Keep 1.31.1, V6f and detection.v34.** None of the twelve policies reproduced C4's news gain with reliable precision across domains. The [model register](../../../../evaluation/models.json) records four rejected verifiers. No independent model score, runtime qualification or deployment. The consumed V8 news cohort and protected tests were excluded from every fit and replay.

## What changed

The [driver](../../../../evaluation/kk_org_gate.py) checks the [V10](../kk-org-v10-20261219/) corpus, folds, weights, held indices and predictions. Of 1,196 out-of-fold proposals on 16,000 complete KazNERD training lines, 935 overlap an organization and 261 are hard negatives. Boundary errors are positive for overlap. This objective cannot certify exact boundaries. The existing V10 encoders stay frozen.

The cloud input is a 1,196 × 22 float32 array containing 21 shape, context and confidence features plus one label from public training data. No strings from samples, document identifiers, private releases or development data enter a worker. The [cloud receipt](development.json) records the matrix digest, worker, JAX versions, devices, output files and parameter digests. Private offline Kaggle CPU and T4 scripts at version 1 matched the pulled source and returned bit-identical weights to Colab CPU and T4 respectively. Colab also trained on TPU v5 lite. The CPU model is linear, the GPU model adds pairwise interactions and the TPU model adds 128 fixed cosine features. Each uses 2,000 updates. These are different models, so scores cannot rank hardware. A fourth [local model](context.json) adds sparse prefix and suffix features for the first and last words and their neighbours. It uses 800 updates and keeps its feature indices and weights local.

All routes preserve V6f proposals and avoid every existing application finding. Standalone requires verifier probability ≥ .90. Guarded requires a multiword repair proposal at ≥ .90 and verifier probability ≥ .70. Consensus additionally requires identical offsets from V10 focus. These are exploratory development decisions. Scores are uncalibrated on disagreements with V6f. Most training positives come from ordinary predictions, while the additional application proposals are precisely those V6f missed.

## Application replay

Each cell gives residual mentions and overlap precision. [V10 baseline](../kk-org-v10-20261219/development.json) and [V9 protocol](../kk-org-v9-20261219/). The two rightmost domains are subsets of E1-AI. Its teachers overlap the consensus training workflow. Reported document metrics refer to single-line inputs, excluding uncertain or unattributed rows. No file or restoration claims.

| Route | E1 KazNERD /737 | E1-AI all /328 | Official news /150 | Business acts /73 |
| --- | --- | --- | --- | --- |
| V6f | 104 / .8416 | 124 / .7097 | 44 / .8760 | 39 / .5909 |
| Linear standalone | 104 / .8416 | 123 / .7106 | 44 / .8760 | 38 / .5970 |
| Linear guarded | 100 / .8383 | 120 / .7044 | 41 / .8788 | 38 / .5797 |
| Pairwise guarded | 100 / .8394 | 121 / .7079 | 42 / .8779 | 38 / .5970 |
| Cosine guarded | 100 / .8372 | 121 / .7035 | 42 / .8779 | 38 / .5797 |
| Context standalone | 101 / .8416 | 123 / .7061 | 44 / .8692 | 38 / .5970 |
| Context guarded | 100 / .8394 | 122 / .7048 | 43 / .8769 | 38 / .5797 |

The receipts store each coefficient digest once and only changed domain/category metrics. Omitted metrics equal the baseline. All four consensus routes left E1-AI unchanged and saved three E1 mentions at lower precision. PERSON metrics were unchanged on both cohorts. No new Russian or English quality measurement.

Linear guarded increased official-news overlap F1 from .8399 to .8519 and reduced leakage from .3267 to .2970 at 1.00 false positives per thousand words. Business-act false positives rose from 3.46 to 3.72. Pairwise guarded held business-act density but raised E1 density from .95 to .98 and E1-AI density from 2.24 to 2.29. Linear standalone changed only two lines and saved one business mention. The marginal Wilson intervals in the receipts cannot establish a paired gain. The extra encoder cost and these small, inconsistent gains do not justify spending the reserve. QR-07 and QR-14 remain open.

## Reproduction

Use the pinned V8 corpus D and V10 research directory and caches at `ccd6b6a`, the pre-admission commit containing this driver and the original dataset register. Generate scripts in a new private folder. Run each script on its specified device. Keep retrieved Colab files at `colab-<mode>.json`, versioned Kaggle outputs under `kaggle-<mode>/` and pulled source and metadata under `pulled-<mode>/`. The combined replay reproduced both score dictionaries exactly.

Kaggle `nurs2005/pg-oof-v11-tpu-1221/1` (TpuV5E8) was still queued at 11:17 UTC+5 on December 21. No Kaggle TPU score or parity claim. The measured TPU run used Colab v5e after the v6e allocation was unavailable. All Colab sessions were closed.

~~~powershell
$env:PYTHONPATH="src;evaluation"
.venv\Scripts\python evaluation/kk_org_gate.py $v8 $v10 $folder
.venv\Scripts\python evaluation/kk_org_gate.py score $v8 $v10 $folder $cache $newReceipt cpu gpu tpu context
~~~

## Independent evidence

The [blind calibration](calibration.json) used 80 KazNERD development lines selected by text-only organization cues before seeded ranking. It found 28 of 30 organizations by overlap and 20 exactly. Eight spans were too wide. Overlap F1 .875 and exact F1 .625 apply only to this enriched diagnostic. Prior benchmark exposure is possible.

The [gov.kz reserve](reserve.json) excludes the V10 containment hit before annotation. Two-pass agent review covered 19 complete documents, 147 segments, 51 organization mentions and 14 person mentions. A cue audit and [annotation guide](../../../developer/annotation-guide.ru.md) review removed six generic short forms. Source hashes and offsets were checked with `annotation.py assemble-agent --raw`. All 19 documents contain organizations and span just five source groups. They cannot measure the false-alarm rate on organization-free documents. No detector was run. R2 can only support isolated E1 or calibrated E1-AI evidence.

The [pre-admission scan](verify.json) checked all 19 documents against registered document and legacy sources with zero document conflicts and zero sample exclusions. The final [register entry](../../../../evaluation/datasets.json) excludes a narrative profile and a media accreditation notice with telephone numbers to limit the release to factual news reports without those contacts. See the [article 8 source](https://old.adilet.zan.kz/eng/docs/Z960000006_/compare/rus). The 17 retained documents have 132 segments, 47 organization and 11 person mentions across five groups. The preparation index rejected all 17 whole-document probes. Reserve this release exclusively for a future frozen evaluation. Adding a protected reference changes the leakage fingerprint. Future training must use newly prepared corpora.

The [register-wide audit](scan-audit.json) covered 76 datasets, 950,817 learning texts and 86,713 protected samples. All 30 prior protected parts matched their V8 counts, including exclusions. The new reference kept 16 clean documents and one with boilerplate overlap. Of 47 organization mentions, 39 had surface forms unseen in learning text. Different surface forms may still refer to the same organization. All four shipped models now reference this audit. The weights are unchanged.

Verification on the unchanged application used the V10 scratch installation of 1.31.1 and the local Docker parser image `sha256:d3ad6ed539d17dcb014c0077c2aceff4ababb1285ce6a745f205fd15da98db0e`. The final suite passed 1,152 tests with `--require-no-skips` including direct verification of each production scan receipt. Production provenance passed. No candidate was installed.

The [kazNER study](https://research.nu.edu.kz/en/publications/named-entity-recognition-for-the-kazakh-language/) describes 29,629 sentences and a [second study](https://www.mdpi.com/2078-2489/13/4/180) describes 6,000 sentences with seven categories. Neither search yielded a verified licensed release with reproducible splits. The [KazNER-CS model](https://huggingface.co/Sabi01/kazner-cs-model) declares KazNERD exposure. None supplies a new independent E1 cohort here.
