---
name: privacy-security-engineering
description: Protect user data and PrivacyGuard trust boundaries. Use when a change touches document or value flow, the isolated worker, Vault, keys, history, the window server, logging or errors, temporary files, persistent storage, dependencies, the installer, or anything that could send data off the computer.
---

# Privacy and Security Engineering

## Activate when

- A change moves, stores, parses, logs, or exposes user data, or alters a control in [security-model.md](../../../docs/security-model.md).

## Procedure

1. Threat-model in three lines: asset, boundary crossed (security model §2), attacker (hostile document, local web page, other Windows account, altered package). Check STRIDE per boundary.
2. Minimize data: memory only, expiring (`SR-07`); no copy, cache, temp file, log, or telemetry of content. Any new persisted field needs a reason, encryption under the existing Vault or DPAPI code, and expiry.
3. Treat input as hostile: parse only in a new worker (`SR-02`); validate worker output (`SR-03`); validate every HTTP field with type and bounds (`SR-06`); enforce [resource limits](../../../docs/ARCHITECTURE.md#6-resource-limits).
4. Fail closed: `ProtectionError` with a stable code and no content (`SR-11`). Never fall back to an unisolated parser, plaintext, partial detection, or a weaker check.
5. Cryptography: reuse existing modules; no new primitives or modes; unique nonces; constant-time comparison; keys and values excluded from `repr` and logs.
6. Window: keep token, Host, Origin, and `Sec-Fetch-Site` checks, `no-store`, and strict CSP; no inline script, external resource, or debug route (D-10).
7. Dependencies: add only when reuse is impossible; check maintenance and known vulnerabilities; pin with hashes via `installer/lock.py`; nothing downloads at runtime (`SR-13`).
8. Keep development storage apart from application data (`SR-15`). No secrets in Git.

## Critical failure modes

- Exception text or document content reaching UI, logs, or error codes.
- Broad `except` that continues after a failed check.
- New outbound code path, even unused (`SR-01`, `SR-09`).

## Done when

Every new rejection has a test asserting its code and absence of content; `QR-08` checks pass against real workers.

Sources: OWASP ASVS 5.0; NIST SP 800-218 SSDF (PW.4–PW.8); Microsoft SDL threat modeling (STRIDE); OWASP CSP Cheat Sheet; NIST Privacy Framework (data minimization).
