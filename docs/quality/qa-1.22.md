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
