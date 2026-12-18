# PrivacyGuard

PrivacyGuard is a Windows program (it opens as a window in Microsoft Edge and works without the internet) that removes personal and confidential data from documents before you send them. It finds names, phone numbers, e-mail addresses, Kazakhstan IIN and BIN numbers, passport and ID numbers, bank accounts, and card numbers. It replaces them with labels such as `[ИМЯ-1]` or `[ТЕЛЕФОН-2]` and saves a protected copy of the file. You can bring the original data back on the same computer.

PrivacyGuard processes documents locally. Review the copy before sharing it. Recognition can miss sensitive data, and protection with restoration is pseudonymization.

**Distribution status.** This is a development candidate. Production publisher trust, SmartScreen behavior, independent document leakage measurements and managed rollout remain open. See [verification records](docs/STATE.md). The window accepts up to 300 files and 256 MiB per batch. An [experimental folder command](docs/admin/deployment.md#resumable-folder-export) saves masked copies one at a time and can resume. Its 100,000-file admission limit has no full-scale performance qualification.

**На русском:** [руководство пользователя](docs/user/guide.ru.md). **Қазақша:** [нұсқаулық](docs/user/guide.kk.md). The program window speaks Kazakh, Russian and English.

## Why you need it

Before you send a contract to a contractor, a customer table to a colleague, or a text to an AI chat, you should remove people's data from it. Doing this by hand is slow, and it is easy to miss something. PrivacyGuard finds and hides such data quickly, shows you what will be hidden, and lets you correct the result.

## What it supports

| Item | Details |
| --- | --- |
| Files | Word (DOCX), Excel (XLSX, including formulas), PowerPoint (PPTX: slides, tables, notes, comments, hidden slides), PDF with a text layer and simple graphics (tables, lines, fills), CSV, TXT, and pasted text. Up to 16 MB |
| Languages of documents | Kazakh, Russian, English, and a mix of them |
| Data | Names, phone numbers, e-mail, addresses, organizations, IIN, BIN, document numbers, court case and complaint numbers after their label, Russian INN, OGRN, BIK and 20-digit accounts, SNILS, IBAN, card numbers, crypto wallets, IP addresses, amounts and contract terms |
| Computer | Windows 10 or 11 (64-bit), 800 MB of free disk space. No administrator rights needed for a personal installation |
| Organizations | Protection policy with department profiles (HR, finance, legal, procurement, IT, management), mandatory categories, company dictionaries and patterns, restoration rights and retention; whole folders at once; Explorer and Send To; content-free operations log; unattended installation for Intune and Configuration Manager |

## Install

1. When a qualified release is available, download `PrivacyGuard-Setup.exe` from [GitHub Releases](https://github.com/Nusultan11/PrivacyGuard/releases). See [STATE](docs/STATE.md) for current availability.
2. Verify the publisher in **Properties → Digital Signatures**, then open Setup.
3. Wait for «PrivacyGuard установлен» (PrivacyGuard is installed). Installation needs the internet.

A **PrivacyGuard** shortcut appears on the desktop, and the program opens by itself. The installer checks every downloaded component against a fixed checksum.

## Protect your first document

1. Open PrivacyGuard with the desktop shortcut.
2. Drag a document into the window or click **«Выбрать файл»** (Choose file). To check text, press Ctrl+V in the window or click «Вставить текст» (Paste text).
3. Look through the document. Yellow marks show what will be hidden. The list on the right shows what was found, by type, marked the same way, and how many fragments will be hidden.
4. To keep something readable, click its highlight or untick it in the list; it gets a dashed outline. Document numbers, IIN, BIN, INN, OGRN, accounts, and cards are always hidden.
5. If the program missed something or marked too much, select exactly that text with the mouse and click **«Скрыть здесь»** (Hide here) or **«Скрыть везде»** (Hide everywhere). Ctrl+Z undoes a change.
6. Choose **«С возвратом»** (Reversible — you can bring the data back later on this computer) or **«Без возврата»** (Irreversible).
7. Click **«Защитить»** (Protect). Compare «Было» (Before) and «Стало» (After), then click **«Скачать»** (Download). A copy marked «защищено» (protected) goes to your downloads folder. Your original file does not change.

## Many documents, Explorer and Office

Drop several files or a folder on the window, or right-click documents in File Explorer and choose «PrivacyGuard: защитить» (protect). Each file is protected separately and verified; download them as one ZIP with the same folders and a report without values. For Outlook messages and Word passages, paste the text with Ctrl+V and click «Копировать защищённый текст» (Copy protected text) after protection.

## For organizations

Administrators author one policy in «Настройки» (Settings) → «Управление» (Manage): department profiles, categories that must always be hidden, company names, projects and internal codes, who may restore and for how long. The deployable file carries dictionary terms only as fingerprints; installed for all users, employees cannot weaken it. The operations log records what was done, never what documents contained. See the [administrator guide](docs/admin/deployment.md#enterprise-deployment-intune-configuration-manager).

## Bring the original data back

Open **«Восстановить»** (Restore) at the top of the window and drop the protected file there. You can also paste text that contains labels, for example a reply someone sent you about the protected document, and pick the document it belongs to. Restoring works only on the computer and in the Windows account where the document was protected. Restoring is not available for PDF, because the hidden text is cut out of the file.

## Is my data safe

- Documents are processed only on your computer. Each file is opened in an isolated Windows environment that has no access to the internet, to your folders, or to starting other programs.
- The program window talks only to this computer and is protected by a one-time key.
- Documents and results stay only in memory: an open document is discarded after 30 minutes without any action in the window, a finished file after 15 minutes. Local storage includes the encrypted Vault, sealed history, settings, content-free audit records and folder export receipts. Windows protects restore keys for your account. Files you explicitly save persist until you delete them.
- Every finished file is opened again and compared with the expected result. If the check fails, you do not get the file.
- You can revoke or delete restore keys in **«История»** (History), one document at a time or all at once. After that, labels can no longer be turned back into the original data.
- «Проверено после записи» (Verified after writing) means every marked value was replaced in the file. It does not mean automatic search found everything.

## Limitations

Automatic search does not find everything. This is the most important thing to know.

- **Personal names in Kazakh, Russian, and English text are found locally** by `ner-person` on all text and an additional encoder `ner-kk-person` on segments with Kazakh letters. On real texts, the program found 97–98 % of names in Kazakh news (precision 98 %, E1), 89–92 % of names in Russian news/encyclopedic text (precision 85–94 %, E1), and 84–95 % of names in English web, encyclopedic, and domain corpora (precision 80–96 %, E1). In English EU court judgments (MAPA EUR-Lex, 61 names) it found three names in four (75 %, precision 73 %), and in Kazakh local legal acts 44 of 54 names were fully protected (81.5% recall, 100% precision, R2 self-verified). A smaller AI-labeled legal set had 80% recall and 54.5% precision (E1-AI, 15 names, shared teachers). Check initials, missed names and unnecessary masking. [Evidence and limitations](docs/quality/ml/kk-person-v6-20261212/). In short, noisy social-media posts recall is lower (25–50 %, precision 89–90 %). In a table cell, sheet name, or Excel range name, a single capitalised word that the model marks as a name (for example a surname alone) is offered for hiding; lower-case words and common table words such as «Итого», «Сальдо» or "Total" are not. Name columns are also offered as a whole when their header is «ФИО», «Фамилия», «Имя» or similar. A full name found once is offered wherever it repeats in the document; for an organization found with its legal form, such as «ТОО «Береке Агро»», the name in quotes («Береке Агро») is offered wherever it repeats too.
- **Organization names are found by two local quantized ONNX models**: `ner-kk` on Kazakh text (87 % F1 / 85 % precision, 87 % of organizations fully hidden on Kazakh news, E1 test; on 40 fresh 2026 Kazakh acts, press releases and encyclopedia articles annotated by one agent (R2) 75 % of organizations fully hidden at 80 % precision, and repeated mentions of one organization get the same label in 51 % of cases (35 % in 1.29.0); on 24 older Kazakh local legal acts (R2, diagnostic) 77 % at 98 % precision; alongside deterministic rules for Kazakh state bodies and initialled names; Kazakh business letters and contracts are not evaluated) and `ner-org` (`e5-small-l6-org-v2-fresh-20261207`, threshold 0.90) on Russian, English, and mixed non-Kazakh text (73 % F1 / 94 % precision on Russian news `factrueval-2016` E1; 68 % F1 / 90 % precision on R2 Russian administrative acts; 68 % F1 / 94 % precision on English ECHR legal judgments; 58 % F1 / 80 % precision on English SEC financial filings; 50–79 % F1 / 88–97 % precision on English web, news, politics, science, and encyclopedic corpora). Recall and precision are lower on noisy social media (`wnut17` 66 % precision / 24 % recall), Russian parallel Wikipedia/news (`uner-ru-pud` 60 % precision / 28 % recall), and EU court judgments (`mapa-en-test` 26 % recall). **Postal addresses and commercial contract clauses still use deterministic rules only and are often missed**, so always review before protecting.
- Check court case and complaint numbers, especially unlabelled references. The rules matched 274 of 336 codes exactly on previously measured English ECHR judgments. Nine of 127 judgments still contained exposed codes. This [diagnostic](docs/quality/ml/case-number-20261213/) does not establish coverage for national IDs or for Kazakh and Russian courts.
- In English US court records the program now also hides law firms, government bodies and their units, judges, parties of cited cases and short forms defined in parentheses. On a separate set of 18 court record openings annotated by one AI agent, it fully hid 137 of 184 organizations (95 before) and 271 of 283 names. Public institutions such as courts and ministries are hidden too. Firm names with only two partners and company names shortened without parentheses can still stay open ([details](docs/quality/ml/cap-us-court-20261214/)).
- That is why PrivacyGuard always shows you the document before protecting it, and a manual mark hides a fragment in the whole file. In tables, columns with headers such as «ФИО», «Телефон», «ИИН» are offered for hiding as a whole.
- How well the program finds IIN, BIN, INN, OGRN, BIK, SNILS, document numbers, phone numbers, e-mail, accounts, addresses, and free-form commercial terms in real documents has not been measured (`NOT_EVALUATED`), because independent, licensed data with human verification has yet to be admitted for these claims. Checksums of IIN, BIN, INN, OGRN, SNILS, IBAN, and card numbers are checked mathematically.
- The program does not read pictures, scans, charts, diagrams, video, embedded objects, Excel formulas that refer to other files, websites, or add-ins, or special PDF elements (curves, annotations, layers). Documents that contain them can be saved only as checked text (TXT) without formatting; image files (PNG, JPG, TIFF) are not accepted.
- In Excel formulas only text in quotation marks can be replaced. If something found is a number or a reference inside a formula, a sheet name or a defined range name, the file is not given in its original format; save the checked text instead. Stored formula results are removed from the protected copy, and Excel recalculates them when the file is opened.
- Text drawn as shapes in a PDF (for example digits built from rectangles) is not text and is not found.
- Contract numbers are found only after a word such as «договор», «контракт», «шарт», "contract" or "agreement". Different spellings of one name share a label number only within one document and only when the match is clear.
- A copy protected without restoration cannot be restored. Copies made before version 1.21 carry no mark of this, so choosing an old record of the same text and confirming can still restore them. Irreversible protection does not withdraw the original document or restorable copies already shared.
- Sending documents to online AI services from the program is switched off.
- The shipped ONNX models (`src/privacyguard/models/ner-person`, `src/privacyguard/models/ner-kk-person`, `src/privacyguard/models/ner-kk`, and `src/privacyguard/models/ner-org`) are distributed under **CC BY-SA 4.0**; full dataset and base-model attributions are recorded in [evaluation/models.json](evaluation/models.json) and [docs/quality/README.md](docs/quality/README.md).

Detailed measurements are in the [quality report](docs/quality/README.md).

## If something goes wrong

| Situation | What to do |
| --- | --- |
| The program did not recognize a name or number, or marked an extra word | Select the exact text in the document and click «Скрыть здесь» (Hide here) or «Скрыть везде» (Hide everywhere), or use «Скрыть другой фрагмент» (Hide another fragment) in the right panel |
| «Документ проверен не полностью» (Document not fully checked) | The file has pictures, charts, formulas with links to other files, or other parts the program cannot read. Save the checked text, or remove those parts in the original program |
| «Защищённая среда обработки недоступна» (Protected processing environment unavailable) | Open «Настройки» (Settings) → «Проверить» (Check). If the problem stays, run the installer again |
| Restoring does not work | Restoring works only in the Windows account where the document was protected, and only while its record is in «История» (History) |

All messages and solutions are in the [user guide](docs/user/guide.md).

## Documentation

- [User guide](docs/user/guide.md) ([на русском](docs/user/guide.ru.md), [қазақша](docs/user/guide.kk.md)) — installation, everyday use, folders, Explorer and Office, messages, removal.
- [For administrators](docs/admin/deployment.md) — enterprise deployment, organization policy, offline installation, data folders, updates, rollback, diagnostics, removal.
- [For developers](docs/developer/api.md) — programming interface, ML jobs, tests, backups.
- [Quality report](docs/quality/README.md) — real datasets, method, results.
- [Rules for contributors and AI agents](AGENTS.md) — the map of all project documents is in its section 2.

PrivacyGuard is built on [Microsoft Presidio](https://github.com/data-privacy-stack/presidio): Presidio Analyzer finds the data and Presidio Anonymizer replaces it with labels.

## Licensing

The [third-party notices](src/privacyguard/THIRD_PARTY_NOTICES.txt) identify the four derived model licences, training credits and upstream licence texts for runtime packages without separate licence files. Keep the runtime package metadata with the installation. This repository has no project-wide source licence from its owner. Distribution clearance remains open.
