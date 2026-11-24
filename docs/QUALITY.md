# PrivacyGuard Quality and Evidence Rules

Type: normative. This document owns the status vocabulary, evidence classes, data governance, quality thresholds `QR-*`, and release criteria. The dataset register is [evaluation/datasets.json](../evaluation/datasets.json). Current measurements are in [quality/README.md](quality/README.md). Verification status is in [STATE.md](STATE.md).

## 1. Scope

These rules apply to every claim about recognition quality, extraction, protection, restoration, security behavior, performance, and product readiness, in every document, commit message, and report.

## 2. Status vocabulary

| Label | Meaning |
| --- | --- |
| `IMPLEMENTED` | Code exists and its functional tests pass. Product verification is not claimed. |
| `VERIFIED` | The required verification for the item was performed and passed. The evidence is referenced. |
| `NOT_VERIFIED` | Implemented, but the required verification was not performed. The reason is stated. |
| `PASS` | A measured result meets its threshold. |
| `FAIL` | A measured result misses its threshold, or a required check failed. |
| `NOT_EVALUATED` | No admissible evidence exists for the claim. |
| `BLOCK` | The capability is closed by policy until stated conditions hold. |
| `PLANNED` | Listed in the roadmap; not implemented. |
| `LIMITATION` | A known restriction of the current version, disclosed to users where it affects them. |

Archived reports under [history/](history/README.md) use additional labels (`PASS_LOCAL`, `PASS_MOCK`, `NOT_QUALIFIED`, `PASS_FUNCTIONAL_LOAD`, `N/A_WEB`). They keep their recorded meaning and are not used for new claims.

A result MUST NOT be presented with a stronger label than its evidence supports. A skipped, timed-out, or unrun check MUST be reported as such.

## 3. Evidence classes

| Class | What it proves | Admissible sources |
| --- | --- | --- |
| E1 Recognition quality | How well detection finds real sensitive data | Only datasets admitted under `QR-01` |
| E2 Functional and security correctness | That code meets its contracts, including adverse cases | Automated tests; synthetic and template fixtures are allowed |
| E3 Product verification | That a visible function works in the installed program | Installation by `installer/install.ps1` and use of the real window or worker (`QR-09`) |
| E4 Performance | Time, memory, and throughput under stated load | Measurements with recorded environment (`QR-10`); synthetic load input is allowed |

E2 results MUST NOT be presented as recognition quality. Diagnostic runs on synthetic or unadmitted corpora are not evidence of any class; past diagnostics are kept in [history](history/README.md) for traceability.

## 4. Data governance

### QR-01 Admissible recognition evidence

Recognition quality MUST be measured only on datasets that are listed in `evaluation/datasets.json` with `"real": true` and that meet all of the following:

- natural text written by people for purposes other than this project;
- human annotation of the measured categories;
- documented provenance;
- a licence that permits the use, with a pinned licence URL;
- a pinned download URL (commit or revision) and SHA-256.

A dataset with unknown rights, undocumented provenance, or generated content MUST be listed under `excluded` with the reason.

### QR-02 Synthetic data

Synthetic, template, and machine-generated data MUST NOT be used for training, tuning, calibration, model selection, threshold setting, or quality evidence. It MAY be used only in functional and security tests (class E2) and as load input for performance measurements (class E4). A performance result MUST NOT be presented as recognition quality.

### QR-03 Dataset roles and test discipline

- Each admitted dataset MUST have a role: `held_out` (never used for development) or `reported_before` (measured earlier; disclosed as such).
- Rules, thresholds, and models MUST NOT be adjusted on a test split. A measurement taken after such an adjustment on the same split is invalid.
- A model MAY be trained or tuned only on a separate admitted training split. Training and test data MUST be checked for leakage against each other.

### QR-04 Leakage control and privacy of datasets

- Samples that share any 8-word shingle with repository text MUST be excluded from measurement, and the count of exclusions MUST be reported.
- Dataset files MUST be cached outside the repository. Reports MUST contain aggregate counts only, never dataset text.
- Real identifiers of people (IIN, document numbers, accounts) MUST NOT be committed in any form.

## 5. Measurement rules

### QR-05 Metric definitions and reporting

- **Precision, recall, F1** are reported per dataset, language, and category, with support (gold count) and prediction count. A metric with an empty denominator is reported as `—` or `N/A`, never as 100 %.
- **Match rule** MUST be stated with each result. The admissible rules are:
  - *exact span*: one-to-one match of category and half-open Unicode code-point range;
  - *overlap*: a gold mention counts as found when any prediction of the same category overlaps it; a prediction counts as correct when it overlaps any gold mention of the same category.
- **Fully protected rate** is the share of gold mentions that lie completely inside some finding of any category.
- Small samples MUST report the sample size; confidence intervals SHOULD be given (Wilson 95 %).
- Results of one language, dataset, or category MUST NOT be generalized to others.
- Categories without admissible data MUST be listed as `NOT_EVALUATED` with the reason.

## 6. Thresholds

### QR-06 External profile qualification

The cloud and external provider profile ([`SR-09`](security-model.md#sr-09-external-communication)) MAY open only when formal identifiers (`KZ_IIN`, `KZ_BIN`, `DOCUMENT_NUMBER`, `IBAN_CODE`, `PHONE_NUMBER`, `EMAIL_ADDRESS`) reach **precision ≥ 98 %** and **recall ≥ 99 %** under the exact-span rule on independent admitted data. The results MUST be reported per category and language (`QR-05`). Thresholds for names, addresses, organizations, and commercial terms MUST be defined before any profile that relies on them is opened.

### QR-07 NLP model or training

A statistical recognizer, an NLP model, or trained component MAY be added only when:

- it improves F1 for `PERSON` or `ORGANIZATION` on the independent admitted datasets of the register;
- it does not reduce precision by more than 5 percentage points on any of them;
- it was trained only on admitted real, human-annotated data (`QR-01`, `QR-03`);
- it runs locally, without network access, through the Presidio registry, and is pinned with hashes.

If these conditions are not met, the decision not to add the model MUST be recorded with the measurements.

### QR-08 Functional and security targets

Each target is checked by automated tests (class E2) and MUST hold for every release:

| Area | Target |
| --- | --- |
| Restoration | Byte-exact equality with the stored UTF-8 value for every valid reference; 0 restorations of foreign, forged, revoked, or expired references |
| Pseudonym consistency | Equal values in one scope share one label; different values never share one |
| Output verification | 0 released files that differ from the expected text; tampering detected |
| Coverage | Every unsupported element reported; 0 original-format outputs with incomplete coverage |
| Outbound leakage | 0 source values, canaries, or secret-derived values in any outbound body, header, or result |
| Computation | Results equal an independent `Decimal`/`Fraction` oracle, including rounding, scale, currency, and zero division |
| Isolation | Network, user files, process creation, and excess memory denied to the worker |
| Window | Requests without token, Host, or Origin rejected |

## 7. Product and performance verification

### QR-09 Installed-program verification

A user-visible function MAY be reported as `VERIFIED` only after it was exercised in a program installed by `installer/install.ps1`, with the real document worker, including the success path and at least one failure path. `tests/test_product.py` with `PRIVACYGUARD_RUNTIME` set covers the worker part; the window flow MUST also be exercised in the installed program.

### QR-10 Performance

- The load target is **100,000 records** in a batch run. Optimization MUST be driven by measurements.
- Each measurement MUST record: wall time, CPU time, peak memory (and sampling method), record count, rejected and unprocessed counts, timeouts, isolation profile, host CPU and memory, and concurrent load on the host.
- Targets and measurements MUST be reported separately. A run with failures or a remainder MUST be reported with its failure codes.
- Comparisons are valid only between runs with the same isolation profile and comparable host load.

## 8. Reproducibility

### QR-11 Evidence metadata

Every E1 and E4 result MUST record: package version, policy version, rule inventory hash, Git commit and whether the tree had uncommitted changes, Python version, platform, dataset identifiers and hashes, method, and the command that reproduces it. Machine-readable results MUST be committed next to the report. Recorded measurements MUST NOT be edited after publication; a new measurement creates a new record.

## 9. Release criteria

### QR-12 Local release

A version MAY be released when all of the following hold:

1. The full test suite passes; skips are reported with reasons.
2. `tests/test_product.py` passes on a fresh installation with `PRIVACYGUARD_RUNTIME` set.
3. Every visible function changed in the release meets `QR-09`.
4. The `QR-08` targets hold.
5. Recognition quality is reported under `QR-05` for every admitted dataset, and every category without admissible data is listed as `NOT_EVALUATED`. The README and the application disclose the limitations that affect users.
6. STATE, ROADMAP, and affected specifications are updated, and a verified backup is recorded.

A local release does not open the external profile; that requires `QR-06` and [`SR-09`](security-model.md#sr-09-external-communication).
