---
name: privacy-security-engineering
description: Protect user data, privacy guarantees, and PrivacyGuard trust boundaries. Use when a change touches document or value flow, pseudonymization, labels, restoration, retention, the isolated worker, Vault, keys, history, the window server, logging or errors, temporary files, persistent storage, dependencies, the installer, or anything that could send data off the computer.
---

# Privacy and Security Engineering

## Activate when

- A change moves, stores, parses, logs, transforms, or exposes user data, or alters a control in [security-model.md](../../../docs/security-model.md).

## Privacy

1. Name the guarantee correctly: labels with a Vault scope are reversible pseudonymization; redaction without a scope is irreversible masking. Neither is anonymization: quasi-identifiers and context remain. Never claim "anonymous".
2. Consider every channel: values, metadata (author, PDF info), hidden parts, comments, file names, labels that reveal type or count. Clear or report each one.
3. Same value, same label within a scope (`QR-08`); foreign, forged, revoked, or expired labels never restore. Restoration only with scope rights and confirmation (`SR-08`, `SR-14`).
4. Minimize: memory only, expiring (`SR-07`); retention fixed (365 days); deletion tombstones first. No copy, cache, temp file, log, or telemetry of content.

## Security

5. Threat-model in three lines: asset, boundary crossed (security model §2), attacker (hostile document, local web page, other Windows account, altered package).
6. Hostile input: parse only in a new worker (`SR-02`); validate worker output (`SR-03`); validate every HTTP field with type and bounds (`SR-06`); enforce limits against decompression bombs, XML entity expansion, and path traversal.
7. Fail closed: `ProtectionError` with a stable code and no content (`SR-11`). Never fall back to an unisolated parser, plaintext, partial detection, or a weaker check.
8. Cryptography: reuse existing modules and DPAPI; no new primitive or mode; unique nonces; constant-time comparison; secrets excluded from `repr` and logs.
9. Window: token, Host, Origin, `Sec-Fetch-Site`, `no-store`, CSP `'self'`; no debug route (D-10).
10. Dependencies: only when reuse is impossible; check maintenance and advisories; hash-pin via `installer/lock.py`; nothing downloads at runtime (`SR-13`).
11. Development storage holds public data only (`SR-15`). No secrets in Git.

## Critical failure modes

- Document content in UI errors, logs, codes, or exceptions.
- Broad `except` that continues after a failed check.
- Any outbound code path, even unused (`SR-01`, `SR-09`).

## Done when

Each new rejection has a test asserting its code and no leaked content; `QR-08` checks pass against real workers.

Sources: NIST SP 800-188 and NISTIR 8053 (de-identification); ISO/IEC 20889; NIST Privacy Framework 1.0; OWASP ASVS 5.0, XXE and File Upload Cheat Sheets; CWE-22, CWE-209, CWE-400, CWE-409, CWE-611; NIST SP 800-218 SSDF; Microsoft SDL threat modeling; RK Law No. 94-V "On Personal Data and Their Protection".
