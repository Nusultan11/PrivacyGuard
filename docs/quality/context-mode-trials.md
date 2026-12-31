# Context Mode trials

Historical evidence. Use [current setup](../developer/api.md#context-mode) for operation.

See [default routing trials](window-1.40.md#development-tools) for 1.40. Earlier trials below used explicit enablement. To reproduce their disabled arm now use `--no-context-mode` or the per-session Codex override.

**Autonomous trials, Windows, 2026-12-28.** Codex CLI 0.144.0, `gpt-5.6-luna`, low effort, `exec --ephemeral --json --sandbox read-only -c features.apps=false`. In a detached `0e943d6` worktree use the current AGENTS.md and image. Write each full numbered value from `build.py` function `references` as UTF-8 `<label>.txt` in the worktree root for both arms. Sync defaults. Vary only `-c mcp_servers.context-mode.enabled=false` or `true`. Fresh sessions used matching Russian requests within each pair, no tool names or search results. Include startup, discovery, verification and final answer. Count input once including its cached subset, plus output including reasoning. No direct compaction events observed in JSONL. Provider cache varied. These counts do not measure billing, quota or compaction frequency.

- Small task asked whether the Structurizr manifest specifies a memory limit. Both correctly reported it absent.
- Detector review asked for best fuzzy match, error count order, timeout unit and scope, and safe concurrent matching. Check BESTMATCH (39 or 592), substitutions/insertions/deletions (604), seconds across the operation (1016), unchanged string (19).
- ML progress logging asked about alternating iteration speeds, non-terminal output, bar cleanup and minimum update interval. Check miniters=1 (424 or 928–929), disable=None (430), leave=False (396–398 or 554/827) and mininterval=0.1 seconds (411). Both reviews required original description line numbers.

| Task | MCP | Runs | Input | Cached | Output | Total | Wall s | Shell / search calls |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| regex | off | 3 | 426562 | 351402 | 3002 | 429564 | 94.7 | 14 / 0 |
| regex | on | 3 | 249932 | 188875 | 1853 | 251785 | 62.2 | 1 / 10 |
| tqdm | off | 3 | 406275 | 365337 | 3006 | 409281 | 93.4 | 14 / 0 |
| tqdm | on | 3 | 303243 | 238649 | 1737 | 304980 | 60.0 | 4 / 5 |
| small | off | 1 | 37004 | 18166 | 111 | 37115 | 8.2 | 1 / 0 |
| small | on | 1 | 37003 | 18166 | 106 | 37109 | 9.7 | 1 / 0 |

The two larger tasks ran in alternating pairs (regex on/off, tqdm off/on, small on/off, regex off/on, tqdm on/off, tqdm off/on, regex on/off). With MCP, all six reviews started with successful reference searches. All 24 facts and line references checked out. Native controls got the facts right, though one omitted the literal timeout keyword and two shell commands exited 1 before recovery. Counts include failed calls. No raw transcripts were retained. Small tasks stayed native.

Across those six pairs, total tokens fell 33.6% (838845 to 556765), elapsed time fell from 188.1 to 122.2 seconds. One tqdm run with four follow-up shell reads cost 161381 vs 125258 tokens. Uncached input plus output **increased** 5.8% (122106 to 129241). This is evidence for two specific documentation workloads only. No measured benefit for small lookups or private logs.

**Antigravity autonomous trials, Windows, 2026-12-28.** Antigravity App `44.9.1` (`hub-2.43.1`), `gemini-4-hydrogen-tiered-high` (`flash`), fresh conversations created via local `ConversationService` and deleted after collecting aggregate telemetry from `transcript.jsonl` (`input_tokens` = uncached input, `cache_read_tokens` = cached input, `output_tokens` = output). Both arms used identical Russian prompts (same four `regex` and `tqdm` facts/lines and `small` Structurizr check as above) with local numbered copies in `.tmp-cm-eval/`, varying only `.agents/mcp_config.json` via `sync_mcp.py --client antigravity` (off vs `--enable context-mode`). Alternating order: `regex` on/off, `tqdm` off/on, `small` on/off, `regex` off/on, `tqdm` on/off, `regex` on/off, `tqdm` off/on.

| Task | MCP | Runs | Input (total) | Cached | Uncached | Output | Total | Wall s | Shell / read calls |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| regex | off | 3 | 308799 | 201382 | 107417 | 12127 | 320926 | 85.5 | 7 / 9 |
| regex | on | 3 | 284956 | 196395 | 88561 | 10454 | 295410 | 76.4 | 0 / 15 |
| tqdm | off | 3 | 418191 | 296815 | 121376 | 13020 | 431211 | 94.6 | 7 / 14 |
| tqdm | on | 3 | 541822 | 428565 | 113257 | 12948 | 554770 | 100.8 | 0 / 23 |
| small | off | 1 | 34893 | 14895 | 19998 | 457 | 35350 | 8.2 | 0 / 1 |
| small | on | 1 | 34866 | 14908 | 19958 | 395 | 35261 | 8.2 | 0 / 1 |

All 14 runs answered accurately (all 24 facts and exact line numbers verified across the 6 `regex`/`tqdm` pairs; both `small` runs correctly reported `--memory` absent and stayed native with 1 `read_file` and 0 MCP calls). With MCP enabled, all 6 `regex`/`tqdm` runs autonomously invoked `call_mcp_tool` on `context-mode` with 0 shell calls (vs 14 shell calls when disabled). Across those 6 pairs, uncached input plus output fell 11.3% (253940 to 225220; `regex` total tokens fell 8.0% and wall time fell 10.6%), while combined total tokens including cached re-reads increased 13.0% (752137 to 850180) because `tqdm` made 23 follow-up `read_file` verification calls across extra turns. No billing, quota or compaction claims are made from these counts. Separate live Antigravity checks verified `ctx_index` + `ctx_search` on session text (`L42 WARNING failed=test_example exit=1 score=0.012345`), `-32602` rejection on `password=forbiddenprobe`, immediate deactivation via the then-default Antigravity sync, and `./tools/context-mode/search.ps1 -Client antigravity` on 200 joined Git commits (15650 to 109 B, 6065 ms), `v20-qualification-audit.json` (3509 to 1114 B, 1288 ms) and 21 standalone pytest results (644 to 178 B, 3654 ms) with exit code 0 and 0 orphan containers afterwards.

**Failure analysis.** Earlier pilots with the helper or generic discovery instructions often selected shell reads, and one gave the wrong miniters setting. The Windows shell could not open the Docker engine pipe. Direct stdio connected, but the filter dropped search metadata and a non-interactive search was cancelled. Marking only search read-only and closed-world, then naming the deferred function in AGENTS.md, enabled autonomous selection. No changes to approvals or sandbox. Smoke checks covered both client adapters, isolation, rejection, missing image (125), warning/error preservation and cleanup. Claude Code 2.1.337 connected but both the instruction check and real task failed before inference with `OAuth session expired and could not be refreshed`. Its rule inheritance, routing and token consumption are NOT_VERIFIED. No Desktop reload test.

**Agent trials, 2026-12-28.** Codex CLI 0.144.0, `gpt-5.6-luna`, low effort, ephemeral read-only sessions on detached `232fab7`. The task asked for four documented regex behaviors with line numbers. Use the public description from the pinned `regex` 2026.11.19 METADATA starting at Introduction, numbered from 1, omitting URLs and path examples while preserving line numbers. No task prompt named the tool.

| Three runs per configuration | Input (cached subset) | Output | Successful automatic searches |
| --- | ---: | ---: | ---: |
| Native control without routing instruction | 226709 (156916) | 2142 | 0 |
| With routing instruction and helper | 246827 (173946) | 2504 | 0 |

Both earlier groups used native commands. Totals include repeated prompt context. The difference measures run variability and routing overhead together. A separate four-topic overview with the document size specified triggered the helper automatically, but Docker access was denied and native search completed the task. One earlier attempt received HTTP 429 without usage.

**Controlled retrieval only.** One paired Codex run with the same model and effort, no tool calls by the model and zero cached tokens. Full numbered paragraphs used 32467 input + 210 output tokens. Supplying Context Mode results for `timeout`, `concurrent`, `BESTMATCH` and `fuzzy_counts` used 18622 + 193. Both answers identified the four facts and cited lines 1016, 19, 39 and 604. The 13862-token reduction (42.4%) excludes query selection and retrieval by an agent. Contiguous input had omitted line 604 in an earlier search. No quota or compaction conclusions.

**Output volume only.** Windows, detached `1f7cd05`, three alternating trials per method, median wall ms including producer and startup, stdout bytes. Each case used one shell invocation. Exact filtering selected the known row locally. Context Mode added one container and three protocol requests (initialize, index, search). No model calls.

| Projection and query | Full B / ms | Exact B / ms | Context Mode B / ms |
| --- | ---: | ---: | ---: |
| Git, 2 records | 125 / 82 | 58 / 115 | 157 / 1467 |
| Git, 200 records | 12052 / 6622 | 58 / 6073 | 828 / 7482 |
| 18 standalone tests | 330 / 1398 | 18 / 1413 | 48 / 2384 |

Git used `git log --format=%ct --shortstat -N`, joining each timestamp and counts on one line, searching for `1798440755`. Tests used §6 standalone files with `-v`, projecting only ordinal, outcome and progress, searching for `case17`. All producers exited 0 and target values survived. An earlier unjoined 505-record trial returned only the timestamp (43 of 31192 bytes), losing the counts. Keep records together and check the original. Prefer direct filtering for known fields.
