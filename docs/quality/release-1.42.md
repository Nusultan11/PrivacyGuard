# Integration and stabilization checks for 1.42.0

Windows 11 x64 (10.0.26300), AMD Ryzen 7 5800HS, 2027-01-02, Edge 159.0.4402.78. 1.42.0 joins the [1.41.0 window](window-1.41.md) and the [runtime optimizations](perf-1.40.1.md) of `e8e7c83`. Their merge `8a86786` touched no common source file. Model files, thresholds, datasets and research files did not change. Fixtures are synthetic interaction checks and give no evidence of detection quality.

## Defects found in the combined 1.41.0

The first three were reproduced in Edge on an installed `1a2b61a`. Each has a scenario in [window_states.cjs](../../tools/window_states.cjs) that fails there and passes on 1.42.0.

| Defect | 1.42.0 |
| --- | --- |
| A file from Explorer opened over a review left that review in memory until it expired. After a cancelled check its text also stayed in the hidden page. Eight such reviews used up the session limit | The replaced review is closed at once, also when the new check is cancelled |
| While files were being added, a late answer about the old list replaced the list that Explorer had just handed over | A list that was closed or replaced stays so |
| A draft save from «Test», export, apply or installation could finish after a dictionary change and bring a removed term back | Every save of the draft runs in turn |
| `test_shared_tokenizer_keeps_per_occurrence_offsets_and_distinct_encoders` failed when it met every sixteenth model call, which alone carried run options. The result depended on the order of the tests | Every call has the same form |

The single-record Vault read that batched rendering had replaced was unused and is removed.

## Rule prefilters and detection behavior

- [detection_snapshot.py](../../evaluation/detection_snapshot.py) on the same corpus against `83e521f`, the state before the optimizations: rules alone 39,232 records, byte-identical (SHA-256 `4179e8c4c7a05d1e20a7f7e3fa5831950230e22607a5d92fc26a77f4a49b0203`). With the packaged models on every twentieth text 1,964 records, byte-identical (`f3b0f0d0dd662a642d4d3b6f2a4a3e8f13aa99aa4831657eff204dfdffd6ac66`).
- 17,074 randomly cut and altered texts were run through each of the 116 prefiltered steps with and without its conditions. No prefilter lost a finding. A fixed part of this check is now in `tests/test_performance_regressions.py`.
- `evaluation/provenance.py check`: `PASS`. All 21 model files are unchanged since `83e521f`.

## Full suite

`pytest -ra --require-no-skips` in four independent parts on the code of `866cf6b`, with its installed runtime (AppContainer) and the Docker worker `sha256:c1e8267bb3e44b51891b5c8384d7cb401590ca975a5e69a79bb947d7538f8069`: 1,377 passed, 0 failed, 0 skipped. Three of these tests belong to unfinished research in the working tree and are not committed, so the revision itself has 1,374.

## Installed window

- [check_window.cjs](../../tools/check_window.cjs) on a fresh installation with the real AppContainer worker: the recorded flows in RU light, KK and EN dark at 375 px, then 17 state scenarios at 1280 px. All passed, no script error and no CSP violation.
- Every page and administration tab in three languages, both themes and three widths (1280, 375 and 320 px): 252 axe-core audits. No horizontal overflow, CSP violation or script error. Six audits of the review at 320 and 375 px reported `target-size` for a check box next to a row half hidden by the fixed action bar. Measured at every 8 px of scrolling, neighbouring check boxes are at least 29 px apart and the report follows the scroll position, so the spacing rule of WCAG 2.5.8 is met.
- The same 252 states with forced colours: no horizontal overflow, CSP violation or script error. axe-core reported `color-contrast` on every state, because it reads the page's own colours, which the browser replaces in this mode. Six pages were inspected by eye and were readable. Contrast in this mode has no automated result.
- Selected screenshots were inspected by eye. Edge ran headless with temporary homes and synthetic text, so no desktop content was captured.

## Installation lifecycle

On this workstation, per user, offline wheel folder, `-NoShortcuts -NoLaunch`, a scratch home and the records of [scenario.py](../../tests/lifecycle/scenario.py) (reversible, revoked and irreversible copies, an organization policy, settings). 1.42.0 came from the verified development package.

| Step | Result |
| --- | --- |
| Fresh install of 1.41.0, records created | passed |
| Upgrade to 1.42.0, records of 1.41.0 restored | passed |
| 1.41.0 over 1.42.0 without `-AllowDowngrade` | refused, 1.42.0 unchanged |
| Rollback to 1.41.0 with `-AllowDowngrade`, records restored | passed |
| Forward to 1.42.0, records restored | passed |
| Uninstall with `-KeepData` | program folder removed, data kept |

Shortcuts, Explorer entries, the uninstall registration, removal of the data, the machine scope, a managed policy and a standard employee account are exercised by the hosted [lifecycle workflow](../../.github/workflows/qualify.yml), never on a workstation.

## Performance

Three interleaved runs per arm (`QR-10`, [receipt](perf-1.42.json)): 1.40.1 at `83e521f`, before the optimizations, against 1.42.0 at `866cf6b`. Each arm used its own installation, on the same shared workstation with no other job of this work. Medians, before → after:

| Workload | Analyze | Protect | Restore | Peak RSS | Process CPU |
| --- | ---: | ---: | ---: | ---: | ---: |
| `prose_200` | 38.06 → 37.15 s | 0.58 → 0.53 s | 0.59 → 0.55 s | 1,647 → 1,427 MiB | 229.4 → 219.5 s |
| `csv_5000` | 44.11 → 40.76 s | 4.98 → 4.36 s | 3.36 → 3.17 s | 1,341 → 1,271 MiB | 273.2 → 267.8 s |
| `xlsx_2000_f` | 101.82 → 92.33 s | 4.49 → 4.05 s | 3.58 → 3.49 s | 1,324 → 1,294 MiB | 733.2 → 549.4 s |

Every run of a workload gave the same decisions (`decisions_sha256`) and an exact restoration.

| Folder command, 100 mixed files | Time | Command CPU | Host CPU | Peak memory with workers | Peak handles | Mismatches |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1.40.1, default 12 workers | 37.9 s | 77.2 s | 67.5 % | 2,202 MiB | 909 | 0 |
| 1.42.0, default 6 workers | 37.6 s | 54.1 s | 47.7 % | 1,924 MiB | 790 | 0 |

The generated Office and PDF files carry their creation time, so the digest of the input folder differs between runs. Their text, cell count and sizes are the same. The gains agree with the [earlier record](perf-1.40.1.md), except that the protection of prose gained 9 % here instead of 38 %. The slides, the PDF and the 100,000-file workloads were not measured again.

## Package

Built by `installer/build_release.py` from clean checkouts of `866cf6b92b6dea631f7bcf3eb10be63cffa4f498` (Git tree `66113f69810e1bc4d8e44fe46cf7f5337d6e89c1`): a worktree, a local clone and a fresh clone from GitHub that passed `git fsck --full`. The three unsigned packages are byte-identical. The commits up to this record change documents and research files only, which the package does not contain.

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| `PrivacyGuard-1.42.0-win64.zip` (unsigned) | 592,954,096 | `9e1bf5129896cb2a0bd1775ea68fad85748df69255fe142864dc9a75587ff987` |
| `release-manifest.json` | 15,228 | `d42cabceb38a2746a4e70aabe669040a8640d69a70c0b20fc4c70e414f6ebd73` |

The package signed with a temporary development key passed `verify --allow-dev`. Two Setup builds from it were byte-identical. They contain the temporary public key, so their checksum is not a release identity. The unsigned Setup refused to start the installation (exit 1).

## Not verified

- Screen reader speech, complete WCAG 2.2 AA conformance, physical Windows scaling and a real touch screen.
- Production signature, timestamp, SmartScreen reputation and a real elevation prompt.
- Independent human E1 recognition quality stays `NOT_EVALUATED`. External dispatch stays `BLOCK`.
