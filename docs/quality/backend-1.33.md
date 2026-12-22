# Backend reliability checks for 1.33.0

Scope: [D-61](../ARCHITECTURE.md#13-decisions) on synthetic fixtures (E2). Detection rules, recognition models, thresholds and `detection.v34` did not change, and no recognition-quality claim follows from these checks.

## Defects

Each was reproduced on 1.32.0 (`eb30b81`) before the correction. The tests are in [test_backend_reliability.py](../../tests/test_backend_reliability.py) unless named otherwise: 33 of its 46 cases fail on 1.32.0.

| Area | Defect in 1.32.0 |
| --- | --- |
| Cancellation | An analysis cancelled at its last step kept its session for 30 minutes (limit 8). A protection cancelled at its last step kept a restoration record without a copy. |
| Interruption | A process killed while protecting left encrypted values until their term. One killed while it created the Vault made every later start fail. |
| History | A record that expired while the application was closed could never be deleted. One unreadable expired record stopped every start. A retention pass could rename a revoked record. |
| Audit log | A damaged `audit.db` stopped the application instead of restoration only (`SR-20`). Cancelled and unexpected failures were not recorded. |
| Concurrency | A Vault transaction held the lock of every review. A batch view could fail while files changed. A batch without a thread stayed "running". A removed batch did not count as running, so idle shutdown could end it in mid-file. Concurrent dictionary imports lost terms. |
| Window server | An unexpected failure closed the connection without an answer. A result was dropped before it was sent. Eight downloads could hold about 2 GiB. Waking from sleep stopped an open window. |
| Start | A launch while the previous server was closing did nothing. A damaged runtime marker was reported as a Vault failure. `--help` was unreadable. |
| Input | File names with unpaired surrogates failed as `INTERNAL`. Policy values of a wrong type raised an uncoded error. |
| Worker | The AppContainer processor limit was reported as `PARSER_FAILED`, unlike Docker (`test_product.py`). |

One release-signing test depended on the length of the checkout path, because PowerShell wraps its error text. It now ignores line breaks.

## Measurements

Windows 11 workstation, 16 logical processors, Python 3.12, real DPAPI, in-process parser, 1.32.0 and 1.33.0 interleaved, three processes each. An unrelated inference job was running, so only differences larger than its noise are reported.

| Operation | 1.32.0 | 1.33.0 |
| --- | --- | --- |
| Mark a word with 8,000 occurrences everywhere, under the review lock | 4,154–8,583 ms | 26–49 ms |
| Longest wait of another review's preview while 2,400 values are protected (two processes, six runs each) | 202–221 ms | 0.1–0.8 ms |
| Start-up verification of a Vault with 2,400 values, median of 25 | 281–377 ms | 168–197 ms |
| Protect a one-line text, median of 60 | 32–33 ms | 32–40 ms |
| Protect 60 one-line texts on 12 threads | 1,275–1,560 ms | 1,533–1,753 ms |

The last two rows are the cost of the pending entry: one more durable transaction per restorable copy.

## Verification

| Check | Result |
| --- | --- |
| Full suite | 1,189 tests passed with `--require-no-skips`, `-m 'not docker_worker'` and a fresh installation, in four parallel parts. The 14 Docker worker tests are `NOT_VERIFIED` locally: Docker Desktop could not start on this workstation. |
| Installed server | TXT and PPTX protection, download and restoration (TXT byte-identical), cancellation, a batch removed in mid-file (no record left), a batch archive, revocation, deletion, audit chain, self-check, hand-over from a second launch, idle shutdown after 93 s. |
| Installed window | Cancellation, a manual mark, protection, comparison, confirmed restoration (byte-identical) and History in Russian at 1024×768. No console messages. This pass preceded the last backend edit (values of an interrupted protection are purged at once); the suite and the installed server checks were repeated after it. |
| Data compatibility | One data folder with real DPAPI keys opened by 1.32.0, 1.33.0, 1.32.0 and 1.33.0 in turn. Each version restored every earlier copy, and the audit chain stayed valid. |

`NOT_VERIFIED`: physical sleep and power loss (simulated by a clock step and by killing the process), disk exhaustion, and the 100,000-file folder command.
