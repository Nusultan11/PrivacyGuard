# Full-system QA for 1.22.0

Scope: independent exploratory, adversarial and regression testing of 1.21.0 (`40d5346`) on the
maintainer's workstation (Windows 11 Pro 10.0.26300, Office 2021, Edge built-in pane) on
2026-12-15. Fixtures are fictional: Word, Excel, PowerPoint and PDF files written by Office 2021
through COM, generated CSV/TXT variants and hostile containers. The checks are functional (E2 for
unit and in-process tests, E3 for the installed program). They are not recognition-quality evidence
(`QR-02`). Production model files, thresholds and routing are unchanged. A concurrent ML assignment
trained a model on the same CPU, so the timings below are indicative only (`QR-10`).

## Defects found and fixed

| ID | Reproduced on 1.21.0 | Cause | Change | Regression test |
| --- | --- | --- | --- | --- |
| QA-01 | Restoring an unchanged protected DOCX replaced the template text «Шаблон подписи: [ИМЯ-1]» with «Кузнецова Сергея Ивановича»; pasted text ended in «Метки без отметки документа… изменены при редактировании» | An exact file match bound every unmarked label to the record's marked label | The released file binds only labels with its marker; a record keeps its original's label-like texts and never binds them (D-51) | `test_label_like_text_of_the_original_is_never_restored_as_a_value` |
| QA-02 | Labels of a revoked record asked the person to choose a document; an edited copy said the file had no record | Records were looked up by marker among active ones only | Revoked and expired records are found and answer `AUTH_SCOPE_INVALID` | `test_labels_of_a_revoked_or_expired_record_say_that_restoration_ended` |
| QA-03 | Sixteen idle TCP connections from any local process locked the window; after 90 s the idle timer closed the program | `shutdown()` at the 30 s deadline does not wake a blocked `recv` on Windows | Every read and write of a connection waits at most 30 s | `test_window_idle_connections_at_the_limit_are_released` |
| QA-04 | A real Excel workbook with `="Ответственный: "&"Кузнецов Сергей Иванович"` failed with `OUTPUT_UNSUPPORTED` (TXT only, also in batches); «иванов иван (строчными)» lost its bracket | The name model tagged the closing quote, bracket or an opening bracket after a name | Model mentions end before brackets and quotes without their pair; an organization keeps its quotes («АО «КАЗМУНАЙГАЗ»») (`detection.v24`) | `test_decoding_drops_brackets_and_quotes_without_their_pair` |
| QA-05 | «2 500 000 (два миллиона пятьсот тысяч) рублей 00 копеек»: «рублей 00» was hidden and the sum stayed readable | The currency rule matched the currency word before the kopecks | A sum repeated in words before its currency is one value, with its minor units (`detection.v24`) | `test_contract_numbers_terms_and_amounts` (4 cases) |
| QA-06 | «Паспорт РФ 45 10 123456», «паспорт гражданина РФ серия 45 10 № 123456» stayed readable (locked category) | The passport labels allowed no country qualifier | «РФ», «РК», «России», «гражданина Республики Казахстан» may follow the label (`detection.v24`) | `test_contract_numbers_terms_and_amounts` (3 cases), `test_ordinary_numbers_dates_and_percentages_stay_readable` |
| QA-07 | Each protection and restoration unsealed every history record to read its marker: 0.46–0.52 s with 1,043 records (≈1 ms per record with DPAPI) | Markers lived only inside the sealed payload | The random marker is stored beside the payload with an index, filled once on upgrade (0.49 s for 1,043 records); lookups 1.6 ms and 0.7 ms | `test_history_of_1_21_gets_its_markers_once_and_finds_records_without_unsealing` |
| QA-08 | Kazakh dates read «2026 M12 15 18:26» | Edge has no long Kazakh date pattern | Month names in `i18n.js` («2026 ж. 15 желтоқсан, 18:30») | Installed window |
| QA-09 | A file deleted before the Explorer hand-over was reported as an unsupported type; a folder with very many other files was listed in full while the window waited | No distinction of missing paths; no bound on the folder walk | `FILE_UNREADABLE` for missing paths; at most 50,000 folder entries (`BATCH_LIMIT`) | `test_explorer_intake_names_a_missing_file_and_refuses_an_endless_folder` |
| QA-10 | In a window 561–900 px wide a history record's name wrapped into 3–4 lines beside the term | Four columns in one row | The term moves under the name | Installed window |

The literal label of QA-01 also counted as «1 метка не восстановлена»; such text is no longer counted as left.
Each regression test fails on `40d5346` (QA-01, QA-02, QA-03 checked by running them against the baseline worktree).
The full detector snapshot (rules and four encoders, 33,176 checks) changed 28 checks of the earlier corpus, all boundaries
(closing quotes, brackets and «);» left out of model mentions), and the new test strings; the rules-only snapshot of the
earlier corpus is identical.

## Checked without a defect

- Window server, OWASP WSTG style (installed 1.21.0, 70 requests): token absent, wrong, duplicated; Host spoofing, DNS
  rebinding, IPv6, duplicate Host; Origin `null`, foreign, trailing slash; `Sec-Fetch-Site` cross-site, same-site, none;
  static path traversal; PUT, OPTIONS, HEAD, TRACE, PATCH, CONNECT; negative, signed, duplicate and oversized
  `Content-Length`, chunked encoding; duplicate JSON keys, 100,000-deep nesting, `NaN`, unknown fields, lone surrogates;
  NUL, CR/LF and invalid percent-encoding in file names. Every response carried CSP, `nosniff`, `no-store`.
- Formats through the installed AppContainer worker: CSV in CP1251 with semicolons, UTF-8 with BOM, tabs, quoted line
  breaks and a formula-like cell; TXT in UTF-16, LF, CR; Word with split runs, header, footer, comment, hyperlink, table;
  Excel with a hidden sheet, cell note, page header, formulas; PowerPoint with notes and a hidden slide; PDF from Word
  (TXT only, as specified) and with annotation and metadata. Every output scanned in all ZIP parts, PDF text, metadata,
  XMP and annotations: no residual value. Restored files matched the original text except the documented cleared author
  fields and recalculated formula results.
- Hostile input: zip bomb (`RESOURCE_LIMIT`), entity expansion, `../` ZIP entry, truncated ZIP, PDF renamed `.docx`
  (`FORMAT_INVALID`), encrypted PDFs (`PDF_ENCRYPTED`), binary `.txt` (`ENCODING_INVALID`), empty file.
- Organization policy through the API: weakening a locked category, a dropped locked category (still mandatory),
  retention outside 1–365, catastrophic and match-everything patterns, a foreign group, a profile choice the policy
  forbids, keeping or reclassifying a mandatory finding (`REVIEW_LOCKED`), restoration under «никто» (`RESTORE_FORBIDDEN`).
- Data at rest: no value in `audit.db`, `history.db`, the Vault, settings or the draft, in `%TEMP%` or the AppContainer
  profile after these runs.
- Window: paste, review, selection mark with category, Ctrl+Z/Ctrl+Y, protection with comparison, restoration with
  confirmation, settings (English, light theme, Kazakh), history, a 23-file folder hand-over with repeat and unsupported
  files, ZIP export with a content-free report; 375 px without horizontal scroll.
- Upgrade: 1.21.0 data opened by 1.22.0 kept its ten records active and filled their markers.

## Limitations observed

- Records made before 1.22 do not know their original's label-like text: such text still needs the confirmed record.
- Linking gives one number to «Александр Ким» and «Александра Ким» (a genitive and a different person look alike), while
  «Сергей»/«Сергея» spellings of one person stay apart.
- The name model missed «(Сапарова Айгерим)» in brackets (0.62 < 0.70) and found «ИМЯ-1» inside a literal label.
- Opening History still unseals every record to show names (≈0.5 s per 1,000 records).
- Reloading the window (F5) disconnects it by design; the window says so and asks to start PrivacyGuard again.

## Release qualification for 1.22.1

Scope: the verification gaps left by the QA above, the installed lifecycle (ROADMAP 5) and enterprise
deployment (ROADMAP 9), on 2026-12-15 and 16. A concurrent ML assignment released 1.23.0 (`ner-org` v4,
`detection.v25`) on top of these fixes; the hosted checks were repeated on that release. Local runs used the maintainer's workstation (standard account,
Docker Desktop, scratch installs without shortcuts; the maintainer's own installation and data were
not touched). The installed lifecycle and the machine scope ran on disposable, elevated GitHub-hosted
Windows Server 2025 runners ([Qualify lifecycle](../../.github/workflows/qualify.yml),
[`tests/lifecycle/qualify.ps1`](../../tests/lifecycle/qualify.ps1)) with fictional data and a temporary
standard account. Packages and Setup carry development signatures only. These are functional checks
(E2, E3 for installed programs), not recognition-quality evidence.

| ID | Reproduced | Cause | Change | Regression check |
| --- | --- | --- | --- | --- |
| REL-01 | Hosted Verify failed on `main` five times in a row since 1.20.0 | A test expected the Russian report name; the runner's Windows speaks English | The test sets the window language | Hosted Verify green |
| REL-02 | After `-AllowDowngrade` to 1.19.0 the restored release refused the whole Vault («Хранилище PrivacyGuard недоступно») once 1.22 had protected one document | Start-up verification read an authentic projection of a later detection policy as damage | Such projections are skipped at start-up and refused on restoration (`VAULT_RECORD_NEWER`, D-52, 1.22.1). Releases up to 1.22.0 keep the old behaviour | `test_rollback_keeps_the_vault_open_beside_records_of_a_later_version`; installed 1.22.1 refused a simulated later record and restored the 1.19.0 records |
| REL-03 | Every managed policy installation failed (`install.ps1 -PolicyFile`, Setup `--machine --policy`, the window's UAC path) | One icacls call combined `/grant:r` with `/setowner`; icacls refuses it (exit 87) | Two icacls calls | `test_policy_folder_permissions_leave_the_policy_readable_and_use_commands_icacls_accepts`; hosted machine install |
| REL-04 | With REL-03 fixed, employees' PrivacyGuard stopped with `ORG_POLICY_UNAVAILABLE` | `/T` applied the inheritable grants to `policy.json`; a file takes no `(OI)(CI)` entry, so it was left with an empty DACL | The folder gets the protected DACL, its files reset to inherit it | Same test; hosted `show-policy` and employee runs |
| REL-05 | A standard employee could not start a machine-scope PrivacyGuard (`presidio_analyzer` unreadable) | pip builds packages in the administrator's `%TEMP%` and moves them with that folder's permissions | The staged program resets to the program folder's permissions before the isolated environment is granted | Hosted employee runs |
| REL-06 | A failed or incomplete offline component installation showed pip's English error | Windows PowerShell 5.1 turns redirected stderr into a terminating error under `Stop` | pip and the self-check run with `Continue`; Setup also tells an invalid policy from one it could not save | Hosted failed-update step asserts the plain message |
| REL-07 | The batch report test failed once on a slow runner | 400 polls without waiting | Waits 50 ms between polls and asserts the batch finished | Hosted Verify |
| REL-08 | Hosted Verify failed on 1.23.0 (`5b02163`, released concurrently with the new `ner-org` v4) | The production register entry had no artifact licence or attribution notices (QR-14); the register named annotation profiles whose roles were not committed; a test still expected `ner-org` v2 | Licence CC BY-SA 4.0 and the attributions its lineage requires, as for earlier `ner-org` models; the referenced roles committed; the test names v4. Model files and thresholds unchanged | `provenance.py check` PASS; hosted Verify |

REL-03 to REL-05 mean that no release before 1.22.1 could be deployed for the machine with a managed
policy usable by employees. They were found only by running the deployment with a real standard
account, which the earlier assignments lacked (`NOT_VERIFIED`).

### Results

- Local, final source: 1,027 tests passed with `--require-no-skips` (fresh scratch install with
  AppContainer, Docker worker image built from the same tree), including the 13 Docker tests skipped
  in the 1.22.0 QA.
- Hosted Verify: Windows (installed development payload, AppContainer, uninstall with both data
  choices) and Docker (13 tests) passed.
- Per-user lifecycle (hosted): clean offline install of 1.19.0 with shortcuts and Explorer entries;
  fictional records in TXT, CSV, DOCX and pasted text, a revoked record, an irreversible copy, a
  personal policy with a dictionary and a pattern, and window settings; an upgrade killed during package
  installation left 1.19.0 ready; the next setup recovered the transaction while a concurrent setup got
  1618; after the upgrade every record restored (unmarked 1.19 text after confirmation, files found by
  SHA-256), the revoked one answered `AUTH_SCOPE_INVALID`, settings and the personal policy were
  byte-identical and applied; an update with an incomplete offline folder failed with the plain message
  and changed nothing; a repeated install repaired in place; the verified updater refused a tampered
  archive, an untrusted key, the same version and an older version; rollback to 1.19.0 succeeded but
  1.19.0 refused the Vault (REL-02, data intact) and the forward update through the updater restored
  every record; desktop and Start shortcuts, 17 file verbs and 2 folder verbs, the Send To link and the
  uninstall entry pointed at the installed program; the desktop shortcut opened the Edge app window on
  the loopback server; the registered verb command, Send To with two files and
  `Shell.Application.InvokeVerb` handed three entries to the one running program; self-check and
  TXT, CSV, DOCX round trips passed with the program's outbound traffic blocked by Windows Firewall; the
  quiet uninstall string removed program, shortcuts, verbs, Send To, registration and AppContainer
  profile and kept the data byte for byte; a reinstall restored every record; `-RemoveData` removed the
  data folder.
- Machine scope (hosted): 1.19.0 installed for the computer, upgraded to 1.22.1 with a managed policy;
  `detect.ps1` reported `PrivacyGuard 1.22.1 (Machine)` and refused a higher minimum and the user
  scope; common shortcuts, HKLM verbs and a quiet uninstall command with `-KeepData`; no write, delete
  or permission right for Users, Authenticated Users, Everyone or Interactive on the program folder, the
  package, the policy folder and the policy, owned by Administrators. A standard employee: managed policy
  in force, a personal policy ignored, self-check ready, dictionary, pattern and names found, keeping a
  mandatory name refused (`REVIEW_LOCKED`), protection and restoration; creating, changing or deleting
  program files, changing, deleting or adding policy files and writing `HKLM\SOFTWARE\Policies` were
  denied, and the machine uninstall answered 1641. A policy replaced by `install-policy` and by the
  window's UAC helper took effect (restoration «никто» gave `RESTORE_FORBIDDEN`). A policy writable by
  Users and a registry path to a public folder both stopped analysis with `ORG_POLICY_UNTRUSTED`.
  Diagnostics named the policy and held no names, values or account names. The development Setup
  refused `--machine --policy` (unsigned, exit 1) and malformed arguments (exit 2) without change.
  Rollback to 1.19.0 kept the policy trusted; the forward update kept the employee's data usable. The
  quiet uninstall removed program, registration, verbs and common shortcuts and kept the employee's
  data and the managed policy.
- Release package: the unsigned ZIP and manifest and the development Setup rebuilt byte-identically;
  a development signature is refused without `--allow-dev`; the unsigned Setup fails `--verify`.

### Not verified

- Production signing: no publicly trusted code-signing identity, timestamp authority access, production
  Ed25519 key or `signtool` on the workstation. Authenticode trust of the published Setup, its
  installation path (Setup refuses any other signature by design) and SmartScreen or Smart App Control
  behaviour on a downloaded Setup remain `NOT_VERIFIED`.
- Intune or Configuration Manager delivery, a hand click on the Explorer verbs, native drag from
  Explorer and Outlook attachment drag.
- In a scheduled task's batch logon the self-check «Изолированная среда» failed for the employee; the
  same account passed from a desktop session. PrivacyGuard is started from a signed-in desktop; the
  non-interactive case was not investigated further.
