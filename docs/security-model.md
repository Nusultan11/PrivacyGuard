# PrivacyGuard Security Model

Type: normative. This document owns the security requirements `SR-*`. Implementation is described in [ARCHITECTURE.md](ARCHITECTURE.md). Verification status is recorded in [STATE.md](STATE.md). On conflict with any document other than [AGENTS.md](../AGENTS.md), this document wins.

Each requirement states where it applies, the required and prohibited behavior, the expected outcome, the failure response, and the tests that exercise it. A failure response MUST stop the affected action. It MUST NOT degrade to a less protected mode.

## 1. Assets and assumptions

**Protected assets:** source documents and pasted text; extracted elements; detected values; Vault mappings and projections; history records and label maps; restored output; exact computation results; cryptographic keys; the window launch token.

Labeled output is still sensitive. Structure, repetition, and volume can identify a person or an organization.

**Trusted:** the Windows host and operating system; the user's Windows account; the trusted process; pinned dependencies; for the Docker profile, the Docker Engine and the images pinned by immutable ID.

**Untrusted:** document content, including table headers and metadata; every byte returned by a document worker; files and text submitted for restoration; provider responses; agent plans.

**Residual risks (outside the protection boundary):**

- Malware running in the same Windows account can read the trusted process memory and use the user's DPAPI keys.
- An operating-system administrator, memory dumps, the pagefile, VM snapshots, and storage remanence (SSD, backups) are controlled by the host owner.
- A user can copy or forward a released result.
- The Edge profile of the application window stores navigation history for `127.0.0.1`. It does not store response content.
- The installer and `Установить PrivacyGuard.cmd` are not code-signed.

## 2. Trust boundaries

| Boundary | Permitted crossing | Requirements |
| --- | --- | --- |
| Application window → window server | Window commands, the user's file or text, results | `SR-06` |
| Trusted process → document worker | One document and one instruction over anonymous pipes or stdio | `SR-02` |
| Document worker → trusted process | One extraction result or one written copy, both untrusted | `SR-03`, `SR-04` |
| Trusted process → disk | Encrypted Vault, sealed history | `SR-07`, `SR-14` |
| Person → policy | Keep, confirm, or add ranges | `SR-10`, [`PR-08`](policies.md#pr-08-human-review) |
| Trusted process → network | None. The provider route is closed | `SR-01`, `SR-09` |
| Installer → internet | Pinned Python, pip, and locked packages | `SR-13` |
| External AI client → operator console | A public plan of two fields | `SR-15` |

## 3. Requirements

### SR-01 Local processing

- **Applies to:** every operation on documents, pasted text, detected values, labels, and restored output.
- **Required:** analysis, review, protection, verification, restoration, and history MUST run on the local computer.
- **Prohibited:** the application MUST NOT send user data to any network destination. The window and the Workspace have no outbound interface.
- **Outcome:** no user data leaves the computer.
- **Failure response:** not applicable; no code path exists. Any change that adds one is governed by `SR-09`.
- **Exercised by:** `test_appcontainer_denies_network_files_and_processes`, `test_window_api_requires_token_host_and_origin`.

### SR-02 Isolated document worker

- **Applies to:** every extraction and every write of a document, including output verification and restoration.
- **Required:**
  - Each operation MUST run in a new, single-use document worker: a Windows AppContainer with zero capabilities inside a Job Object, or a Linux Docker container.
  - The worker MUST have no network access (including loopback and DNS), no access to user files, no ability to create processes, and bounded memory, CPU time, and wall time. Limits are listed in [ARCHITECTURE.md §7](ARCHITECTURE.md#7-resource-limits).
  - The trusted process MUST verify the isolation of the started worker before writing the first input byte. The worker MUST verify its own isolation before it signals readiness.
  - The AppContainer worker MUST run from the program folder, on which its SID has read and execute rights only.
- **Prohibited:** parsing or writing document bytes in the trusted process; falling back to an unisolated parser; reusing a worker for a second document.
- **Outcome:** a malicious document can affect only a contained, short-lived process.
- **Failure response:** `SANDBOX_UNAVAILABLE`, `PARSER_FAILED`, or `PARSER_TIMEOUT`. No document data is processed further.
- **Exercised by:** `test_appcontainer_denies_network_files_and_processes`, `test_appcontainer_full_protection`, Docker tests in `tests/test_documents.py`.

### SR-03 Untrusted worker output

- **Applies to:** every response of a document worker.
- **Required:** the trusted process MUST decode the response against the strict DocumentIR schema and its size limit. Non-finite numbers, unknown fields, inconsistent coordinates, and oversized responses MUST be rejected.
- **Prohibited:** forwarding worker exception text; trusting worker-assigned identifiers or permissions.
- **Outcome:** only well-formed, bounded data enters detection.
- **Failure response:** `RESPONSE_INVALID`.
- **Exercised by:** `tests/test_documents.py`.

### SR-04 Output verification

- **Applies to:** every file returned in its original format by protection or restoration.
- **Required:**
  - The written bytes MUST be extracted again in a new worker and MUST have complete coverage.
  - The set of element paths MUST equal the expected set, except author fields that were cleared.
  - Each element text MUST equal the expected text. A value kind MAY change only from number to text where a number was replaced.
  - For PDF, no new page may appear, document metadata MUST be removed except the MuPDF producer string, and no replaced fragment MAY remain in the page text unless the same text is expected elsewhere on that page.
- **Prohibited:** returning written bytes that were not verified.
- **Outcome:** the released file contains exactly the reviewed protection.
- **Failure response:** `OUTPUT_UNVERIFIED`. The file is not returned. For reversible protection, the Vault scope created for that file is deleted.
- **Exercised by:** `test_writer_tampering_is_caught`, `test_pdf_redaction_removes_text_and_is_final`, `test_docx_keeps_markup_and_clears_author`.

### SR-05 Coverage gating

- **Applies to:** documents whose coverage is incomplete (for example images, scans, formulas, embedded objects, unknown package parts, PDF annotations or forms), and findings in elements the writer cannot modify.
- **Required:**
  - The user MUST be told that the document was not checked completely and which kinds of parts were not read.
  - Only a verified text export of the processed elements MAY be produced.
  - Reversible protection MUST be disabled for such a document.
- **Prohibited:** writing the document in its original format; tokenizing it in the Vault; any external dispatch.
- **Outcome:** no unchecked part reaches a released file.
- **Failure response:** protection silently switches to the verified text export for incomplete coverage. `OUTPUT_UNSUPPORTED` when a finding lies in an element the writer cannot change; the user can save the verified text instead.
- **Exercised by:** `test_incomplete_document_gives_only_checked_text`, `test_writer_refuses_unknown_paths_and_unsupported_nodes`.

### SR-06 Window server

- **Applies to:** the window server and every request to it.
- **Required:**
  - The server MUST bind to `127.0.0.1` only, on a random port by default.
  - `Host` MUST be `127.0.0.1:<port>` or `localhost:<port>`. `Origin`, when present, MUST be the same origin.
  - Every `/api/*` request MUST carry `X-PrivacyGuard-Token` equal to the 256-bit per-launch token, compared in constant time. The token MUST reach the window only in the URL fragment.
  - Mutating requests MUST have `Sec-Fetch-Site` absent or `same-origin`.
  - Responses MUST carry `Cache-Control: no-store`, a Content Security Policy without inline scripts or external sources, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, and same-origin opener and resource policies.
  - The server MUST NOT log requests and MUST NOT return exception text.
- **Prohibited:** binding to another interface; accepting the token in a query string; loading external resources in the window.
- **Outcome:** only the window opened by this launch can operate the Workspace.
- **Failure response:** `401` or `403` with code `FORBIDDEN`; unexpected exceptions return `INTERNAL`.
- **Exercised by:** `test_window_api_requires_token_host_and_origin`, `test_window_api_full_flow`.

### SR-07 Data at rest

- **Applies to:** all persistent state.
- **Required:**
  - Documents, extracted text, and results MUST stay in memory. Sessions MUST expire after 30 minutes without use; prepared downloads after 15 minutes.
  - The Vault MUST encrypt values, projections, permissions, and metadata with AES-256-GCM under keys protected by the user's DPAPI.
  - History records MUST store the file name, options, and label map under DPAPI. They MAY store the SHA-256 of the released file and timestamps in clear.
- **Prohibited:** writing documents, protected copies, or restored copies to disk from the application (files reach disk only through the user's save action); any plaintext fallback after a key or integrity error.
- **Outcome:** the data folder contains no readable document values.
- **Failure response:** `VAULT_UNAVAILABLE`, `KEY_UNAVAILABLE`, or `VAULT_INTEGRITY`; the operation stops.
- **Exercised by:** `test_vault_files_hold_no_plain_values`, `tests/test_vault.py`.

### SR-08 Restoration

- **Applies to:** restoration of a file or of labeled text.
- **Required:**
  - Restoration MUST use a history record of the same Windows account and its Vault scope, with current rights and an unexpired term (365 days).
  - All labels of one request MUST be resolved in one Vault transaction. Labels unknown to the record MUST remain unchanged.
  - A restored file MUST have complete coverage on input and MUST pass `SR-04` on output.
  - The window MUST ask the user for confirmation before it shows original values.
  - In the lower-level library, an unknown, foreign, forged, truncated, revoked, or expired reference MUST block the whole restoration.
- **Prohibited:** turning arbitrary user text into a Vault reference; restoring after the record was deleted or expired; restoring PDF files.
- **Outcome:** original values return only to their owner, exactly as stored.
- **Failure response:** `RESTORE_NOT_FOUND`, `RESTORE_NO_LABELS`, `RESTORE_PDF`, `COVERAGE_INCOMPLETE`, `AUTH_SCOPE_INVALID`, or `KEY_UNAVAILABLE`.
- **Exercised by:** `test_text_protect_and_restore_round_trip`, `test_forget_makes_restore_impossible`, `tests/test_vault.py`.

### SR-09 External communication

- **Applies to:** any route that could carry protected projections, results, or document-derived data outside the computer, including the lower-level LLM Gateway and native AI clients.
- **Required (current state):**
  - The cloud profile MUST remain `BLOCK`. The HTTPS route registry MUST stay empty, and the Core MUST return `ROUTE_UNQUALIFIED` before it reads a document or opens the Vault.
  - Only the offline mock provider worker MAY run. It MUST run in a single-use Docker container with network `none` and no Core data mounted.
- **Required (any outbound request, including the mock):**
  - The Security Gate MUST issue a one-time HMAC permit bound to the exact request bytes, route and image, document version and epoch, stored projection, policy, job, and round. The permit MUST expire within 15 seconds and MUST be checked against live permissions immediately before dispatch.
  - A durable reservation MUST be committed before the first byte is written. A transport failure after the reservation MUST produce `DELIVERY_UNKNOWN` and MUST NOT be retried automatically.
  - The request MUST contain only approved literals, masks, and numbered references. The response MUST be strict bounded JSON and MUST be validated before any restoration.
- **Conditions to open a real route (all MUST hold):** [`QR-06`](QUALITY.md#qr-06-external-profile-qualification) passed; a measured quality report for the permitted formats; an approved provider profile with confirmed authentication and retention terms; a qualified operating-system egress restriction for the trusted process; proof that the provider worker cannot reach Core data; a reproducible security run on the mock provider without violations; packet-level verification of the exact outbound bytes on synthetic data, including alternative DNS or IP attempts, redirects, TLS name mismatch, timeout, and failure after acceptance; qualification of the exact image, platform, and configuration. A critical check lost to a timeout or an unavailable dependency counts as not passed. Any change to these items requires new qualification.
- **Prohibited:** populating `src/privacyguard/_provider_routes.py` before the conditions hold; giving Claude Code, Codex, or any other native AI client a projection, a result, or an interface to the Core.
- **Outcome:** no protected data leaves the computer until the route is qualified.
- **Failure response:** `ROUTE_UNQUALIFIED`, `POLICY_BLOCKED`, or `BLOCKED` job state; no permit is issued.
- **Exercised by:** `tests/test_llm_gateway.py`, `tests/test_stage9_acceptance.py`.

### SR-10 Review boundaries

- **Applies to:** every review decision.
- **Required:** review MUST follow [`PR-08`](policies.md#pr-08-human-review). Locked categories ([`PR-09`](policies.md#pr-09-locked-categories)) MUST stay protected. A reviewed range MUST match exactly one finding range or be a non-overlapping added range.
- **Prohibited:** using review to reveal a locked value, to widen a range, or to tokenize an incompletely covered document.
- **Failure response:** `REVIEW_LOCKED`, `REVIEW_INVALID`, `REVIEW_OVERLAP`, or `REVIEW_BLOCKED`.
- **Exercised by:** `test_review_keep_add_and_locked`.

### SR-11 Errors and diagnostics

- **Applies to:** error responses, logs, history listings, object representations, and self-checks.
- **Required:** errors MUST carry a stable code without document content. The `repr` of objects holding values, keys, or projections MUST exclude them. SQLite and key-store exception text MUST NOT reach the caller. The self-check MUST use built-in sample text only.
- **Prohibited:** logging request bodies, document values, file paths of user documents, or environment variables; sending telemetry.
- **Failure response:** an unexpected exception produces `INTERNAL` with a generic message.
- **Exercised by:** `test_rejected_inputs_have_plain_codes`, `tests/test_vault.py`.

### SR-12 Detection fails closed

- **Applies to:** every detection run.
- **Required:** a regular-expression timeout (2 seconds per rule pass), a missing recognizer, or a recognizer failure MUST block the analysis of the segment, as defined in [`PR-07`](policies.md#pr-07-detection-failure).
- **Prohibited:** returning a partial detection result as complete.
- **Failure response:** `DETECTION_TIMEOUT` or another detection code; the document is not offered for protection.
- **Exercised by:** `tests/test_detection.py`.

### SR-13 Supply chain

- **Applies to:** installation, updates, and worker images.
- **Required:**
  - The installer MUST download only the pinned Python embeddable package and pip, verified by SHA-256 values embedded in `installer/install.ps1`, and the packages of `installer/requirements.lock` with `--require-hashes --only-binary=:all: --no-deps`.
  - The installer MUST run the self-check before it replaces an existing installation, and MUST keep the existing installation when the self-check fails.
  - Docker base images MUST be pinned by digest. The trusted process MUST start workers only by immutable image ID.
- **Prohibited:** building packages from source during installation; installing unpinned packages.
- **Failure response:** installation stops with a plain-language message; the previous installation stays in place.

### SR-14 Keys and deletion

- **Applies to:** Vault keys, scopes, and history records.
- **Required:**
  - Encryption, indexing, and authority keys MUST be independent. Each DPAPI envelope MUST be bound to the Vault ID and key version.
  - Deleting a history record MUST tombstone its scope in the live authority database immediately; later purging removes the ciphertext.
  - Expired scopes MUST be purged when the Workspace starts.
  - Key rotation MUST be atomic: either the previous version stays fully usable or the new version is fully committed.
  - Restoring a data-only Vault snapshot MUST honor deletions and expiry recorded in the live authority database.
- **Failure response:** `KEY_UNAVAILABLE` or `VAULT_INTEGRITY`; no plaintext fallback.
- **Exercised by:** `test_forget_makes_restore_impossible`, `tests/test_vault.py`.

### SR-15 External agent plans

- **Applies to:** plans produced by Claude Code, Codex, or any other AI client for the operator console.
- **Required:**
  - A plan MUST be treated as untrusted JSON of at most 256 bytes with exactly the fields `schema` and `operation`, and `operation` from the closed set `summary`, `sum`.
  - The operator MUST confirm the operation with a one-time code in a hidden-input console before the document or the Vault is opened.
  - Each confirmed run MUST receive a fresh scope and separate permits. Sum operands MUST come only from a local operator file.
- **Prohibited:** accepting references, parameters, identifiers, paths, or permissions from a plan; returning job status or results to the AI client.
- **Failure response:** `AGENT_PLAN_INVALID`; nothing is opened.
- **Exercised by:** `tests/test_agent_plan.py`.

### SR-16 Scoped authorization

- **Applies to:** lower-level Vault, computation, gateway, and batch operations.
- **Required:**
  - Every Vault read, computation, release, and permit MUST check the current scope rights, authorization epoch, document version, and expiry inside the same transaction as the operation.
  - The rights `TOKENIZE`, `RESTORE`, `COMPUTE`, and `EGRESS` MUST be independent.
  - Missing and foreign identifiers MUST produce the same external response.
- **Failure response:** `AUTH_SCOPE_INVALID`.
- **Exercised by:** `tests/test_vault.py`, `tests/test_computation.py`, `tests/test_llm_gateway.py`.

## 4. Threat scenarios

| Scenario | Required behavior | Requirements |
| --- | --- | --- |
| Malicious or expensive document | Worker stops at its limits; the trusted process accepts no partial coverage as complete | `SR-02`, `SR-03`, `SR-05` |
| Sensitive data in a header, comment, hidden sheet, formula, or metadata | Element is processed or reported as unsupported; unsupported parts block original-format output | `SR-05` |
| Tampered or truncated written file | Re-extraction mismatch; file withheld | `SR-04` |
| Another local web page or process calls the window API | Rejected without the launch token, Host, and Origin | `SR-06` |
| Unknown, foreign, forged, or revoked label or reference | Not restored; lower-level library blocks the whole request | `SR-08`, `SR-16` |
| Review tries to reveal an identifier | Rejected | `SR-10` |
| Recognizer timeout or failure | Analysis blocked | `SR-12` |
| Provider response contains a raw value or forbidden structure | Rejected before restoration and display | `SR-09` |
| Replay of a permit or resend after an uncertain delivery | Rejected; delivery recorded as unknown | `SR-09` |
| Agent plan with extra fields or references | Rejected before any document access | `SR-15` |
| Lost or corrupted key, database, or ciphertext | Operation stops without plaintext fallback | `SR-07`, `SR-14` |
| Compromised download of a dependency | Hash mismatch stops installation | `SR-13` |
