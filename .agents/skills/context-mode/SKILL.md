---
name: context-mode
description: Search large public inputs and approved aggregates locally. Use automatically for substantial or repeated retrieval in each session. Keep private data and exact checks native.
---

# Context Mode

## Purpose
Retrieve relevant passages without loading the entire source into chat.

## Activate when
Check eligibility at session start, after compaction and when the task changes. Follow project MCP rules.

## Decision rules
Use the configured Docker MCP automatically. Skip it for small tasks, source inspection or uncertain inputs.

## Requirements
1. In Codex `functions.exec`, discover `tools.mcp__context_mode__ctx_index` and `tools.mcp__context_mode__ctx_search`.
2. For reviewed public text or approved prompt aggregates, call `ctx_index({content})` once, then `ctx_search({queries:["timeout","retry"]})`. Replace the terms and reuse the index.
3. For bundled references, skip indexing and call `ctx_search({reference:"regex-2026.11.19",queries:["timeout"]})` directly. Use the exact reference label.

## Prohibited
Never submit private data, paths, secrets, datasets, transcripts or raw logs. Never change approvals or launch a host server.

## Verification
Verify decisive facts against originals. If unavailable or denied, continue with bounded native reads without prompting.
