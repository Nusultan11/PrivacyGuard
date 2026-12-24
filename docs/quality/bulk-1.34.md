# Folder export checks for 1.34.0

Scope: [D-62](../ARCHITECTURE.md#13-decisions), roadmap item 10, on synthetic fixtures (E2) and load inputs (E4). Detection rules, recognition models, thresholds and `detection.v34` did not change, and no recognition-quality claim follows from these checks.

## Defects

Each was reproduced on 1.33.0 (`5c4f0c1`) before the correction. The tests are in [test_folder_export.py](../../tests/test_folder_export.py).

| Area | Defect in 1.33.0 |
| --- | --- |
| Source protection | Folders and files "pinned" during reading could still be renamed, replaced or written: Windows ignores the sharing mode of a handle that asks for attributes only. |
| Repeats | A repeat saved before its failed or unreadable original made the whole job fail as `VAULT_INTEGRITY` for good. A repeat of an original that was never saved failed for ever once that original was gone. |
| Failure scope | An unexpected exception in one document ended the job at that file on every attempt. |
| Sources | A verified copy whose source was deleted later was reported as failed. A file added later blocked the resume. One link anywhere in the tree blocked the job. Unsupported files were never mentioned. |
| Storage | On a full disk every remaining file was still processed and failed. A full journal raised an uncoded error. |
| Memory | Documents in flight were limited by count only: up to 24 files of 64 MiB. |
| Organization policy | The policy file was parsed up to three times per document: 1.16–2.42 s per parse with 50,000 terms. |
| Workers | A process killed at the moment it created a worker left that worker suspended for ever, with about 2 MB of memory: it joined its Job only after its creation. Now it is created inside the Job. This also affected the window. The test is in [test_product.py](../../tests/test_product.py). |
| Updates | An application update made every unfinished job unusable, even with the same detection rules. |
| Command | Output in a console without Kazakh or Russian letters ended the command. No count of pending files and one text for unrelated causes. Opening the window during a job did nothing. A pause waited for all documents in work. A document whose format could not be written got no verified text. |

## Scale and recovery

Synthetic TXT and CSV files, all distinct, in the installed AppContainer worker, 12 workers. The process is killed at each stop, the same command resumes, and a last run rechecks everything. Then every copy is compared with its source: number, number of lines, and no address left.

Host: AMD Ryzen, 16 logical processors, 16 GB, Windows 11. The command ran at below-normal priority because a training job was using the same workstation, so the numbers are a lower bound and vary with that job.

**1,000 files, 1.34.0 (`f9ab5dd`, before the worker correction) and 1.33.0 in turn** ([receipt](bulk-1000-1.34.0.json)):

| Run | Saved after a kill at 8 | Files/s | Peak memory of the command | Recheck of 1,000 copies |
| --- | --- | --- | --- | --- |
| 1.34.0, first | 991 in 264.3 s | 3.75 | 1,566 MiB | 5.1 s |
| 1.33.0, first | 991 in 301.2 s | 3.29 | 2,126 MiB | 6.3 s |
| 1.34.0, second | 992 in 285.5 s | 3.47 | 1,566 MiB | 8.0 s |
| 1.33.0, second | 990 in 531.7 s, 1 failed | 1.86 | 2,176 MiB | not run |

The second run of 1.33.0 met a stall of the computer: one hundred files took 125 s and one small document exceeded the time limit of its worker. It is not a comparison of versions. No speed-up is claimed from two pairs; about nine tenths of the time is spent in the three single-use workers of each document. These receipts report no worker left after a kill, but that check missed workers created at the moment of the kill. One was found by hand after the second run of 1.34.0, which led to the worker correction above. The later runs use a corrected check.

**Repeated kills.** 240 files with 6 workers on the installed 1.34.0 with the worker correction: 25 kills during start-up in one job, and in another 10 kills at random moments of the work, each resumed by the same command. Both jobs ended with 240 correct copies, no fragment and no worker left. The second job saved 32, 46, 85, 91, 109, 145, 163, 187, 196 and 221 copies by its ten kills, so no finished work was repeated or lost.

**100,000 files, installed 1.34.0 with the worker correction** ([receipt](bulk-100000-1.34.0.json)): 80,000 TXT and 20,000 CSV files, 42.9 MB, one job.

| Run of the same command | Already saved, rechecked | Saved | Time | Peak memory of the command |
| --- | --- | --- | --- | --- |
| First start, killed after 8 files | — | 8 | 314.6 s, of which 313.5 s to the first file (snapshot of all files) | 1,566 MiB |
| Killed at 30,000 | 8 | 29,992 | 8,236.9 s | 1,967 MiB |
| Ended by a power-off of the computer | 30,000 in 814 s | 18,024 | about 1.9 h by file times | not recorded |
| Killed at 60,000 | 48,025 in about 5 min | 11,975 | 3,059.8 s | 1,976 MiB |
| Completed, exit 0 | 60,000 in 516 s | 40,000 | 9,652.8 s | 2,010 MiB |
| Recheck, exit 0 | 100,000 | 0 | 726.5 s | 215 MiB |

All 100,000 copies are correct: 0 mismatches, 0 failed files, no fragment and no worker left after any kill. The job took about 8 hours of running time. New files were saved at 3.7 files/s before the power-off and 4.4 files/s after it, when the computer was less busy. Speed and memory did not depend on the number of finished files: in the last run each 5,000 files took between 1,123 and 1,160 s, and private memory of the command moved between 1.2 and 2.1 GB at 6,000, 50,000 and 75,000 files alike. The data folder had 113 MB at the end.

**Power-off.** On 2026-12-22 at about 17:57 the workstation went off in the middle of this job, without a stop error and not from sleep (Kernel-Power 41, bugcheck 0, no power button). The cause is unknown. It was not planned, and it is the only such case. Before the job was resumed on 2026-12-24, after further restarts, a separate read-only check compared the disk with the journal: the journal passed its integrity check, all 48,024 published copies had the SHA-256 of their receipts and the right content, and one receipt had only its `.partial` fragment. The repeated command rechecked the 48,024 copies, published that fragment without processing its document again, and continued. The harness itself was also ended, so `load_bulk.py` got `--resume`, which first compares the source files with the recorded digest.

## Verification

| Check | Result |
| --- | --- |
| Full suite | 1,233 tests passed on `559b97b` with `--require-no-skips`, `-m 'not docker_worker'` and a fresh installation. The 14 Docker worker tests are `NOT_VERIFIED` locally: the Docker daemon was not running. |
| Recheck on 1.38.0 | The folder and worker code did not change after 1.34.0. On 2026-12-24 `b6133d5` with the `--resume` harness and a fresh installation of 1.38.0 passed 1,238 tests under the same options. The installed command was killed at 30, 90 and 150 of 240 files and ended with 240 correct copies, no fragment and no worker left. |
| Interruption | A process ended at six points of the pipeline (snapshot, analysis, sealed receipt, partial fragment, complete fragment, published copy) resumes to the same result. The installed command is killed and resumed with all six formats. |
| Storage | Low space, a full journal and a damaged journal, simulated. Hosted [Qualify lifecycle](https://github.com/Nusultan11/PrivacyGuard/actions/runs/51012431167) on `dc50c20` ran [`folder_storage`](../../tests/lifecycle/scenario.py) on a 900 MB volume that another file filled in mid-job (4,096 and 0 bytes left). With the 256 MiB reserve the job of 24 files paused after 4 copies and 1 failure. Without it, writes themselves failed and the job paused after 16 failures. After space was freed the same command completed both jobs: 4 copies rechecked, 20 saved, all correct. |
| Installed window | Before the worker correction: protection with comparison, a list of three files with repeats, History and an empty console in Russian. Opening PrivacyGuard during a folder job names the reason and exits with 1. |

`NOT_VERIFIED`: physical sleep, a dedicated host, and 100,000 files that include Office and PDF documents. Power loss is verified by the one case above, not by a repeated test.
