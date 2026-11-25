# PrivacyGuard Quality and Evidence Rules

Type: normative. Owns the status vocabulary, evidence classes, data governance, quality thresholds `QR-*`, and release criteria. Dataset register: [evaluation/datasets.json](../evaluation/datasets.json). Current measurements: [quality/README.md](quality/README.md).

## 1. Status vocabulary

| Label | Meaning |
| --- | --- |
| `IMPLEMENTED` | Code exists and functional tests pass; product verification not claimed. |
| `VERIFIED` | Required verification performed and passed; evidence referenced. |
| `NOT_VERIFIED` | Implemented, but required verification was not performed (reason stated). |
| `PASS` / `FAIL` | Measured result meets or misses its threshold / required check. |
| `NOT_EVALUATED` | No admissible evidence exists for the claim. |
| `BLOCK` | Capability closed by policy until stated conditions hold. |
| `PLANNED` | Listed in [ROADMAP.md](ROADMAP.md); not implemented. |
| `LIMITATION` | Known restriction disclosed to users where it affects them. |

Claims MUST NOT use a stronger label than their evidence supports. Skipped, timed-out, or unrun checks MUST be reported as such.

## 2. Evidence classes

- **E1 Recognition quality:** real, human-annotated, licensed datasets admitted under `QR-01`.
- **E2 Functional & security correctness:** automated tests (synthetic/template fixtures allowed). Never presented as recognition quality.
- **E3 Product verification:** exercised in a program installed by `installer/install.ps1` (`QR-09`).
- **E4 Performance:** timed/memory measurements under stated environment (`QR-10`; synthetic load allowed).

## 3. Data governance and measurement rules

### QR-01 Admissible recognition evidence
Recognition quality MUST be measured only on datasets in `evaluation/datasets.json` with `"real": true`: natural human-written text created outside this project, human annotation, documented provenance, pinned licence URL, pinned download URL, and SHA-256. Unadmitted sets MUST be listed under `excluded`.

### QR-02 Synthetic data
Synthetic, template, or generated data MUST NOT be used for training, tuning, calibration, model selection, threshold setting, or recognition quality evidence. Allowed only for E2 tests and E4 load benchmarks.

### QR-03 Dataset roles, splits, and test discipline
Admitted test parts have role `held_out` or `reported_before`; only they produce quality evidence. Learning parts have role `training` (model weights) or `development` (early stopping, tuning, calibration, threshold, candidate and checkpoint selection); they meet `QR-01` like test parts and never produce quality evidence. Official splits MUST be kept. A corpus without an official split has role `split` and is divided 70/15/15 (training/development/held-out) by the SHA-256 of near-duplicate groups (`evaluation/real_data.py` `partition`), so related samples never cross parts; other shares are recorded with their reason in the register. Every role is capped per experiment at the register's `sample_budget` (10,000 samples): equal quotas per language, then per dataset part, unused quota passed on, samples chosen by the SHA-256 of their normalized text after cleaning, never by label or result (`real_data.allocate`, `budgeted`); a larger budget needs a measured reason recorded in the register. Historical test samples MUST NOT move into learning parts. A model trained before a split existed is listed in `contaminated_for` and is never scored on that split's test or development parts. Rules, thresholds, and models MUST NOT be tuned, calibrated, or selected on a test part. Looking at test errors to change anything re-roles that part `reported_before`; new claims then need a fresh `held_out` part.

### QR-04 Leakage control and privacy
Learning samples (lines of long texts) that share any 8-word shingle or a normalized text (NFKC, case-folded words) with a test part or repository text MUST be excluded and counted; repeated learning lines keep one copy, and lines repeated with conflicting annotation are dropped (`evaluation/train_ner.py prepare`). Test samples whose normalized text equals a sample the evaluated model may have seen are excluded from scoring and counted. Dataset caches and prepared corpora MUST live outside the repository; reports, logs, receipts, and charts contain aggregate counts only, never dataset text, mention surfaces, or real personal identifiers.

### QR-05 Metric definitions and reporting
Report precision, recall, F1, gold support, prediction count, match rule (*exact span* or *overlap*), and *fully protected rate* per dataset, language, and category. Empty denominators report as `—` or `N/A`. Small samples report `n` and SHOULD include Wilson 95% intervals. Never generalize across languages/categories. List unmeasured categories as `NOT_EVALUATED`.

## 4. Thresholds and verification

### QR-06 External profile qualification
Opening external communication ([`SR-09`](security-model.md#sr-09-external-communication)) requires formal identifiers (`KZ_IIN`, `KZ_BIN`, `DOCUMENT_NUMBER`, `IBAN_CODE`, `PHONE_NUMBER`, `EMAIL_ADDRESS`) to reach **precision ≥ 98 %** and **recall ≥ 99 %** (exact-span) on independent admitted data, plus defined thresholds for any other relied-upon categories.

### QR-07 NLP model qualification
A statistical model is used only for a measured gap that rules, validators, context rules, and Presidio components cannot close (formal identifiers stay with validators), within a task defined in [ARCHITECTURE.md §9.3](ARCHITECTURE.md#93-ml-task-definitions). Work on a language or category starts only when the register holds admitted learning and test parts for it; otherwise the gap is recorded and the scope narrowed. A candidate is trained solely on admitted learning parts (`QR-01`–`QR-04`), selected and calibrated on development parts, runs locally offline behind a Presidio `RecognizerRegistry` recognizer, and is hash-pinned. The following criteria are fixed before a candidate's first test measurement and are applied once, with the whole detector in mixed language mode, to every admitted test part the candidate is not contaminated for:
1. **Gain:** overlap F1 of a shipped category improves on at least one test part, and no part loses more than 1 point of F1 or of fully protected rate against the current shipped configuration.
2. **Precision:** on every part, overlap precision of each shipped category is at most 5 points below the rules-only detector.
3. **Scope:** a category or language that fails 1–2 is not shipped; a language gate MAY limit the model to the languages that pass (D-12).
4. **Resources** (reference host, `QR-10`): installed size growth ≤ 250 MB; analysis time of the `evaluation/load_app.py` fixture ≤ 2× the current version; model load ≤ 5 s; peak RSS growth ≤ 600 MB.
5. **Runtime parity:** the packaged runtime artifact gives identical mentions to the trained model on ≥ 99 % of sampled development lines; a materially changed artifact (quantized, pruned) is a new candidate. An inference change that gives identical mentions on every development line (batching, caching, thread count) needs only this proof and criterion 4; a route that changes which segments the model reads, or a threshold, is part of the candidate.
Failing any criterion keeps the current configuration; the rejection is recorded with measurements.

### QR-08 Functional and security targets (E2)
Every release MUST pass automated checks for: byte-exact restoration of valid references and 0 restorations of foreign/forged/revoked/expired references; pseudonym consistency within scope; 0 unverified or tampered file releases; 0 original-format releases on incomplete coverage; worker denial of network, user files, process creation, and excess memory; window rejection of missing/invalid token, Host, or Origin.

### QR-09 Installed-program verification (E3)
A user-visible function MAY be marked `VERIFIED` only after exercising success and failure paths in a program installed by `installer/install.ps1` (`tests/test_product.py` with `PRIVACYGUARD_RUNTIME` plus window verification).

### QR-10 Performance (E4)
Measurements MUST record wall time, peak memory, document/cell count, isolation profile, and host specs. Compare only runs under the same isolation profile.

### QR-11 Reproducibility
Every E1/E4 record MUST include package version, policy version, rule inventory SHA-256, Git commit and dirty flag, Python version, platform, dataset IDs/hashes, method, and reproducing command, with machine-readable JSON committed alongside. Never edit published measurements.

### QR-12 Local release criteria
Release requires: (1) full test suite passes with skips reported; (2) `tests/test_product.py` passes on fresh install (`PRIVACYGUARD_RUNTIME`); (3) changed UI flows meet `QR-09`; (4) `QR-08` holds; (5) E1 quality and `NOT_EVALUATED` gaps reported and disclosed in README/UI; (6) STATE, ROADMAP, specs updated and verified backup recorded.

### QR-13 ML computation and experiment records
Dataset audit, exploratory analysis, preparation, splitting, training, Optuna tuning, candidate evaluation, calibration, and error analysis MUST run on Kaggle through `evaluation/kaggle_run.py` (private kernels and datasets, pinned detection packages, recorded image); the workstation packages source and reads aggregate results only. Production inference, product integration, installed verification, and E2/E4 tests run locally. Kaggle receives only project source and the public datasets of the register (`SR-16`). Each experiment receipt in `docs/quality/` names its question, baseline, changed variable, source commit, dataset and split identity (corpus SHA-256), configuration, seeds, environment, metrics, resource use, and decision. Hyperparameter search uses Optuna on development parts only, with a recorded sampler seed, pruner, budget, and every trial including pruned and failed ones; a selected configuration is retrained with at least three seeds and its spread reported. Exploratory analysis that informs preprocessing reads learning parts only; test parts get integrity and leakage counts only. Stages are proportional to the change ([ARCHITECTURE.md §9.5](ARCHITECTURE.md#95-development-lifecycle)); a receipt names the stages that do not apply.

### QR-14 Model lifecycle
A model artifact is identified by its digest (`MODEL_SHA256`) and its receipt. Replacement requires `QR-07`, an unchanged rules snapshot (`evaluation/detection_snapshot.py --rules-only`), a `POLICY_VERSION` bump (`PR-10`), and installed verification (`QR-09`). Rollback restores the previous artifact, digest, and policy version from Git and re-runs the release gate. Newly admitted data, a dependency update of the inference runtime, or a changed preprocessing step re-opens qualification; the regression check is a re-run of `evaluation/real_data.py` on the same test parts with the frozen artifact. No telemetry, online learning, or upload of user documents is used to monitor quality.
