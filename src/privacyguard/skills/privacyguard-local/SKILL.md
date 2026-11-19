---
name: privacyguard-local
description: Draft a public PrivacyGuard operation plan for a separate local operator console. Use when asked for a PrivacyGuard summary or exact local sum.
---

# PrivacyGuard local plan

Return exactly one of these JSON objects for the operator to paste into the
trusted PrivacyGuard console. The intent must come from a public request.

- Summary: `{"schema":"privacyguard.local-plan.v1","operation":"summary"}`
- Exact local sum: `{"schema":"privacyguard.local-plan.v1","operation":"sum"}`

The operator supplies the document, optional sum operands, and release
authorization in the separate console. Ask the operator to complete those
steps there. Keep document names, paths, attachments, protected values,
Vault credentials, and console output out of this conversation and its tools.
The cloud session receives no job status or result from PrivacyGuard.
