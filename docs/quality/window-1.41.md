# Window journeys and state checks for 1.41.0

Windows 11 x64, 2027-01-01, Edge 159.0.4402.78. Branch `improve/frontend` from `83e521f`. Window files, their checks, version and documents changed. No backend, detection, model or research file changed. Fresh per-user scratch installs of 1.40.1 and 1.41.0 with `-NoShortcuts -NoLaunch`. Fixtures are synthetic interaction checks and give no evidence of detection quality.

## Defects of 1.40.1

Reproduced in Edge on the installed 1.40.1 before the change. Each one has a scenario in [window_states.cjs](../../tools/window_states.cjs).

| Defect | 1.41.0 |
| --- | --- |
| An analysis that answered after the person went to Help opened its document over Help | The result is released and the page stays |
| A protected copy that was never downloaded or copied was dropped by any navigation without a question | A question first, unless the copy stays in a file list |
| After a mark was removed and restored, undo could not reach the first step | Earlier steps follow the restored mark |
| Ctrl+Z did nothing while a check box had the focus | Works outside text fields. The focus stays on the same value |
| One edit of a loaded long document drew it again with its first pages only (4,501 → 4,000 elements) | Only the touched elements are drawn again |
| Next and previous wrapped around within the loaded part (73 of 100 marks) | The next page is loaded first |
| A failed load of the document left «Загружаем документ…» for good | The error and «Загрузить ещё раз» |
| The notice about a lost connection stayed after the connection came back. One lost poll ended a job | The notice goes with the next answer. Ten lost polls in a row are tolerated |
| An open file list had no way back from the start page | «К списку файлов» with its progress |
| A file dropped outside a drop zone could replace the window | Accepted on pages that take files, refused elsewhere |
| Deleting two of three dictionary terms in a row left two | Changes are saved one after another and taken back if a save fails |

From reading the code, not reproduced on 1.40.1: unsaved policy fields lost without a question, restored text shown after the page was left, and several files dropped on Restore. The scenarios cover them.

Review of the pull request found one defect of the new redraw: a mark in the document properties, which are listed after the last paragraph, did not appear in a fully loaded document. It is fixed and has a scenario that uses a real DOCX.

## Window checks of the installed 1.41.0

[check_window.cjs](../../tools/check_window.cjs) against the real loopback backend and AppContainer worker:

- RU light, KK and EN dark at 375 × 800: every flow of the [1.40 checks](window-1.40.md#window). All passed.
- 15 state scenarios at 1280 × 860. All passed, no script error.
- axe-core (`wcag2a`, `wcag2aa`, `wcag21aa`, `wcag22aa`): no violation on the audited pages and on the state each scenario ends in. No CSP violation, no horizontal overflow.

Further checks on the source tree with the installed runtime:

- Reflow at 320 × 640 (WCAG 1.4.10) in three languages over every page and administration tab. 1.41.0 first failed here: the sections were 6 px (KK) and 19 px (RU) too wide. Fixed, now no overflow. RU ran with forced colours. Screenshots were inspected by eye.
- The accessibility tree of Edge along text entry, review, undo, next mark, protection, the leave question, restoration, file list and lost connection: no unnamed control, the focus on a named element at every step, and live regions that announce the change. This found the focus lost after undo and two needless announcements, now fixed.

## Response in a long document

20,000 elements in ten preview pages, 5,000 findings, mocked backend, headless Edge, one run per row on a workstation in use. Time from the event to the next frame, median / worst of 9. The source tree of 1.41.0 was measured.

| Action | Table 1.40.1 | Table 1.41.0 | Text 1.40.1 | Text 1.41.0 |
| --- | ---: | ---: | ---: | ---: |
| Toggle one value | 28 / 31 ms | 9 / 12 ms | 27 / 92 ms | 28 / 72 ms |
| Toggle a category | 81 / 87 ms | 56 / 85 ms | 70 / 81 ms | 80 / 85 ms |
| Filter the list | 11 / 14 ms | 12 / 18 ms | 10 / 11 ms | 10 / 17 ms |
| Scroll | 33 / 46 ms | 11 / 11 ms | 13 / 16 ms | 13 / 27 ms |
| Next mark | 24 / 48 ms | 14 / 55 ms | 61 / 83 ms | 63 / 71 ms |
| Hide one more value | 230 ms, 2,000 elements left | 191 ms, 20,000 left | 809 ms, 2,000 left | 344 ms, 20,000 left |

Text responds as before, tables faster. A first version that kept the whole table in one painted area was three to five times slower than 1.40.1 on toggles. It was replaced by parts that are not painted off screen.

## Regression checks

The full suite ran in six independent parts, three of them repeated on the final tree: 1,354 passed, 14 skipped, 0 failed. All 14 skips need the Docker worker (`PRIVACYGUARD_TEST_IMAGE`). `tests/test_product.py` used the final 1.41.0 installation (107 passed, 1 skipped). Three signing tests failed while an installer of this work held the setup mutex. They passed alone (6 of 6). `--require-no-skips` was not met on this workstation.

`tests/test_window_static.py` adds the job handler: lost polls, refusal of a second job, cancellation before the job has a name, and release of a document that arrives after it. The installed package matches the source tree except `storage.py`, which the installer leaves out.

## Not verified

- **Screen reader speech.** NVDA 2026.3 was started with an isolated silent profile, but the workstation was in use and the Edge window did not get the foreground, so NVDA never read PrivacyGuard. The attempt was stopped and its log deleted. The accessibility tree above is not a substitute. Spoken output remains `NOT_VERIFIED`.
- Complete WCAG 2.2 AA conformance, physical Windows scaling, a real touch screen, and a real lost process at a person's desk.
- Linux worker tests on this workstation: the Docker daemon was not running.
