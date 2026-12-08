---
name: privacy-security-engineering
description: Protect user data, privacy guarantees, and PrivacyGuard trust boundaries. Use when a change touches document or value flow, pseudonymization, labels, restoration rights, retention or revocation, organization policies or corporate dictionaries, the audit log, Explorer intake, the isolated worker, Vault, keys, history, the window server, logging or errors, temporary files, persistent storage, dependencies, the installer, or anything that could send data off the computer.
---

# Privacy and Security Engineering

## Purpose
No change weakens a guarantee of [security-model.md](../../../docs/security-model.md) or leaks content through any channel.

## Activate when
- A change moves, stores, parses, logs, transforms, or exposes user data, or alters a control in the security model.

## Decision rules
1. Threat-model in three lines: asset, boundary crossed (security model §2), attacker (hostile document, local web page, other Windows account, altered package).
2. Name the guarantee correctly: labels with a Vault scope are pseudonymization; labels without a scope are masking. Neither is anonymization; never claim "anonymous".
3. Check every channel: values, metadata (author, PDF info), hidden parts, comments, file names, labels that reveal type or count.
4. Same value, same label within a scope; foreign, forged, revoked, or expired labels never restore (`QR-08`, `SR-14`).
5. Keep content in memory only, with expiry (`SR-07`).
6. Cryptography: reuse existing modules and DPAPI; no new primitive or mode; unique nonces; constant-time comparison; secrets excluded from `repr` and logs.
7. A dependency only when reuse is impossible; check maintenance and advisories; nothing downloads at run time (`SR-13`).

## Requirements
- Worker output validated (`SR-03`); defences against decompression bombs, entity expansion, path traversal.
- Window server: token, Host, Origin, `Sec-Fetch-Site`, `no-store`, CSP, no debug route (`SR-06`).
- Organization policy only strengthens and fails closed (`SR-18`); restoration rights and lifecycle live in `Workspace` (`SR-19`); audit entries hold no content (`SR-20`); dictionaries leave the draft only as digests.
- Persistent storage holds public data only (`SR-15`); research runtimes receive only approved source, model artifacts and pinned public releases (`SR-16`, `QR-15`). Raw research documents, sheets, responses and private releases stay outside Git and MCP; committed receipts hold aggregates only (`QR-04`). Never expose user documents, confidential product data, Vault contents, keys, or results to any external model, runtime, or MCP server. Exchange Colab files through the PrivacyGuard subtree without a general Drive mount.

## Prohibited
- Document content in UI errors, logs, codes, or exceptions (`SR-11`).
- A broad `except` that continues after a failed check; a fallback to an unisolated parser, plaintext, partial detection, or a weaker check.
- Any outbound code path, even unused (`SR-01`, `SR-09`).

## Verification
- Test each control against the real mechanism (`QR-08`); every rejection asserts its code and that no content leaked.
- Isolation and Vault changes: Docker and AppContainer suites without skips.
