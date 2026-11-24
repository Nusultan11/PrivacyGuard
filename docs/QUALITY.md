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

### QR-03 Dataset roles and test discipline
Admitted test sets have role `held_out` or `reported_before`; only they produce quality evidence. Admitted learning sets have role `training` (model weights) or `development` (early stopping, candidate and checkpoint selection); they meet `QR-01` like test sets and never produce quality evidence. A corpus without its own split MAY be divided deterministically by text hash (`development_share` in the register). Rules, thresholds, and models MUST NOT be tuned on a test split. Training samples that share any 8-word shingle with a test split or repository text MUST be excluded and counted (`evaluation/train_ner.py`).

### QR-04 Leakage control and privacy
Samples sharing any 8-word shingle with repository text MUST be excluded and counted. Dataset caches MUST live outside the repository; reports contain aggregate counts only, never dataset text or real personal identifiers.

### QR-05 Metric definitions and reporting
Report precision, recall, F1, gold support, prediction count, match rule (*exact span* or *overlap*), and *fully protected rate* per dataset, language, and category. Empty denominators report as `—` or `N/A`. Small samples report `n` and SHOULD include Wilson 95% intervals. Never generalize across languages/categories. List unmeasured categories as `NOT_EVALUATED`.

## 4. Thresholds and verification

### QR-06 External profile qualification
Opening external communication ([`SR-09`](security-model.md#sr-09-external-communication)) requires formal identifiers (`KZ_IIN`, `KZ_BIN`, `DOCUMENT_NUMBER`, `IBAN_CODE`, `PHONE_NUMBER`, `EMAIL_ADDRESS`) to reach **precision ≥ 98 %** and **recall ≥ 99 %** (exact-span) on independent admitted data, plus defined thresholds for any other relied-upon categories.

### QR-07 NLP model or training
An NLP model/statistical recognizer MAY be added only when it improves `PERSON` or `ORGANIZATION` F1 on the admitted sets without reducing precision by > 5 percentage points on any set, is trained solely on admitted real human-annotated data (`QR-01`, `QR-03`), runs locally offline via Presidio, and is hash-pinned. Otherwise record the rejection with measurements.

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
