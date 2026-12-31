# PrivacyGuard Quality and Evidence Rules

Type: normative. Owns the status vocabulary, evidence classes, data governance, qualification criteria `QR-*`, and release criteria. Dataset register: [evaluation/datasets.json](../evaluation/datasets.json). Model register: [evaluation/models.json](../evaluation/models.json). Measurements: [quality/README.md](quality/README.md).

## 1. Status vocabulary

| Label | Meaning |
| --- | --- |
| `IMPLEMENTED` | Code exists and functional tests pass; product verification not claimed |
| `VERIFIED` | Required verification performed and passed; evidence referenced |
| `NOT_VERIFIED` | Implemented; required verification not performed (reason stated) |
| `PASS` / `FAIL` | Measured result meets / misses its criterion or check |
| `NOT_EVALUATED` | No admissible evidence exists for the claim |
| `BLOCK` | Capability closed by policy until stated conditions hold |
| `PLANNED` | Listed in [ROADMAP.md](ROADMAP.md); not implemented |
| `LIMITATION` | Known restriction, disclosed to users where it affects them |

Claims MUST NOT use a stronger label than their evidence supports. Skipped, timed-out, or unrun checks MUST be reported as such.

## 2. Evidence classes

- **E1 Human-verified:** real, licensed, human-annotated datasets admitted under `QR-01`.
- **E1-AI AI-verified:** real, licensed datasets annotated by a calibrated AI workflow (`ai_documents_v1`, `QR-15`). Admissible for training, development, isolated evaluation, and local-product qualification (`QR-07`). Always labeled separately from human E1, disclosing annotation models and any shared teacher correlation.
- **R2 Single-agent self-verified:** real, licensed public documents annotated and two-pass self-verified by a development agent (`agent_documents_v1`, `QR-15`) with blind benchmark calibration. Admissible as a protected diagnostic reference and supporting evidence for local-product qualification alongside E1 / E1-AI checks; never represented as independent human verification or E1.
- **E2 Functional and security correctness:** automated tests; synthetic or template fixtures allowed; never presented as recognition quality.
- **E3 Product verification:** exercised in a program installed by `installer/install.ps1` (`QR-09`).
- **E4 Performance:** time and memory measurements under a stated environment (`QR-10`); synthetic load allowed.

## 3. Data governance

### QR-01 Admissible recognition data
Admit immutable releases individually in `evaluation/datasets.json`. Record original text provenance, public HTTPS URL (or `private_release` storage path) and SHA-256, applicable licence and obligations, intended roles, label mapping, annotation method and coverage, `deployable_training`, and known exposure. Unresolved rights stay excluded from deployable training. Apply SR-15/16 before cloud intake. Freeze release ID, source family, schema and parser revision, source and annotation rights, eligibility per use, coverage per label, split manifest and lineage from each input digest through each transform and exclusion to output hashes. Assign a new ID to changed bytes. Keep unresolved candidates outside admitted parts.

Before admission and after material corpus changes, reproduce EDA with [the audit pipeline](developer/api.md#5-extending-detection-and-ml). Check counts and hashes, schema, missing or malformed fields, inconsistent labels, duplicate groups, offsets and boundary agreement. Quantify language, source, domain and class support, imbalance, ambiguity, confirmed hard negatives and sampling bias. Compare learning and evaluation distributions through permitted aggregates. Keep sealed files blind. Record gaps, exclusions, representation limits and preparation or modeling decisions. Reject unresolved integrity or leakage defects. Restrict unsupported claims. Bind the Drive report digest, input pins, command and decision to the release.

### QR-02 Real source text
Learning and recognition evaluation MUST use original human-written source text. Generated documents, templates, substitutions, and machine translations cannot supply those texts. E2 tests and E4 load measurements may use fixtures. Training may use manual, AI-verified, semi-automatic, weak/distant, pseudo-labeled, or distilled annotations with recorded provenance. Partial and unlabeled text may support auxiliary objectives; missing labels MUST NOT become negative examples.

### QR-03 Dataset roles and splits
- `training` changes weights. `development` supports tuning, calibration, and selection. `held_out`, `reported_before`, and `reference` evaluate generalization.
- Complete human-verified (E1) and calibrated AI-verified (`ai_documents_v1`, E1-AI) releases may serve `training`, `development`, `held_out`, `reported_before`, or `reference`. Single-agent self-verified (`agent_documents_v1`, R2) serves `reference`.
- Preserve official splits. Newly partitioned corpora use 70/15/15 grouped by source and near duplicates. Never train on evaluation parts or tune directly on held-out test sets. Record prior exposure in `contaminated_for` or `exposure`.
- Ordinary development needs no external annotator or external custodian. Apply QR-07 criterion 7 to recognition replacements and QR-12 to production.

### QR-04 Leakage control and privacy
- **Dataset independence:** group documents by `source_family` and track exposure across ancestors, composed models, and teachers. `train_ner.py prepare` excludes learning lines matching exact, normalized, substantive line-normalized, substantive 8-word shingle (and repository shingles), or lexical near-duplicate (token Jaccard ≥ 0.75, containment ≥ 0.85, short char 4-gram Jaccard ≥ 0.78) entries of protected evaluation/reference parts or development parts, and binds `leakage_audit` (`scan_version`, `protected_fingerprint`, `datasets_register_sha256`) into `provenance.json`. The thresholds and rules have one owner, `provenance.LEAKAGE_POLICY` (`contamination-scan.v3`). On long evaluated documents (≥ 100 words), substantive shared lines or shingles exclude a document when rare (`df ≤ 2`) and covering an evaluated mention (`entity_context`), when substantive overlap reaches 20%, or on a rare verbatim paragraph ≥ 40 words; formulaic boilerplate (`df > 50`) is reported without masking whole-document duplicate checks. Unknown decision kinds fail closed. Document identity: a `source_sha256` equal to a registered dataset's own digest names a whole multi-document source and is matched by text only. Training-only re-annotations and subsets of one learning text share a `release_family` and are one source for cross-entry collisions; one corpus takes at most one release of a family. Protected entries never belong to a family. A released document is never matched against its own origin (the register entry whose digest is its `source_sha256`); every lineage exposed to a learning part of that origin is `skipped_exposed` on the document part instead.
- **Fail-closed integrity:** `train_ner.py` and `train_transformer.py` verify corpus integrity, file hashes, authorized partitions (zero protected parts in training/development), parent integrity, and `protected_fingerprint` freshness. Corrupt, truncated, or partially parsed sources fail closed (`parsed_samples` pinned in `datasets.json`); only quarantined learning-only sources (`quarantined_corrupt_source`) are tolerated outside deployable training.
- **Scoring isolation:** `real_data.py` enforces lineage and exposure across composed models, excludes evaluated samples matching learning or contaminated text via streamed `ContaminationScan`, and reports `unseen` vs `seen` mention recall (`--mention-level` for long documents with shared context).
- **Privacy:** store caches and corpora outside Git. Committed reports, logs, receipts, and charts contain aggregate counts and hashes only. Follow `SR-15` and `SR-16`.

### QR-05 Metrics
Report precision, recall, F1, gold support, prediction count, match rule (*exact span* or *overlap*), and *fully protected rate* per dataset, language, and category. Document-level privacy claims also report document leakage rate, residual mentions, repeated-entity consistency, and false-positive density on the application path (`real_data.py --pipeline document`). Empty denominators report `—`. Include Wilson 95% intervals or paired bootstrap where sample sizes warrant them. Never generalize across unmeasured languages or categories; mark unmeasured areas `NOT_EVALUATED`.

## 4. Thresholds and verification

### QR-06 External profile qualification
Opening external communication ([`SR-09`](security-model.md#sr-09-external-communication)) remains `BLOCK` and requires human-verified formal identifier evidence (`KZ_IIN`, `KZ_BIN`, `DOCUMENT_NUMBER`, `IBAN_CODE`, `PHONE_NUMBER`, `EMAIL_ADDRESS`) reaching **precision ≥ 98 %** and **recall ≥ 99 %** (exact span), plus defined thresholds for any other relied-upon category and maintainer approval.

### QR-07 Local-product statistical model qualification
Statistical models address open-vocabulary recognition gaps (such as personal and organization names in free text, [ARCHITECTURE §7](ARCHITECTURE.md#7-statistical-recognition-hybrid-architecture)) that deterministic rules cannot close. A candidate trains only on deployable, leakage-checked data (`deployable_training: true` and deployable base/teacher models), runs locally offline behind a Presidio recognizer (`SR-17`), and is SHA-256 pinned.

Acceptance is proportionate, scope-based, and evidence-driven — a model is evaluated within its declared operational scope (language, category, domain) using isolated E1 or calibrated E1-AI alongside full regression checks. Zero-leakage R2 references may support that evidence as defined in [§2](#2-evidence-classes).

1. **Demonstrated gain in scope:** measurable, reproducible improvement in F1, recall, fully protected rate, or false-positive reduction within the candidate's target scope compared to the shipped configuration.
2. **Proportionate precision/recall balance:** precision and recall are appropriate to the target category, domain, and privacy risk. Universal superiority across every unrelated or noisy out-of-domain benchmark is not required when the model is scoped to its passing domain/script and brings clear net value.
3. **No unacceptable regression:** unchanged deterministic rules (`evaluation/detection_snapshot.py --rules-only` when rules are untouched), no unacceptable regression in previously shipped capabilities outside the replaced scope, and no document-level privacy regression on the application path (`real_data.py --pipeline document`).
4. **Local resource budget (`QR-10`):** installed size growth ≤ 250 MB; analysis time ≤ 2× shipped on `evaluation/load_app.py` fixtures; model load ≤ 5 s; peak RSS growth ≤ 600 MB.
5. **Runtime parity:** packaged artifact matches trained model predictions on ≥ 99% of development lines.
6. **Honest disclosure:** evidence class (E1, E1-AI, R2), operational scope, and known limitations are clearly disclosed in `STATE.md`, `README.md`, and UI help.
7. **Future recognition replacements:** require the [original-file decision](quality/ml/file-privacy-20261229/README.md#one-use-decision) for the claimed scope in addition to the checks above. Freeze the registered builds, effective recipe, leakage evidence, human release and risk limits before access. Preserve private paired counts and immutable exposure claims. Prior publication in any category, related sources, shared supervision, missing provenance or unverified independence exclude fresh confirmation. E1-AI and R2 remain supporting evidence. Partial processing, unsupported strata, repeated confirmation, unresolved extraction gaps and missing evidence cannot support promotion. A local ACCEPT does not authorize external use.

Rejected candidates leave no code in `src/` and are recorded in `evaluation/models.json`.

### QR-08 Functional and security targets (E2)
Every release MUST pass automated checks for: byte-exact restoration of valid references and 0 restorations of foreign, forged, revoked, or expired references; pseudonym consistency within a scope; 0 unverified or tampered file releases; 0 original-format releases on incomplete coverage; worker denial of network, user files, process creation, and excess memory; window rejection of a missing or invalid token, Host, or Origin.

### QR-09 Installed-program verification (E3)
A user-visible function MAY be marked `VERIFIED` only after its success and failure paths are exercised in a program installed by `installer/install.ps1`: `tests/test_product.py` with `PRIVACYGUARD_RUNTIME` plus window verification.

### QR-10 Performance (E4)
Measurements MUST record wall time, peak memory, document and cell count, isolation profile, and host. Compare only runs on the same host and isolation profile; use the median of at least three interleaved runs.

### QR-11 Reproducibility
Every recognition and E4 record MUST include package version, policy version, rule inventory SHA-256, Git commit and dirty flag, Python version, platform, dataset IDs and hashes, method, and reproducing command as committed JSON. Published measurements MUST NOT be edited.

### QR-12 Release criteria
For each development release require the full suite, a fresh installed product test, QR-08/09, evidence classes and limitations in README and UI, current specifications and STATE, and [verified source recovery](developer/api.md#source-recovery). Report unavailable checks as NOT_VERIFIED. Never qualify with a required skip.

For production, require **every row** on the exact candidate and supported scope. Bind each decision to commit, artifact digests, build, environment, reviewer, method, frozen acceptance limits, evidence location and result. Block promotion on missing, stale, failed, skipped or irreproducible evidence. Document any scope exclusion before testing. Reopen affected gates on changes. Never change thresholds after seeing results.

| Gate | Required evidence and passing condition |
| --- | --- |
| Function and integration | Hosted Verify and Qualify lifecycle plus full no-skip suite. Pass installed intake, review, batch, protection, re-extraction and permitted restoration for each claimed format. Reject uncovered, tampered and unsupported paths per SR-02–05. |
| Lineage and privacy quality | Pass QR-01–05, QR-07, QR-11 and QR-14 for scope. Reconcile locks, registers, ancestors and runtime hashes. Require independent one-use original-file evidence for production claims, including residual disclosure, false positives, boundaries and cross-domain drift within frozen limits. Exclude unsupported scope explicitly. Keep external routes subject to QR-06. |
| Security | Refresh the threat model and data-flow inventory. Pass QR-08 on both isolation profiles and all applicable SR/PR controls. Obtain independent assessment and retest of fixes. Zero open high or critical findings or unmitigated privacy violations. Record residual-risk acceptance. |
| Reliability and backend | Verify contracts, limits, overload, concurrent requests, cancellation, expiry, crash, retry, disk exhaustion and recovery on supported hosts. Zero lost committed state, duplicate releases or unauthorized restores. Meet predeclared latency, throughput and memory budgets under QR-10 and roadmap 10. |
| Window | Pass QR-09 for all supported languages. Verify every action and recovery with keyboard and screen reader, responsive layout, contrast, focus and status announcements. Require automated and manual WCAG 2.2 AA review, zero unresolved violations, console errors or CSP violations. |
| Supply chain and delivery | Rebuild unsigned payload and Setup independently byte-for-byte. Match pinned inputs and notices, clear redistribution rights, review advisories and close exploitable findings. Verify SR-13 signatures and trusted timestamps. Pass roadmap 5 and 9 including rollback, offline operation, data retention, policy enforcement and uninstall. |
| Pilot and support | Before limited deployment pass technical gates and authorize participants and scope. Require consent, local data controls, aggregate-only observations, predeclared completion, time, correction and failure limits, zero disclosure incidents and tested stop/rollback. Record results, support owner, escalation drill and remediation. |
| Release | Publish only after passing pilot and technical checks. Require reviewed change notes, localized instructions, known limitations, compatible update range, recovery proof, signed checksums, immutable tag and accountable approval. |

### QR-13 Autonomous ML engineering and experiment records
- Define the privacy failure, scope, hypothesis, rule-only and shipped baselines, primary metric, risk limits, stopping rule and decision before fitting. Choose architectures, initialization, annotation, preprocessing, seeds and tuning to answer the question. No mandatory search ladder.
- Run the shared pipeline under SR-16 and [the research procedure](developer/api.md#research-execution). Freeze run ID, parent, input releases and partitions, Git revision and bundle digest, configuration, code and dependency pins, seeds, environment and hardware. Record provider attempt, outputs, checkpoints, elapsed resources, terminal status and failure or resumption point.
- Compare matched cohorts and budgets. Isolate contributions with ablations. Analyze development misses, excess masking, boundaries, repeats and distribution shifts. Fit calibration on development only. Report uncertainty under QR-05, runtime parity and cost. Freeze selection before confirmation. Retain the qualified route unless every replacement gate passes.
- Persist complete eligible records in Drive. Commit only compact QR-11 receipts, references and accept, reject or blocked decisions. Preserve negative and interrupted runs.

### QR-14 Model lifecycle
- Record every trained or measured model in `evaluation/models.json` with family, parent, status, exposure, artifact locations and SHA-256, evidence, result, and reuse. A shipped artifact is pinned by `MODEL_SHA256` (or equivalent constant in `detection_ner.py`).
- **Provenance:** corpora, checkpoints, exports, and packaged artifacts carry `provenance.json` bound to their files (`evaluation/provenance.py`). Deployability, licence obligations, and exposure are recomputed from the registers at each use. Undisclosed external pretraining corpora are disclosed as `unverifiable_external_pretraining`. Missing, tampered, contaminated, or non-deployable lineage keeps an artifact out of production.
- **Replacement and rollback:** replacement requires `QR-07`, a `POLICY_VERSION` bump (`PR-10`), and installed verification (`QR-09`). Rollback reverts the model directory, digest, and policy version in Git and re-runs the release gate. No telemetry or upload of user documents is ever used.

### QR-15 AI-assisted annotation
AI-assisted annotation turns original human-written public text into complete, offset-verified datasets for training, development, and local-product evaluation without requiring external human annotators.
- **Calibrated AI workflows (`ai_documents_v1`, evidence E1-AI):** use registered open-weight annotation models (`evaluation/models.json` `annotation_models`, pinned revision, licence, `deployable_teacher`) in a reproducible workflow (`evaluation/annotate_run.py` or equivalent). Validate offsets, surfaces, source hashes, and PERSON links with `evaluation/annotation.py`. Measure workflow accuracy on admitted human benchmarks of the same language and link the aggregate receipt in `annotation.quality_report`. Admissible for `training`, `development`, `held_out`, `reported_before`, and `reference`. Always report E1-AI results apart from human E1, disclosing teacher models and any shared teacher correlation.
- **Single-agent self-verified references (`agent_documents_v1`, evidence R2):** a development agent may directly annotate and two-pass self-verify approved public research documents in private persistent storage, validated by `evaluation/annotation.py assemble-agent --raw` and accompanied by a blind human-benchmark calibration receipt (`evaluation/agent_validation.py`). Admissible for `role: "reference"` (protected from training leakage) and as supporting evidence for local-product qualification when paired with E1 / E1-AI checks; never represented as independent human verification or E1.
- **Privacy:** raw texts, review sheets, and private releases stay in private persistent storage (`private_release.storage`) outside Git and MCP servers; only aggregate receipts enter Git (`QR-04`, `SR-16`).
