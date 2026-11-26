# PrivacyGuard

PrivacyGuard is a Windows program (it opens as a window in Microsoft Edge and works without the internet) that removes personal and confidential data from documents before you send them. It finds names, phone numbers, e-mail addresses, Kazakhstan IIN and BIN numbers, passport and ID numbers, bank accounts, and card numbers. It replaces them with labels such as `[ИМЯ-1]` or `[ТЕЛЕФОН-2]` and saves a protected copy of the file. You can bring the original data back on the same computer.

Everything happens on your computer. Your documents are not sent to the internet.

**На русском:** [руководство пользователя](docs/user/guide.ru.md). The program window is in Russian.

## Why you need it

Before you send a contract to a contractor, a customer table to a colleague, or a text to an AI chat, you should remove people's data from it. Doing this by hand is slow, and it is easy to miss something. PrivacyGuard finds and hides such data quickly, shows you what will be hidden, and lets you correct the result.

## What it supports

| Item | Details |
| --- | --- |
| Files | Word (DOCX), Excel (XLSX, including formulas), PowerPoint (PPTX: slides, tables, notes, comments, hidden slides), PDF with a text layer and simple graphics (tables, lines, fills), CSV, TXT, and pasted text. Up to 16 MB |
| Languages of documents | Kazakh, Russian, English, and a mix of them |
| Data | Names, phone numbers, e-mail, addresses, organizations, IIN, BIN, document numbers, SNILS, IBAN, card numbers, crypto wallets, IP addresses, amounts and contract terms |
| Computer | Windows 10 or 11 (64-bit), 800 MB of free disk space. No administrator rights needed |

## Install

1. Download PrivacyGuard: on the project page on GitHub, click **Code → Download ZIP**.
2. Unpack the archive: right-click it and choose **Extract All**.
3. In the unpacked folder, double-click **«Установить PrivacyGuard»** (Install PrivacyGuard).
4. Wait for the message «PrivacyGuard установлен» (PrivacyGuard is installed). Installation takes 3–5 minutes and needs the internet.

A **PrivacyGuard** shortcut appears on the desktop, and the program opens by itself. If Windows shows a SmartScreen warning, click «Подробнее» (More info) and then «Выполнить в любом случае» (Run anyway). The installer checks every downloaded part against a fixed checksum.

## Protect your first document

1. Open PrivacyGuard with the desktop shortcut.
2. Drag a document into the window or click **«Выбрать файл»** (Choose file). You can also paste text into the text box.
3. Look through the document. Yellow marks show what will be hidden. The list on the right shows what was found, by type.
4. To keep something readable, click its highlight or untick it in the list. Document numbers, IIN, BIN, accounts, and cards are always hidden.
5. If the program missed something, select that text with the mouse and click **«Скрыть везде»** (Hide everywhere). It is hidden everywhere in the document.
6. Choose a method: **«Заменить метками»** (Replace with labels — you can bring the data back later) or **«Удалить без возврата»** (Delete without a way back).
7. Click **«Защитить документ»** (Protect document). Compare «Было» (Before) and «Стало» (After), then click **«Скачать защищённый файл»** (Download protected file). A copy marked «защищено» (protected) goes to your downloads folder. Your original file does not change.

## Bring the original data back

Open the **«Восстановить»** (Restore) tab and choose the protected file. You can also paste text that contains labels, for example a reply someone sent you about the protected document, and pick the document it belongs to. Restoring works only on the computer and in the Windows account where the document was protected. Restoring is not available for PDF, because the hidden text is cut out of the file.

## Is my data safe

- Documents are processed only on your computer. Each file is opened in an isolated Windows environment that has no access to the internet, to your folders, or to starting other programs.
- The program window talks only to this computer and is protected by a one-time key.
- Documents and results stay only in memory: an open document is discarded after 30 minutes without any action in the window, a finished file after 15 minutes. On disk, PrivacyGuard keeps only encrypted restore keys. They are tied to your Windows account.
- Every finished file is opened again and compared with the expected result. If the check fails, you do not get the file.
- You can delete restore keys on the **«История»** (History) tab. After that, labels can no longer be turned back into the original data.

## Limitations

Automatic search does not find everything. This is the most important thing to know.

- **In Russian and English ordinary text the program often misses names and organization names.** On real texts marked up by people, it found 0.2 % of names in Russian news and 6–10 % in English texts. What it does find is almost always right (87–100 %).
- **In Kazakh text names and organization names are found by two trained models.** On Kazakh television news marked up by people the program found 93 % of names (rules alone: 24 %), and 97 % of what it marked was right. It found 70–74 % of organization names (before: 7 %), and 82–85 % of what it marked as an organization was right; about 7 of 10 organization names were hidden completely, the others only partly or not at all. These news come from the same collection the models learned from: organizations that appear often in the news are found much more reliably than rare ones, so on other Kazakh documents (contracts, letters, forms) the result may be clearly lower; this has not been measured. The models work only on text that contains Kazakh letters (ә, ғ, қ, ң, ө, ұ, ү, һ, і): a name written alone in Russian letters, for example in a table cell, is found only by the ordinary rules.
- That is why PrivacyGuard always shows you the document before protecting it, and a manual mark hides a fragment in the whole file. In tables, columns with headers such as «ФИО», «Телефон», «ИИН» are offered for hiding as a whole.
- How well the program finds IIN, BIN, document numbers, phone numbers, and accounts in real documents has not been measured, because no open, marked-up collections of such data exist. Checksums of IIN, BIN, IBAN, and card numbers are checked.
- The program does not read pictures, scans, charts, diagrams, video, embedded objects, Excel formulas that refer to other files, websites, or add-ins, or special PDF elements (curves, annotations, layers). Documents that contain them can be saved only as checked text (TXT) without formatting; image files (PNG, JPG, TIFF) are not accepted.
- In Excel formulas only text in quotation marks can be replaced. If something found is a number or a reference inside a formula, or a sheet name, the file is not given in its original format; save the checked text instead. Stored formula results are removed from the protected copy, and Excel recalculates them when the file is opened.
- Text drawn as shapes in a PDF (for example digits built from rectangles) is not text and is not found.
- Sending documents to online AI services from the program is switched off.

Detailed measurements are in the [quality report](docs/quality/README.md).

## If something goes wrong

| Situation | What to do |
| --- | --- |
| The program did not recognize a name or number | Select the text in the document and click «Скрыть везде» (Hide everywhere), or use «Скрыть то, что не нашлось» (Hide what was not found) in the right panel |
| «Документ проверен не полностью» (Document not fully checked) | The file has pictures, charts, formulas with links to other files, or other parts the program cannot read. Save the checked text, or remove those parts in the original program |
| «Защищённая среда обработки недоступна» (Protected processing environment unavailable) | Open «Справка» (Help) → «Проверить» (Check). If the problem stays, run the installer again |
| Restoring does not work | Restoring works only in the Windows account where the document was protected, and only while its record is in «История» (History) |

All messages and solutions are in the [user guide](docs/user/guide.md).

## Documentation

- [User guide](docs/user/guide.md) ([на русском](docs/user/guide.ru.md)) — installation, everyday use, messages, removal.
- [For administrators](docs/admin/deployment.md) — offline installation, data folders, updates, removal.
- [For developers](docs/developer/api.md) — programming interface, ML jobs, tests, backups.
- [Quality report](docs/quality/README.md) — real datasets, method, results.
- [Rules for contributors and AI agents](AGENTS.md) — the map of all project documents is in its section 2.

PrivacyGuard is built on [Microsoft Presidio](https://github.com/data-privacy-stack/presidio): Presidio Analyzer finds the data and Presidio Anonymizer replaces it with labels.
