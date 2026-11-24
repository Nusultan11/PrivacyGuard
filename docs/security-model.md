# PrivacyGuard Security Model

Type: normative. Owns security requirements `SR-*`. On conflict with any document other than [AGENTS.md](../AGENTS.md), this document wins. A failure response MUST stop the affected action and MUST NOT degrade to a less protected mode.

## 1. Assets, trust, and residual risks

- **Protected assets:** source documents and pasted text; extracted elements; detected values; Vault mappings and projections; history records and label maps; restored output; cryptographic keys; the window launch token. Labeled output remains sensitive.
- **Trusted:** Windows host and OS; the user's Windows account; the trusted process; pinned dependencies; for Docker, the Docker Engine and locally built parser image pinned by immutable ID.
- **Untrusted:** document content (including headers and metadata); every byte returned by a document worker; files and text submitted for restoration.
- **Residual risks (outside boundary):** malware in the same Windows account (can read memory and DPAPI keys); OS administrators, memory dumps, pagefile, VM snapshots, storage remanence; user forwarding of released files; Edge local navigation history for `127.0.0.1` (no response bodies); unsigned installer and `.cmd` launcher.

## 2. Trust boundaries

| Boundary | Permitted crossing | Requirements |
| --- | --- | --- |
| Application window → window server | UI commands, user file/text, results | `SR-06` |
| Trusted process → document worker | One document and one instruction over pipes/stdio | `SR-02` |
| Document worker → trusted process | One untrusted extraction or written copy | `SR-03`, `SR-04` |
| Trusted process → disk | Encrypted Vault, DPAPI-sealed history | `SR-07`, `SR-14` |
| Trusted process → persistent storage (optional) | Verified datasets, source archives, encrypted Vault data snapshots, sealed history snapshots (no keys, no `authority.db`) | `SR-07`, `SR-14`, `SR-15` |
| Person → policy | Keep, confirm, or add ranges | `SR-10`, [`PR-08`](policies.md#pr-08-human-review) |
| Trusted process → network | None (outbound route closed) | `SR-01`, `SR-09` |
| Installer → internet | Pinned Python, pip, and hash-locked packages | `SR-13` |

## 3. Requirements

### SR-01 Local processing
Analysis, review, protection, verification, restoration, and history MUST run strictly on the local computer. No outbound network code path for user data MAY exist in the application or Workspace.

### SR-02 Isolated document worker
Every document extraction and write (including verification and restoration) MUST run in a new, single-use worker: a Windows AppContainer (zero capabilities, Job Object limits, read+execute only on the program folder) or a Linux Docker container (`--network none`, read-only rootfs, non-root `65534:65534`, dropped capabilities, seccomp). The worker MUST have no network, no user-file access, no process creation, and bounded memory/CPU/wall time ([ARCHITECTURE.md §6](ARCHITECTURE.md#6-resource-limits)). Both sides MUST verify isolation before input is sent. Never parse/write in the trusted process or fall back to an unisolated parser. Failure: `SANDBOX_UNAVAILABLE`, `PARSER_FAILED`, or `PARSER_TIMEOUT`.

### SR-03 Untrusted worker output
The trusted process MUST strictly validate worker responses against the DocumentIR schema and size limits, rejecting non-finite numbers, unknown fields, inconsistent coordinates, and oversized payloads. Worker exceptions MUST NOT be forwarded. Failure: `RESPONSE_INVALID`.

### SR-04 Output verification
Every file returned in its original format (protection or restoration) MUST be re-extracted in a new worker with complete coverage. Element paths, texts, and value kinds MUST match expected output (except cleared author fields, and number→text where a number was replaced). For PDF: no new pages, metadata removed (except MuPDF producer), and no replaced fragment remaining on the page unless expected elsewhere on that page. Failure: `OUTPUT_UNVERIFIED`; file withheld and any new Vault scope deleted.

### SR-05 Coverage gating
Documents with incomplete coverage (images, scans, formulas, embedded objects, unknown parts, PDF forms/annotations) MUST inform the user, disable reversible protection, and produce only a verified TXT export. Original-format output and Vault tokenization are prohibited. Findings in unwritable elements fail with `OUTPUT_UNSUPPORTED` (TXT export offered).

### SR-06 Window server
The server MUST bind `127.0.0.1` only (random port by default), enforce `Host` and same-origin `Origin`, require a constant-time-compared 256-bit per-launch `X-PrivacyGuard-Token` header on all `/api/*` routes (delivered to the window only via URL fragment), enforce `Sec-Fetch-Site` on mutations, send `Cache-Control: no-store`, strict CSP (`default-src 'none'`), `nosniff`, `no-referrer`, and COOP/CORP `same-origin`, and never log requests or return exception text. Failure: `401`/`403` `FORBIDDEN` or `INTERNAL`.

### SR-07 Data at rest
Documents, extracted text, and outputs MUST stay in memory (30 min session idle expiry; 15 min download expiry) and reach disk only via user save. The Vault MUST encrypt values, projections, permissions, and metadata with AES-256-GCM under DPAPI-protected keys. History records MUST seal names, options, and label maps under DPAPI (file SHA-256 and timestamps may be clear). No plaintext fallback on key/integrity errors. Failure: `VAULT_UNAVAILABLE`, `KEY_UNAVAILABLE`, `VAULT_INTEGRITY`.

### SR-08 Restoration
Restoration MUST use a history record and Vault scope of the same Windows account with active `RESTORE` rights and an unexpired term (365 days), resolving all labels in one Vault transaction. Unknown labels remain unchanged in Workspace; the lower-level Vault blocks the whole request on any invalid, foreign, forged, revoked, or expired reference. File restoration requires complete coverage on input and `SR-04` on output; PDF restoration is forbidden (`RESTORE_PDF`). The UI MUST confirm before displaying restored values.

### SR-09 External communication
External/cloud dispatch MUST remain `BLOCK` (no outbound client or route exists in the codebase). Opening any external route requires ALL of: [`QR-06`](QUALITY.md#qr-06-external-profile-qualification) `PASS`, measured format quality report, approved provider retention/auth profile, qualified OS-level egress restriction, packet-level verification on synthetic data, and maintainer approval.

### SR-10 Review boundaries
Review MUST follow [`PR-08`](policies.md#pr-08-human-review) and keep locked categories ([`PR-09`](policies.md#pr-09-locked-categories)) protected. Reviewed ranges MUST match an existing finding or be non-overlapping added ranges. Failure: `REVIEW_LOCKED`, `REVIEW_INVALID`, `REVIEW_OVERLAP`, `REVIEW_BLOCKED`.

### SR-11 Errors and diagnostics
Errors MUST carry stable codes without document content. `repr` of objects holding values, keys, or projections MUST exclude secrets. SQLite and key-store exception text MUST NOT leak. Self-checks MUST use built-in sample text only. No telemetry or secret logging.

### SR-12 Detection fails closed
A regex timeout (2 s per rule pass), missing recognizer, or recognizer failure MUST block the segment ([`PR-07`](policies.md#pr-07-detection-failure)). Partial detection results MUST NOT be returned as complete.

### SR-13 Supply chain
`installer/install.ps1` MUST download only pinned Python and pip verified by embedded SHA-256 hashes, and install `installer/requirements.lock` with `--require-hashes --only-binary=:all: --no-deps`. It MUST run `privacyguard.doctor` before replacing an existing installation and keep the previous version on failure. Docker base images MUST be pinned by digest and started by immutable image ID.

### SR-14 Keys, authorization, and deletion
Encryption, index, and authority keys MUST be independent, with DPAPI envelopes bound to Vault ID and key version. Every Vault operation MUST verify scope rights (`TOKENIZE`, `RESTORE`), epoch, document version, and expiry in the same transaction; missing and foreign IDs return the same error (`AUTH_SCOPE_INVALID`). Deleting a history record MUST tombstone its scope immediately; expired scopes MUST be purged at Workspace start. Key rotation MUST be atomic. Restoring a data-only Vault snapshot MUST honor live authority tombstones and expiry.

### SR-15 Persistent cloud storage (optional)
Persistent cloud storage (such as a synced Google Drive folder) MUST be strictly opt-in and MUST NOT be required for local end-user operation. Live SQLite databases MUST NOT be opened directly on synced cloud folders. Cryptographic keys (`*.dpapi`, `*.key`, `*.pem`), environment secrets (`.env*`), and `authority.db` MUST NEVER be written or synchronized to cloud storage. Every cloud write MUST be staged atomically with `fsync`, free-space checks, and post-write SHA-256 verification; failures MUST NOT report success or delete local source copies. Restoring a Vault/history snapshot from cloud storage MUST verify snapshot SHA-256 digests and live `vault_id`, validate ciphertext against live local `authority.db` and keys, purge tombstoned/expired records, and strip deleted, revoked, or expired entries from restored `history.db`. Persistent storage MUST NOT open any external LLM or third-party processing route (`SR-01`, `SR-09`).
