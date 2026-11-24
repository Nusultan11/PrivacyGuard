# PrivacyGuard Documentation Map

This page lists every maintained document, the topic it owns, and the project terminology. Each topic has exactly one authoritative document. Other documents link to it instead of repeating it.

## Document register

| Document | Type | Audience | Owns |
| --- | --- | --- | --- |
| [README](../README.md) | User | Everyone | Product summary, installation, first use, limitations |
| [User guide](user/guide.md) ([Russian](user/guide.ru.md)) | User | End users | Every user operation, messages, data locations |
| [AGENTS.md](../AGENTS.md) | Process, normative | Development agents, contributors | Agent process, repository rules, completion criteria |
| [security-model.md](security-model.md) | Normative | Engineers, agents | Security requirements `SR-*`, trust boundaries, residual risks |
| [QUALITY.md](QUALITY.md) | Normative | Engineers, agents | Status vocabulary, evidence and data governance, thresholds `QR-*`, release criteria |
| [evaluation/datasets.json](../evaluation/datasets.json) | Normative register | Engineers, agents | Admitted and excluded datasets, licences, hashes |
| [policies.md](policies.md) | Normative | Engineers, agents | Protection decision rules `PR-*`, review rules, computation semantics |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Descriptive | Engineers, agents | Components, data flows, interfaces, limits, failure behavior, design decisions |
| [workspace.dsl](workspace.dsl) | Descriptive | Engineers | C4 model of the current system |
| [STATE.md](STATE.md) | Status | Everyone | Implemented, verified, and unresolved items of the latest version |
| [ROADMAP.md](ROADMAP.md) | Plan | Maintainer, agents | Remaining work and exit criteria |
| [quality/README.md](quality/README.md) | Evidence | Everyone | Current recognition quality and load measurements |
| [developer/api.md](developer/api.md) | Reference | Developers | `Workspace` programming interface, window API, extension procedure, tests, source backup |
| [developer/core-api.md](developer/core-api.md) | Reference | Developers | Lower-level library contracts: Vault, computation, batch, gateway, console |
| [admin/deployment.md](admin/deployment.md) | Operations | Administrators | Installer, offline installation, data locations, diagnostics, removal, Docker profile |
| [agent-integration.md](agent-integration.md) | Runtime integration | Operators of external AI clients | Public plan handoff from Claude Code or Codex to the local console |
| [history/README.md](history/README.md) | Historical | Everyone | Release history and archived evidence. Not normative |

Normative documents use MUST, MUST NOT, SHOULD, and MAY as defined in RFC 2119. Descriptive and status documents state facts and do not create requirements.

## Status vocabulary

Status labels are defined in [QUALITY.md §2](QUALITY.md#2-status-vocabulary). Every document uses those labels with those meanings.

## Terminology

| Term | Definition |
| --- | --- |
| Application window | The local web page shown in a Microsoft Edge app window and served by the window server. |
| Window server | `privacyguard.app.server`: an HTTP server bound to `127.0.0.1` that serves the window and its internal API. |
| Workspace | `privacyguard.protection.Workspace`: the product service that analyzes, reviews, protects, verifies, and restores documents for one Windows user. |
| Trusted process | The PrivacyGuard Python process that runs the window server and the Workspace with the user's Windows rights. Called "Core" in the lower-level library. |
| Document worker | The isolated, single-use process that extracts a document or writes a protected copy. It runs in a Windows AppContainer or a Linux Docker container. |
| Sandbox | The configuration that starts and verifies a document worker: `WindowsSandbox` (AppContainer) or `ParserSandbox` (Docker). |
| DocumentIR | The typed extraction result: document elements, structural paths, source coordinates, and a coverage report. |
| Coverage | The comparison of the required document inventory with the processed elements. Coverage is complete only when no element is unsupported. |
| Finding | A detected span with its category, evidence, validation status, and `requires_mask` flag. |
| Category | A protected data type such as `PERSON` or `KZ_IIN`. The registry is `privacyguard/categories.py`. |
| Locked category | A category that review cannot leave readable. Defined in [policies.md](policies.md#pr-09-locked-categories). |
| Item | All occurrences of one value in one category within a session. |
| Review | The person's decisions before protection: keep a finding readable, confirm it, or add a manual mark. |
| Label | The replacement text written into a protected document, for example `[ИМЯ-1]`. |
| Reversible protection | Protection that stores the original values in the Vault so that labels can be restored. Shown as «Заменить метками». |
| Irreversible protection | Protection that writes labels without storing the original values. Shown as «Удалить безвозвратно». |
| Vault | The local encrypted store of original values and projections (`privacyguard.vault`). |
| History record | The local record that links a protected file to its Vault scope and label map. |
| Restoration | Replacement of labels with original values from the Vault under current authorization. |
| Output verification | Re-extraction of a written file in a new worker and comparison with the expected text of every element. |
| Verified text export | A TXT file built from verified elements only. It is the only output allowed for incompletely covered documents. |
| Profile | A protection policy profile: `strict`, `financial_analysis`, or `basic_pii`. |
| Channel | The destination of a decision: `local` or `external`. |
| Security Gate | The lower-level component that authorizes one exact outbound request (`privacyguard.llm_gate`). |
| Provider worker | The isolated process that exchanges an approved request with a provider. Only the offline mock is enabled. |
| Cloud profile | Any route that sends protected projections or results outside the computer. Status `BLOCK`. |
| Real data | Natural text written by people for purposes other than this project, with human annotation, documented provenance, and a licence that permits the use. |
| Synthetic data | Text generated by programs, templates, or models, or written by the project authors for testing. |
