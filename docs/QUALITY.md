# PrivacyGuard Quality and Evidence Rules

Type: normative. Owns the status vocabulary, evidence classes, data governance, thresholds `QR-*`, and release criteria. Dataset register: [evaluation/datasets.json](../evaluation/datasets.json). Model register: [evaluation/models.json](../evaluation/models.json). Measurements: [quality/README.md](quality/README.md).

## 1. Status vocabulary

| Label | Meaning |
| --- | --- |
| `IMPLEMENTED` | Code exists and functional tests pass; product verification not claimed |
| `VERIFIED` | Required verification performed and passed; evidence referenced |
| `NOT_VERIFIED` | Implemented; required verification not performed (reason stated) |
| `PASS` / `FAIL` | Measured result meets / misses its threshold or check |
| `NOT_EVALUATED` | No admissible evidence exists for the claim |
| `BLOCK` | Capability closed by policy until stated conditions hold |
| `PLANNED` | Listed in [ROADMAP.md](ROADMAP.md); not implemented |
| `LIMITATION` | Known restriction, disclosed to users where it affects them |

Claims MUST NOT use a stronger label than their evidence supports. Skipped, timed-out, or unrun checks MUST be reported as such.

## 2. Evidence classes

- **E1 Recognition quality:** real, human-annotated, licensed datasets admitted under `QR-01`.
- **E2 Functional and security correctness:** automated tests; synthetic or template fixtures allowed; never presented as recognition quality.
- **E3 Product verification:** exercised in a program installed by `installer/install.ps1` (`QR-09`).
- **E4 Performance:** time and memory measurements under a stated environment (`QR-10`); synthetic load allowed.

## 3. Data governance

### QR-01 Admissible recognition evidence
Recognition quality MUST be measured only on datasets in `evaluation/datasets.json` with `"real": true`: natural human-written text created outside this project, human annotation, documented provenance, pinned licence URL, pinned download URL, and SHA-256. Unadmitted sets MUST be listed under `excluded` with the reason. The licence of learning data MUST allow shipping weights trained on it: non-commercial and no-derivatives terms exclude training; share-alike corpora stay test or development only.

### QR-02 Synthetic data
Synthetic, template, generated, machine-translated, automatically labeled, or model-corrected data MUST NOT be used for training, tuning, calibration, model selection, threshold setting, or recognition evidence. It is allowed only for E2 tests and E4 load fixtures.

### QR-03 Dataset roles, splits, and budgets
- Test parts have role `held_out` or `reported_before`; only they produce quality evidence. Learning parts have role `training` (weights) or `development` (early stopping, tuning, calibration, threshold, candidate and checkpoint selection) and never produce quality evidence.
- Official splits MUST be kept. A corpus without one has role `split` and is divided 70/15/15 (training/development/held-out) by the SHA-256 of near-duplicate groups (`real_data.partition`); other shares are recorded with their reason in the register.
- **Budget** (register `sample_budget`, enforced by `real_data.check_budget`): training at most 10,000 unique samples per language (Kazakh, Russian, English; 30,000 in total); development and test each 15/70 of training (6,429); all roles together at most 100,000. A language short of data is reported, never filled from another language. Development and test quotas are equal per language with unused quota passed on, then per dataset part. Samples are chosen by the SHA-256 of their normalized text after cleaning, never by label or result (`real_data.allocate`, `budgeted`).
- **Controlled scaling:** a larger training budget is one step of an experiment with the same parts and recipe, keeps 70/15/15 and the 100,000 total, and needs a learning curve on development parts that shows the gain.
- Historical test samples MUST NOT move into learning parts. A model trained before a split existed is listed in `contaminated_for` and is never scored on that split's test or development parts.
- Rules, thresholds, and models MUST NOT be tuned, calibrated, or selected on a test part. Looking at test errors to change anything re-roles that part `reported_before`; new claims then need a fresh `held_out` part.

### QR-04 Leakage control and privacy
Learning samples (lines of long texts) that share an 8-word shingle or a normalized text (NFKC, case-folded words) with a test part or repository text MUST be excluded and counted; repeated learning lines keep one copy; lines repeated with conflicting annotation are dropped (`train_ner.py prepare`). Test samples whose normalized text equals a sample the evaluated model may have seen are excluded from scoring and counted. Dataset caches and prepared corpora MUST live outside the repository. Reports, logs, receipts, and charts contain aggregate counts only: no dataset text, mention surfaces, or real identifiers.

### QR-05 Metrics
Report precision, recall, F1, gold support, prediction count, match rule (*exact span* or *overlap*), and *fully protected rate* (the privacy metric) per dataset, language, and category. Empty denominators report `—`. Small samples report `n` and SHOULD include Wilson 95 % intervals; system differences use a paired bootstrap over samples. Never generalize across languages or categories. Unmeasured categories are `NOT_EVALUATED`.

## 4. Thresholds and verification

### QR-06 External profile qualification
Opening external communication ([`SR-09`](security-model.md#sr-09-external-communication)) requires formal identifiers (`KZ_IIN`, `KZ_BIN`, `DOCUMENT_NUMBER`, `IBAN_CODE`, `PHONE_NUMBER`, `EMAIL_ADDRESS`) to reach **precision ≥ 98 %** and **recall ≥ 99 %** (exact span) on independent admitted data, plus defined thresholds for any other relied-upon category.

### QR-07 Statistical model qualification
A statistical model is used only for a measured gap that rules, validators, context rules, and Presidio components cannot close, within task T1 ([ARCHITECTURE §7.2](ARCHITECTURE.md#72-task-and-composition)). Work on a language or category starts only when the register holds admitted learning and test parts for it. A candidate is trained solely on admitted learning parts, selected and calibrated on development parts, runs locally offline behind a Presidio recognizer, and is hash-pinned. The criteria below are fixed in a plan before the first test measurement and applied once, with the whole detector in mixed language mode, to every admitted test part the candidate is not exposed to (`QR-14`):
1. **Gain:** overlap F1 of a shipped category improves on at least one test part; no part loses more than 1 point of F1 or of fully protected rate against the shipped configuration.
2. **Precision:** on every part, overlap precision of each shipped category is at most 5 points below the rules-only detector.
3. **Scope:** a category or language that fails 1–2 is not shipped; a deterministic route MAY limit the model to what passes. A specialized model is admitted only if the integrated detector with it passes and the shared model cannot pass there.
4. **Resources** (reference host, `QR-10`): installed size growth ≤ 250 MB; analysis time ≤ 2× the shipped version on every `evaluation/load_app.py` fixture (CSV with and without Kazakh names, mixed-length prose, two documents at once); model load ≤ 5 s; peak RSS growth ≤ 600 MB.
5. **Runtime parity:** the packaged artifact gives identical mentions to the trained model on ≥ 99 % of development lines. An inference change with identical mentions on every development line (batching, caching, threads) needs only this proof and criterion 4; a changed artifact, route, or threshold is a new candidate.

Failing any criterion keeps the shipped configuration; the rejection is recorded with measurements in the model register.

### QR-08 Functional and security targets (E2)
Every release MUST pass automated checks for: byte-exact restoration of valid references and 0 restorations of foreign, forged, revoked, or expired references; pseudonym consistency within a scope; 0 unverified or tampered file releases; 0 original-format releases on incomplete coverage; worker denial of network, user files, process creation, and excess memory; window rejection of a missing or invalid token, Host, or Origin.

### QR-09 Installed-program verification (E3)
A user-visible function MAY be marked `VERIFIED` only after its success and failure paths are exercised in a program installed by `installer/install.ps1`: `tests/test_product.py` with `PRIVACYGUARD_RUNTIME` plus window verification.

### QR-10 Performance (E4)
Measurements MUST record wall time, peak memory, document and cell count, isolation profile, and host. Compare only runs on the same host and isolation profile; use the median of at least three interleaved runs.

### QR-11 Reproducibility
Every E1 and E4 record MUST include package version, policy version, rule inventory SHA-256, Git commit and dirty flag, Python version, platform, dataset IDs and hashes, method, and the reproducing command, as committed JSON. Published measurements MUST NOT be edited.

### QR-12 Release criteria
Release requires: (1) the full suite passes with skips reported; (2) `tests/test_product.py` passes on a fresh install; (3) changed UI flows meet `QR-09`; (4) `QR-08` holds; (5) E1 quality and `NOT_EVALUATED` gaps are disclosed in README and UI; (6) STATE, ROADMAP, and specifications are updated and a verified backup is recorded.

### QR-13 ML computation and experiment records
- Dataset audit, exploration, preparation, splitting, training, Optuna tuning, candidate evaluation, calibration, and error analysis MUST run on Kaggle through `evaluation/kaggle_run.py` (private kernels and datasets, pinned detection packages, recorded image). Production inference, integration, installed verification, and E2/E4 tests run locally. Kaggle receives only project source and the register's public datasets (`SR-16`).
- **Exploration before preprocessing:** every preprocessing step MUST cite an audit finding (`data_audit.py`) or an experiment result. Exploration that informs preprocessing reads learning parts only; test parts get integrity and leakage counts only.
- **Validation after preprocessing:** the prepared corpus MUST be audited (`data_audit.py --corpus`) and the receipt MUST show the count removed by each step and the language quotas reached.
- **Optuna:** on development parts only, with a recorded sampler seed, pruner, and budget, and every trial including pruned and failed ones; a selected configuration is retrained with at least three seeds and its spread reported.
- **Error analysis** on development parts is mandatory before the next change: misses, boundaries, type confusion, annotation, offsets, integration, domain, and seen versus unseen mentions, per language and category.
- Each receipt in `docs/quality/` names its question, baseline, changed variable, source commit, corpus SHA-256, starting checkpoint, configuration, seeds, environment, metrics, resource use, decision, and the lifecycle stages that do not apply ([ARCHITECTURE §7.5](ARCHITECTURE.md#75-model-lifecycle)).
- A rejected experiment is not repeated without new data, a changed method or deployment condition, or another stated hypothesis.

### QR-14 Model lifecycle and reuse
- Every trained or measured model is recorded in `evaluation/models.json` with family, parent, status, exposure, artifact locations and SHA-256, evidence, result, and reuse. A shipped artifact is identified by its digest (`MODEL_SHA256`).
- **Reuse before training from scratch:** a new experiment SHOULD start from a registered checkpoint when one fits the task; it compares at least the checkpoint unchanged, the checkpoint with continued training, and training from the pretrained initialization, on the same parts.
- **Inherited exposure:** a model derived from a checkpoint inherits every part its ancestors were trained, tuned, calibrated, or selected on, and is never scored on those parts. A test part an ancestor was measured on qualifies the descendant only if no decision about the descendant used that part's results; otherwise its result there is disclosed `reported_before` evidence and qualification needs a fresh `held_out` part.
- **Continued training** reports, per language and category, the development change against the parent (regression of earlier capabilities, inherited bias, label-mapping compatibility); a loss of more than 1 point of F1 on a capability the parent passed is a regression.
- **Replacement** requires `QR-07`, an unchanged rules snapshot (`evaluation/detection_snapshot.py --rules-only`), a `POLICY_VERSION` bump (`PR-10`), and installed verification (`QR-09`). The shipped model stays until its replacement is verified. **Rollback** restores the previous artifact, digest, and policy version from Git and re-runs the release gate.
- Newly admitted data, an update of the inference runtime, or a changed preprocessing step re-opens qualification; the regression check re-runs `evaluation/real_data.py` on the same test parts with the frozen artifact. No telemetry, online learning, or upload of user documents is used to monitor quality.
