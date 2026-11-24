# External AI Clients: Public Plan Handoff

Type: runtime integration instructions for operators who use Claude Code or Codex next to PrivacyGuard. Development agents working on this repository follow [AGENTS.md](../AGENTS.md) instead. The security requirement for this interface is [`SR-15`](security-model.md#sr-15-external-agent-plans); the external route is closed under [`SR-09`](security-model.md#sr-09-external-communication).

## Model

The AI client writes a public plan of two fields. The operator confirms one operation in a separate PrivacyGuard Windows console, selects the document there, and sees the result there. PrivacyGuard passes a bounded projection to the isolated offline mock through the Security Gate. The source document, the Vault, the operand table, job records, and console output stay inside the trusted boundary.

| Mode | Availability |
| --- | --- |
| Public plan `summary` or `sum` | Available through the shipped skill for Claude Code and Codex. Only the public intent and a fixed JSON object are used in the AI session |
| Processing and delivery to the operator | Local Windows trusted process with Linux Docker workers without network for the parser and the mock |
| Projection or result sent to Claude Code, Codex, or over HTTPS | `BLOCK` |
| AI client in a remote environment | `BLOCK` for protected work. The public plan itself needs no connection to PrivacyGuard |

## Install the skill

Prepare a **public** project for the AI client in a separate environment that has no access to source documents, the Vault, the Docker socket, a clipboard with protected data, or PrivacyGuard history. The working directory and tool settings alone do not provide this separation. Use a separate operator session for protected material. Running both under one account in an environment reachable by the AI client is not qualified.

Copy the shipped [SKILL.md](../src/privacyguard/skills/privacyguard-local/SKILL.md) into the public project:

| Client | File location | Explicit call |
| --- | --- | --- |
| Claude Code | `.claude/skills/privacyguard-local/SKILL.md` | `/privacyguard-local` |
| Codex | `.agents/skills/privacyguard-local/SKILL.md` | `$privacyguard-local` |

The file is also in the wheel. `privacyguard-agent skill` prints it; `privacyguard-agent plan summary` and `privacyguard-agent plan sum` print the public JSON for manual checking. The skill needs no shell access and no MCP registration.

## Run an operation in the local console

Prepare a private Vault directory and Docker images as described in [core-api.md](developer/core-api.md#operator-console). `$pgParser` and `$pgMock` below hold the immutable IDs of the trusted parser and mock images. The example `input.csv` has a header and two data rows with operands in column 2.

Install the locked dependencies and the package into a new Python 3.12 environment on Windows x64:

```powershell
python -m pip install --require-hashes --only-binary=:all: -r .\installer\requirements.lock
```

```powershell
python -m pip install --no-deps .\privacyguard_ai-1.0.0-py3-none-any.whl
```

For offline installation add `--no-index --find-links <wheel folder>` to both commands.

```powershell
privacyguard-chat .\input.csv --format csv --first-row-header --vault .\vault --parser-image $pgParser --provider-image $pgMock --agent-plan
```

Paste only the JSON plan into the hidden input. Check the displayed operation and type the shown one-time code in the local console. For `summary`, the mock returns a summary of available fields or references; the factual quality of such a summary from a real model is `NOT_EVALUATED`. `--restore` adds the right to substitute original values locally.

For `sum`, save the operator schema in a local file `sum.json`. Point each path to an exact physical position in a supported table ([admissible operands](developer/core-api.md#secure-computation)). `unit` is `scalar` or a three-letter currency code from the trusted schema.

```json
{"paths":[["table","row.2","cell.2"],["table","row.3","cell.2"]],"unit":"scalar"}
```

```powershell
privacyguard-chat .\input.csv --format csv --first-row-header --vault .\vault --parser-image $pgParser --provider-image $pgMock --agent-plan --sum-table .\sum.json --restore
```

The exact sum is printed as a separate JSON object with a decimal string `value` and `unit`, after the response and current rights are verified. The plan selects only the operation. An unknown field, a repeated key, an extra parameter, an unknown version, or an unconfirmed action is rejected before the Vault or the document is opened. A sum requires the local schema and `--restore`.

## Boundary

The HTTPS route registry is empty. Claude Code and Codex have their own channels for model calls, tools, history, and telemetry that do not pass through the PrivacyGuard Security Gate. PrivacyGuard therefore gives them no interface to the trusted process and no projections. Opening such a route requires qualification of the specific client, account, authentication, provider retention terms, disabled alternative channels, trusted-process isolation, and exact outbound bytes. API retention settings do not transfer to subscription or hosted use. No document, including synthetic documents, has been sent to a provider.
