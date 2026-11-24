# PrivacyGuard — Development Agent Instructions

This file is the operational entry point for autonomous development agents and human contributors. It defines process rules only. Technical requirements live in the documents listed in [section 3](#3-governing-documents).

These instructions do not apply to external AI clients that use PrivacyGuard at runtime. Their instructions are in [docs/agent-integration.md](docs/agent-integration.md) and the shipped skill [SKILL.md](src/privacyguard/skills/privacyguard-local/SKILL.md).

## 1. Mission

PrivacyGuard is a Windows desktop application for people without technical training. It finds personal and confidential data in documents, replaces it with labels such as `[ИМЯ-1]`, saves a verified protected copy, and restores the original values on the same computer. All processing is local. The product is a modular Python monolith built on Microsoft Presidio.

## 2. Communication

- Reply to the maintainer in Russian. Keep code, commands, paths, and identifiers in their original form.
- Write repository documentation, code comments, and commit messages in English.
- Do not remove or degrade existing user-facing language support. The application interface is in Russian; detection supports Kazakh, Russian, English, and mixed text.

## 3. Governing documents

The [documentation map](docs/README.md) lists every document, its owner topic, and the terminology. On conflict, the higher entry wins:

| Rank | Document | Governs |
| --- | --- | --- |
| 1 | `AGENTS.md` | Agent process, repository rules, completion criteria |
| 2 | [docs/security-model.md](docs/security-model.md) | Security requirements `SR-*` |
| 3 | [docs/QUALITY.md](docs/QUALITY.md) and [evaluation/datasets.json](evaluation/datasets.json) | Evidence rules, data governance, thresholds `QR-*`, release criteria |
| 4 | [docs/policies.md](docs/policies.md) | Protection decision rules `PR-*` |
| 5 | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/workspace.dsl](docs/workspace.dsl) | Current design, interfaces, limits, design decisions |
| 6 | [docs/STATE.md](docs/STATE.md) | Current implementation and verification status |
| 7 | [docs/ROADMAP.md](docs/ROADMAP.md) | Planned work and its exit criteria |

Documents under [docs/history/](docs/history/README.md) are frozen records. They MUST NOT be used as requirements.

Resolve discrepancies as follows:

- Code and recorded evidence determine what the system does. Normative documents determine what it MUST do.
- If documentation describes behavior the code does not have, correct the documentation.
- If code violates a normative requirement, treat it as a defect: fix the code, or record the gap in STATE as an open problem. Do not weaken a requirement to match the code. Do not change product behavior only to match inaccurate documentation.

## 4. Mandatory constraints

Each constraint is defined in full in the referenced source.

- Process user documents only on the local computer. No user data leaves it (`SR-01`, `SR-09`).
- Parse and write documents only in an isolated worker: Windows AppContainer or Linux Docker (`SR-02`).
- Release a written file only after re-extraction and comparison. Incomplete coverage forbids output in the original format (`SR-04`, `SR-05`).
- Use Presidio as the detection engine (`RecognizerRegistry`, predefined recognizers) and anonymization engine (`AnonymizerEngine`). Add an NLP model or training only under `QR-07`.
- Prove recognition quality only with real, human-annotated, licensed data (`QR-01`–`QR-04`). Report missing evidence as `NOT_EVALUATED`.
- Keep the cloud and external provider profile at `BLOCK` until `QR-06` passes and every condition of `SR-09` holds.
- Keep the product local and light: no external OCR, RAG, or heavy infrastructure ([ARCHITECTURE.md](docs/ARCHITECTURE.md#10-design-decisions), D-08).
- Every visible function MUST perform a real operation and MUST be verified in the installed program before it is reported as verified (`QR-09`).
- Interface and error texts MUST state in plain language what happened and what to do. They MUST NOT show error codes or architecture terms, and MUST NOT hide quality or security limitations.
- Pin every runtime dependency with a SHA-256 hash in `installer/requirements.lock`. Keep dependencies minimal.

## 5. Prohibited operations

An agent MUST NOT:

- send user documents, extracted values, Vault contents, keys, or exact computed results to any external service, model, or tool;
- connect an MCP server or other external tool without a concrete need; before any user data reaches such a tool, it MUST confirm permission and the exact fields transferred;
- use synthetic, template, or generated data for training, tuning, calibration, model selection, or quality evidence;
- tune rules or thresholds on a test split, or report a measurement after changing rules on the same split;
- weaken, bypass, or disable a security control, or report `FAIL`, `NOT_EVALUATED`, or `NOT_VERIFIED` as a pass;
- populate the HTTPS route registry (`src/privacyguard/_provider_routes.py`) without the qualification evidence required by `SR-09`;
- edit historical measurements or files under `docs/history/` except to repair links;
- rewrite Git history, force-push, or commit to a branch other than `main`;
- commit secrets, Vault databases, keys, dataset caches, environments, or build output.

## 6. Determining the actual state

1. Read [docs/STATE.md](docs/STATE.md) and the [ROADMAP](docs/ROADMAP.md) item in scope.
2. Read only the sections of ARCHITECTURE, security-model, policies, and QUALITY that the work touches.
3. Verify the claims: `git status`, `git log --oneline -10`, and the test suite.

```powershell
python -m pytest -q -ra
```

Tests that need a real isolated worker skip unless `PRIVACYGUARD_RUNTIME` (installed AppContainer runtime), `PRIVACYGUARD_TEST_IMAGE`, or `PRIVACYGUARD_TEST_PROVIDER_IMAGE` (immutable Docker image IDs) is set. A skipped test is not a passed test. Report skips with their reasons.

## 7. Work cycle and completion criteria

Complete one roadmap item per work cycle. Start the next item only when the maintainer requests it. Do not stop at analysis or proposals; deliver the item to the state below.

A work cycle is complete when all of the following hold:

1. The change is implemented with tests for the new behavior and for adverse cases (invalid input, failures, limits).
2. The full test suite passes. Every skip and every unrun check is reported.
3. User-visible changes are verified in a program installed by `installer/install.ps1`. If this is impossible, STATE records the change as `NOT_VERIFIED` with the reason.
4. Quality claims meet [QUALITY.md](docs/QUALITY.md). Measurements state their dataset, denominator, and environment.
5. Documentation is consistent: STATE reflects the new facts, the finished item is removed from ROADMAP, affected specifications are updated, and all links resolve.
6. A backup of the Git tree is stored outside the working tree, its restoration is verified, and its identifier is recorded in STATE ([procedure](docs/developer/api.md#source-backup)).
7. The change is committed to `main` after the index is checked for secrets and unrelated files. Temporary artifacts created during the cycle are deleted.

## 8. Documentation rules

- State every fact and requirement in one place. Link to it; do not copy it.
- Write normative statements only in normative documents (ranks 1–4 and the dataset register) and use MUST, MUST NOT, SHOULD, and MAY as defined in RFC 2119.
- Use the status vocabulary of [QUALITY.md §2](docs/QUALITY.md#2-status-vocabulary) and the terms of the [glossary](docs/README.md#terminology).
- Distinguish targets from measurements. Record timeouts, failures, and skipped runs.
- STATE describes the latest version only. Move superseded facts to [docs/history/README.md](docs/history/README.md).
- Write user documentation in plain language and keep it in step with the interface. The Russian user guide is a translation of the English guide; update both together.
- Use short, direct sentences and imperative instructions. Avoid conversational and marketing language.

## 9. Repository rules

- Work on `main`. Do not rewrite history.
- Use stable file names and typed contracts.
- Regenerate `installer/requirements.lock` only with `installer/lock.py` from `installer/runtime-requirements.in`.
- Follow the existing commit style: `type(scope): summary`, for example `feat(detection): …` or `docs(state): …`.
- Before each commit, review `git diff --cached --stat` and confirm that no file matches `.gitignore` secret patterns or contains document values.
