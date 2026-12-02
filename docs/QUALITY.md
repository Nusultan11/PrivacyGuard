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
- **R1 AI-verified reference:** measurements against complete annotations produced and adjudicated by registered annotation models under `QR-15`, whose accuracy was measured on admitted human labels. R1 supports research, development diagnostics, error analysis and regression tracking. It never supports a recognition-quality claim to users, `QR-06` or `QR-07` qualification, or a `VERIFIED` status, and it is always reported apart from E1.

## 3. Data governance

### QR-01 Admissible recognition evidence
Admit immutable releases individually in `evaluation/datasets.json`. Record original text provenance, the public URL and SHA-256, applicable text and annotation terms, privacy clearance, intended roles, label mapping, annotation method and coverage, and known exposure. Review relevance and label reliability for the intended objective. The registered role records approved research, training or evaluation use. Record whether derived weights may ship (`deployable_training`) and any obligations. A licence family is insufficient to decide the permitted uses. Unresolved rights or provenance remain pending, and prohibited uses stay excluded. Cloud intake also requires `SR-16` approval for public data transfer.

### QR-02 Synthetic data
Learning and E1 evidence MUST use original human-written source text. Generated documents, templates, substitutions and machine translations cannot supply those texts. E2 tests and E4 load measurements may use fixtures. Training may use manual, automatic, semi-automatic or corrected annotations, weak or distant supervision, pseudo-labeling, active learning, refinement, harmonized labels and distillation. Record annotation provenance, label coverage, verification and teacher exposure as applicable. Apply validation proportional to the objective, including offset and label checks and an error audit where needed. Partial and unlabeled text may support auxiliary objectives. Missing labels in such text MUST NOT become negative examples.

### QR-03 Dataset roles, splits, and budgets
- `training` changes weights. `development` supports tuning, calibration and selection. Development and test require complete human-verified annotation for the declared label scope, including review of omitted entities. `reference` is an AI-verified evaluation part (`QR-15`): it is never learned from, and its results are R1. Only test roles produce E1 results. Qualification requires fresh, independent `held_out` data; `reported_before` preserves historical results. Verify human review independently of the evaluated system. Double annotation and adjudication are available for tasks that need them.
- Preserve official splits. Newly partitioned supervised corpora use 70/15/15 grouped by source and near duplicates; allocate existing or deliberately acquired role-specific releases by their intended use. The split and known exposure are fixed before measurements. Historical test samples MUST NOT move into learning parts. Model exposure predating a split is recorded in `contaminated_for`.
- Size and language mix are experiment decisions. Prefer representative development and test data with enough support for the decision. Use development learning curves and resource measurements to plan scaling. Optional training limits are independent by language. Optional evaluation limits use the same frozen cohort and deterministic sampling for every compared system.
- Never use test results or errors to tune, calibrate, or select. Once test results inform changes, record that cohort as `reported_before` and use fresh `held_out` data for qualification.

### QR-04 Leakage control and privacy
- **Dataset independence:** group documents by `source_family` and track revisions, translations, near duplicates, and exposure (including ancestors, composed models, and teachers). `train_ner.py prepare` excludes and counts learning lines matching exact, normalized, line-normalized, 8-word shingle (substantive and repository), or lexical near-duplicate (token Jaccard ≥ 0.75, containment ≥ 0.85, short char 4-gram Jaccard ≥ 0.78) entries of any protected test/reference part or development part, and binds a `leakage_audit` (`protected_fingerprint`, `datasets_register_sha256`) into `provenance.json`.
- **Fail-closed enforcement:** `train_ner.py`, `train_transformer.py` (`screen`, `tune`, `train`, `export`, `parity`), and `run_v5_gpu.py` verify corpus integrity, file hashes, authorized partitions (zero protected parts in training/development), parent integrity, and `protected_fingerprint` freshness before execution; any protected dataset change invalidates stale corpora. `train_transformer.py tune` binds Optuna studies (`study_fingerprint`) and refuses mismatched resumes.
- **Scoring isolation:** `real_data.py` enforces lineage and exposure across every composed model (including `--ner-beside-packaged`), checks both whole-text and multi-line segment duplicates, marks `independent_qualification` true only for deployable non-contaminated models with fresh unexposed `held_out` E1 samples, and supports `--require-independent`.
- **Independent Blind Test boundary:** an Independent Blind Test MUST use real, licensed, human-annotated `human_documents_v1` data stored under external evaluator custody strictly outside the repository and dev-accessible `PRIVACYGUARD_STORAGE_ROOT` (never registered in `evaluation/datasets.json`; dev-accessible cohorts such as `ru-admin-heldout-20261201` are never Blind Tests). Development produces a frozen `submission.json` (`--blind-submit`); the independent evaluator runs `--blind-evaluate` under a single-use/cohort-retirement ledger quota and returns only an aggregate, hash-bound `attestation.json` with zero item-level results, texts, or document IDs (`provenance.py blind-verify`).
- **Privacy:** store caches and corpora outside Git. Reports, logs, receipts, diagnostics, and charts contain aggregate counts and hashes only. Follow `SR-15` and `SR-16` for storage and transfer.

### QR-05 Metrics
Report precision, recall, F1, gold support, prediction count, match rule (*exact span* or *overlap*), and *fully protected rate* (the privacy metric) per dataset, language, and category. Empty denominators report `—`. Small samples report `n` and SHOULD include Wilson 95 % intervals; system differences use a paired bootstrap over samples. Never generalize across languages or categories. Unmeasured categories are `NOT_EVALUATED`.

## 4. Thresholds and verification

### QR-06 External profile qualification
Opening external communication ([`SR-09`](security-model.md#sr-09-external-communication)) requires formal identifiers (`KZ_IIN`, `KZ_BIN`, `DOCUMENT_NUMBER`, `IBAN_CODE`, `PHONE_NUMBER`, `EMAIL_ADDRESS`) to reach **precision ≥ 98 %** and **recall ≥ 99 %** (exact span) on independent admitted data, plus defined thresholds for any other relied-upon category.

### QR-07 Statistical model qualification
A statistical model is used only for a measured gap that rules, validators, context rules, and Presidio components cannot close, within task T1 ([ARCHITECTURE §7.2](ARCHITECTURE.md#72-task-and-composition)). Research on a language or category needs admitted learning and development parts; qualification also needs an admitted test part. A candidate is trained solely on admitted learning parts whose register entries, like every teacher in its lineage, allow shipping derived weights (`deployable_training`, `QR-01`), selected and calibrated on development parts, runs locally offline behind a Presidio recognizer, and is hash-pinned. The criteria below are fixed in a plan before the first test measurement and applied once, with the whole detector in mixed language mode, to every admitted test part the candidate is not exposed to (`QR-14`):
1. **Gain:** overlap F1 of a shipped category improves on at least one test part; no part loses more than 1 point of F1 or of fully protected rate against the shipped configuration.
2. **Precision:** on every admitted test part, overlap precision of each shipped category must satisfy the support-aware precision gate:
   - When the rules-only detector makes **≥ 30 predictions** (`n_rules >= 30`, sufficient statistical support): overlap precision is at most 5.0 percentage points below rules-only.
   - When the rules-only detector makes **< 30 predictions** (`n_rules < 30`, degenerate small-sample baseline whose Wilson 95 % confidence interval width exceeds ±15 points): overlap precision is (a) at most 5.0 percentage points below the rules-only Wilson 95 % lower confidence bound (when `n_rules > 0`), AND (b) at least an explicit absolute minimum overlap precision floor of **85.0 %** on formal, news, legal, encyclopedic, and web benchmarks (or **80.0 %** on noisy emerging-entity social-media benchmarks such as WNUT-17 / Twitter), with the paired bootstrap 95 % confidence interval of overlap F1 gain strictly above 0.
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
- Dataset audit, exploration, preparation, splitting, training, Optuna tuning, candidate evaluation, calibration, and error analysis MUST run in private Kaggle through `evaluation/kaggle_run.py` hosted Google Colab through `evaluation/colab_run.py` or a private Modal app through `evaluation/modal_run.py`. Pin source, dependencies, data and model revisions. Record the provider, Python and package environment, accelerator, source and stage hashes, and transfer evidence (`SR-16`). Production inference, integration, installed verification, and E2/E4 tests run locally.
- An existing human-verified development cohort can support research and selection within its scope. Fresh representative human-annotated evaluation data remain necessary for new independent qualification under `QR-03`, `QR-07`, and `QR-14`. Record exposure exclusions before comparing checkpoints.
- **Exploration before preprocessing:** every preprocessing step MUST cite an audit finding (`data_audit.py`) or an experiment result. Exploration that informs preprocessing reads learning parts only; test parts get integrity and leakage counts only.
- **Validation after preprocessing:** the prepared corpus MUST be audited (`data_audit.py --corpus`) and the receipt MUST show the count removed by each step and the actual corpus mix and optional sampling limits.
- **Optuna (when used):** on development parts only, with a recorded sampler seed, pruner, and budget, and every trial including pruned and failed ones; a selected configuration is retrained with at least three seeds and its spread reported.
- **Error analysis** on development parts is mandatory before the next change: misses, boundaries, type confusion, annotation, offsets, integration, domain, and seen versus unseen mentions, per language and category.
- Each receipt in `docs/quality/` names its question, baseline, changed variable, source commit, corpus SHA-256, starting checkpoint, configuration, seeds, environment, metrics, resource use, decision, and the lifecycle stages that do not apply ([ARCHITECTURE §7.5](ARCHITECTURE.md#75-model-lifecycle)).
- A rejected experiment is not repeated without new data, a changed method or deployment condition, or another stated hypothesis.

### QR-14 Model lifecycle and reuse
- Every trained or measured model is recorded in `evaluation/models.json` with family, parent, status, exposure, artifact locations and SHA-256, evidence, result, and reuse. A shipped artifact is identified by its digest (`MODEL_SHA256`).
- **Reuse before training from scratch:** a new experiment SHOULD start from a registered checkpoint when one fits the task; it compares at least the checkpoint unchanged, the checkpoint with continued training, and training from the pretrained initialization, on the same parts.
- **Inherited exposure:** a model derived from a checkpoint inherits every part its ancestors were trained, tuned, calibrated, or selected on, and is never scored on those parts. A test part an ancestor was measured on qualifies the descendant only if no decision about the descendant used that part's results; otherwise its result there is disclosed `reported_before` evidence and qualification needs a fresh `held_out` part.
- **Continued training** reports, per language and category, the development change against the parent (regression of earlier capabilities, inherited bias, label-mapping compatibility); a loss of more than 1 point of F1 on a capability the parent passed is a regression.
- **Provenance and ancestry:** every corpus, checkpoint, export, quantized, fused and packaged artifact carries a record of its datasets and versions, corpus hashes, bound `leakage_audit`, parent, teacher models and base model, bound to the artifact's files (`evaluation/provenance.py`). Deployability, ancestry status (`verified_independent_from_scratch`, `unverifiable_external_pretraining`, `confirmed_contaminated`, `unverifiable_ancestry`), and training/development/test exposure (resolved by model ID and artifact SHA-256) are recomputed from the registers at each use, never read from a record. Undisclosed external pretraining corpora (`base_models`, `annotation_models`) MUST NEVER be claimed demonstrably contamination-free. Missing, modified, stale, contaminated, unknown or research-only lineage, an unregistered base model, or a non-deployable teacher keeps the artifact out of production; research artifacts stay usable for research. A production entry in `models.json` holds a record that passes `provenance.py check`, bound to the shipped digest, with the licence and notices its lineage obliges. Exposure from a corrected split is `historical_exposure` and is inherited by descendants.
- **Replacement** requires `QR-07`, an unchanged rules snapshot (`evaluation/detection_snapshot.py --rules-only`), a `POLICY_VERSION` bump (`PR-10`), and installed verification (`QR-09`). The shipped model stays until its replacement is verified. **Rollback** restores the previous artifact, digest, and policy version from Git and re-runs the release gate.
- Newly admitted data, an update of the inference runtime, or a changed preprocessing step re-opens qualification; the regression check re-runs `evaluation/real_data.py` on the same test parts with the frozen artifact. No telemetry, online learning, or upload of user documents is used to monitor quality.

### QR-15 AI-assisted annotation
AI-assisted annotation makes original human-written text usable for training and R1 measurement without human annotators. It never replaces human verification where E1 is required.
- **Annotators:** open-weight models registered in `evaluation/models.json` `annotation_models` with pinned revision, licence, `deployable_teacher` and known exposure. They run only in an authorized research runtime (`SR-16`) through `evaluation/modal_annotate.py`. The PrivacyGuard detector, its models and their ancestors never annotate.
- **Workflow (fixed before the labelled corpus is produced):** written category guidelines; at least three independent extraction passes from at least two model families; acceptance by majority on exact span and category; adjudication of every candidate without a majority; adjudication of unlabeled repetitions of accepted surfaces; an omission review whose proposals need confirmation by an independent verifier; deterministic boundary trimming and a flat span set; document-local PERSON linking. `annotation.py` validates offsets, surfaces and source hashes. A document with a failed chunk is not complete.
- **Measurement:** the same frozen workflow runs on admitted human-labelled parts of the same language and categories that did not shape it. Report precision, recall and F1 (exact and overlap) with Wilson 95 % intervals per category, the single-annotator results, pairwise agreement, majority, adjudication and omission rates, and unresolved counts. Agreement between models is never presented as accuracy. Annotator pretraining may include public benchmarks, so these estimates are disclosed as possibly optimistic.
- **Admission:** format `ai_documents_v1`, `coverage: complete`, `human_verified: false`, `ai_verified: true`, `teacher_models` naming every annotation model, and `annotation.quality_report` linking the measurement receipt. Allowed roles are `training` and `reference`. A reference category is admitted only when its workflow overlap precision and recall are both at least 85 % on every independent human part with at least 50 gold mentions of that category; otherwise that release is training-only. `deployable_training` follows the source rights and every teacher's `deployable_teacher` (`provenance.py`).
- **Use:** R1 results state the evidence class, the annotation models and any shared teacher. A model trained on data labelled by an annotation model of a reference reports that reference result as teacher-correlated. A selection made on a reference part adds `<id>/reference` to the model's development exposure. A release in private research storage is registered with `private_release` (persistent-storage and Modal volume paths) instead of a public URL; it is read only on the workstation and in Modal.
- **Upgrade:** a complete human review through `evaluation/annotation.py` may later make the entry `human_verified`; the review record then states that AI labels were shown as pre-annotation.
