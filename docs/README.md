# PrivacyGuard Documentation Map

Each topic has one authoritative document. Other documents link to it instead of repeating it.

## Documents

| Document | Type | Owns |
| --- | --- | --- |
| [README](../README.md) | User | Product summary, install, first use, limitations |
| [User guide](user/guide.md) ([Russian](user/guide.ru.md)) | User | All user operations, messages, data locations |
| [AGENTS.md](../AGENTS.md) | Normative | Agent process, repository rules, completion criteria |
| [.agents/skills/](../.agents/skills/) | Procedure | Engineering skills for development agents ([AGENTS.md §8](../AGENTS.md#agent-skills)); subordinate to normative documents |
| [security-model.md](security-model.md) | Normative | Security requirements `SR-*`, trust boundaries, residual risks |
| [QUALITY.md](QUALITY.md) | Normative | Status vocabulary, evidence governance, thresholds `QR-*`, release criteria |
| [evaluation/datasets.json](../evaluation/datasets.json) | Normative | Admitted and excluded datasets, licences, hashes |
| [policies.md](policies.md) | Normative | Protection decision rules `PR-*`, review rules |
| [ARCHITECTURE.md](ARCHITECTURE.md) ([C4 DSL](workspace.dsl)) | Descriptive | Components, data flows, storage architecture, interfaces, limits, design decisions, ML architecture (capability map, model contract, ML tasks, data strategy, lifecycle) |
| [STATE.md](STATE.md) | Status | Implementation, verification, open problems, latest backup |
| [ROADMAP.md](ROADMAP.md) | Plan | Remaining work and exit criteria |
| [quality/README.md](quality/README.md) | Evidence | Current recognition quality, load measurements, ML cycle receipts ([quality/ml/](quality/ml/)) |
| [developer/api.md](developer/api.md) | Reference | `Workspace`, lower-level `ingestion`/`vault`, window API, tests, backup, development MCP servers |
| [admin/deployment.md](admin/deployment.md) | Operations | Installer, offline install, data folders, diagnostics, removal, Docker |
| [history/README.md](history/README.md) | Historical | Frozen release history and archived evidence (not normative) |

Normative documents use RFC 2119 keywords (`MUST`, `MUST NOT`, `SHOULD`, `MAY`). Status labels follow [QUALITY.md §1](QUALITY.md#1-status-vocabulary).

## Terminology

| Term | Definition |
| --- | --- |
| Application window | Local web UI rendered in Microsoft Edge (or default browser) from the loopback window server. |
| Window server | `privacyguard.app.server`: `127.0.0.1` HTTP server serving the UI and `/api/*`. |
| Workspace | `privacyguard.protection.Workspace`: product service for analyze, review, protect, verify, restore, history. |
| Trusted process | PrivacyGuard Python process running the window server and Workspace under the user's Windows account. |
| Document worker | Isolated, single-use process (Windows AppContainer or Linux Docker) that extracts or writes one file. |
| Sandbox | Worker configuration: `WindowsSandbox` (AppContainer) or `ParserSandbox` (Docker). |
| DocumentIR | Typed extraction result: elements, structural paths, source coordinates, and coverage report. |
| Coverage | Comparison of required document inventory against processed elements; complete only with zero unsupported items. |
| Finding / Item | A detected span (`Finding`); all occurrences of one category+value in a session (`Item`). |
| Locked category | A category review cannot leave readable ([`PR-09`](policies.md#pr-09-locked-categories)). |
| Label | Replacement text written into a protected copy, e.g. `[ИМЯ-1]`. |
| Vault | Local encrypted SQLite store of original values and projections (`privacyguard.vault`). |
| Output verification | Re-extraction of a written file in a new worker and element-by-element comparison with expected output. |
| Verified text export | Plain TXT built from verified elements only; the only output allowed for incomplete coverage. |
| Real / Synthetic data | Natural human-written, human-annotated, licensed text vs. generated or author-written test fixtures. |
