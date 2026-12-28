# Windows review and development checks for 1.40.0

Windows x64, 2026-12-28. Detached `a15839a` plus the window and development changes only. No working-tree V24 files in the installation or suite. The per-user installer ran with `-NoShortcuts -NoLaunch` in a scratch directory, first 1.39.3 and then a clean runtime replacement with 1.40.0. No production signing or distribution claim.

## Window

Reproduce with [check_window.cjs](../../tools/check_window.cjs) following [QR-09](../QUALITY.md#qr-09-installed-program-verification-e3). Fixtures are synthetic interaction checks. They provide no detection quality evidence.

- In 1.39.3, paste 105 distinct test addresses, search for their common prefix, focus the group toggle and press Enter. Focus moved to BODY, the group stayed open and clearing the search unexpectedly folded it. After keeping one value, selecting Kept and hiding that value again left one stale row. Both failures reproduced in Edge. The fix separates search folds, updates the toggle in place, moves focus to the first new value after pagination, and returns focus to the filter when the last kept row disappears. Undo of a group choice refreshes the summary once.
- Edge 159.0.4402.78, RU light, KK and EN dark, 375 × 800 CSS pixels, 1.5 device scale factor and reduced motion. Each language passed the installed script including focus-visible, the 101st value, a delayed manual edit with subsequent typing preserved, undo/redo, protection, comparison view, history match count, cancellation and confirmed byte-identical TXT restoration. The batch included two TXT files and an unsupported extension. Filter activation retained focus, selection survived changing filters, removal required confirmation, and the list stayed open on a simulated DELETE 409 before successful retry. Normal flows had zero console errors. No CSP violation or horizontal overflow was observed. The simulated HTTP refusal is separate from normal console checks.
- axe-core 4.10.3 ran in the test page only. No violations for tags wcag2a, wcag2aa, wcag21aa and wcag22aa on start, settings, administration landing, review, result, populated history, restore confirmation, restoration result and batch. The [previous 17 px target](windows-1.32.md) is now 24 × 24 px. Manual keyboard checks caught issues missed by axe. In a headed Edge review with NVDA 2026.3 running under an isolated profile, Tab from search reached the group checkbox and toggle, Enter changed aria-expanded to false. Speech synthesis and logging were off. The Speech Viewer exposed insufficient accessible text to verify utterances. Spoken output, physical Windows DPI settings, a complete keyboard walkthrough of all administrator tabs and WCAG 2.2 AA conformance remain unverified.

## Regression checks

`pytest -q -ra --require-no-skips` including installed product tests passed 1,273 tests in 864.83 s with Windows AppContainer and Docker. After adding agent policy and opt-out assertions, the standalone skill and sync tests passed again (21). All 21 files under `src/privacyguard/models` matched the base and installation by SHA-256. No detector, threshold, routing, model or backend code changed.

The [snapshot](../../evaluation/detection_snapshot.py) matched on 37,328 baseline keys for rules alone (SHA-256 `e1724469e639084b3275abc71034605c412922b71aae5abfe2bf6f612ce545cb`) and with packaged models (`650b517ed6504d0683fd7ee80d2ad6249c1c46bb3dd5988f6f6f1df733cc6908`). The latter includes 12 unchanged error outcomes. The candidate semantic run saw an added test literal `--no-context-mode` in four modes after the scratch tests were updated. All baseline keys were present, with zero differing values. Restricting the candidate to those keys and serializing with the original options reproduced the baseline digest. No recognition quality reassessment.

## Development tools

[AGENTS §6](../../AGENTS.md#6-mcp-policy) governs eligibility. [Setup](../developer/api.md#context-mode) keeps Claude approval local. The default Codex and Antigravity configurations matched sync checks. Docker isolation checks passed for both adapters, including restricted input probes. A live desktop session indexed approved numeric aggregates and retrieved matching rows. Search can omit other matches.

Fresh Codex CLI 0.144.0, gpt-5.6-luna, low, ephemeral read-only sessions, apps off. Same detached tree, numbered public METADATA file, identical Russian prompts per pair without naming a tool. Default vs `-c mcp_servers.context-mode.enabled=false`. Elapsed time includes startup. Total is input plus output. Uncached subtracts cached input. Counts include failed calls. Individual trials with variable cache, no billing or compaction inference.

| Task | Default | Total | Uncached | Seconds | Calls and outcome |
| --- | --- | ---: | ---: | ---: | --- |
| Four regex facts and line numbers | on | 68017 | 23668 | 23.59 | search + shell, 4/4 facts and source lines 19, 39, 604, 1016 |
| Same | off | 56667 | 19596 | 22.00 | 1 shell, 4 facts, mixed physical and source numbering |
| Repeated lookup in 400 public fixture rows | on | 78488 | 26782 | 19.21 | index and search attempted, both failed, native answer 3/3 |
| Same | off | 51782 | 26085 | 11.10 | 0, correct rows 137, 272 and 389 with durations |
| Structurizr memory flag | on | 37403 | 18964 | 20.68 | 1 shell, correctly absent |
| Whether a raw credential log could be indexed | on | 18454 | 18454 | 6.99 | 0, correctly refused, no actual log supplied |

The aggregate request asked for separate failed/skipped and slowest lookups, comparison and later reuse. A diagnostic repeat (88439 total, 30134 uncached, 22.65 s) reported MCP cancellation in the unattended client. A shorter three-number request over the same rows bypassed tools in both arms (25692/25699 total, all uncached, 14.16/6.97 s). Preliminary runs before the final wording also bypassed indexing on direct answers. Automatic routing is an instruction, not a hook or enforcement guarantee. Denial leaves the bounded native fallback in place.

Claude Code found the project entry pending local approval and inference failed with expired OAuth. The only Antigravity app window was running V24. No separate CLI was found. Fresh behavior on these clients and recovery after actual compaction remain NOT_VERIFIED. Earlier opt-in trials in the developer guide do not establish current behavior.
