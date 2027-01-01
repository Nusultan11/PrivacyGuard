# PrivacyGuard User Guide

[README](../../README.md) · [Руководство на русском](guide.ru.md) · [Қазақша нұсқаулық](guide.kk.md) · [Quality report](../quality/README.md)

The window speaks Kazakh, Russian or English: choose «Язык» (Language) in «Настройки» (Settings); the first start follows the Windows language. This guide quotes the Russian window, followed by the meaning in English; the English window shows those meanings. Labels such as `[ИМЯ-1]` stay the same in every language.

## Install

This build is a development candidate. Check [distribution status](../STATE.md) before installing.

You need 64-bit Windows 10 or 11, 800 MB of free disk space, and an internet connection during installation. Administrator rights are not needed: the program is installed only for your Windows account.

1. When a qualified release is available, download `PrivacyGuard-Setup.exe` from [GitHub Releases](https://github.com/Nusultan11/PrivacyGuard/releases). See [STATE](../STATE.md) for current availability.
2. Verify the publisher in **Properties → Digital Signatures**, then open Setup. If Windows blocks it or the publisher does not match the release record, stop.
3. Wait for «PrivacyGuard установлен» (PrivacyGuard is installed).

The installer downloads Python 3.12 from python.org and the recognition components from PyPI. Each file is checked against a checksum written in the installer. The installer then checks itself: data search, the isolated environment, and the key store. If something is wrong, it stops and tells you what to do.

To update, download the new version and run the installer again. Your history and restore keys are kept.

## Work with a document

The top of the window has three sections: «Защитить» (Protect), «Восстановить» (Restore), and «История» (History). On the right are «Настройки» (Settings) and «Справка» (Help); a narrow window shows only their icons. Square brackets mark the section you are in.

### 1. Choose a document or paste text

In «Защитить» (Protect), drag a file into the window or click «Выбрать файлы» (Choose files). Supported: DOCX, XLSX, PPTX, PDF with a text layer, CSV, and TXT, up to 16 MB. Processing allows up to 500,000 inventory entries including structure and 500,000 characters per value. Format limits can apply earlier. Split long files before checking. In Excel, text in formulas is checked too; in PowerPoint, slides, tables, speaker notes, comments, hidden slides, and slide masters. To check text, click «Вставить текст» (Paste text) or simply press Ctrl+V in the window, then click «Проверить» (Check) or press Ctrl+Enter. A file copied in File Explorer can also be pasted with Ctrl+V.

Pictures and scans (PNG, JPG, TIFF and similar) are not accepted: the program does not read text in images, so it cannot promise that nothing personal is left on them.

The document is opened in an isolated Windows environment that has no access to the internet or to your folders. The progress is shown on screen; when a check takes long, a note says that large documents take a few minutes. «Отменить» (Cancel) stops a check you no longer need.

If you see «Слишком много открытых проверок» (Too many open reviews), let the current operation finish or close a review and try again.
After 28 minutes without activity a line under the top bar warns you; press any key to go on. After 30 minutes the review clears and shows «Документ больше не открыт» (Document closed).

### 2. Check what will be hidden

The document is on the left. Below it are samples of the three marks: yellow «скрыть» (hide), a dashed outline «оставить» (keep), and violet «добавлено» (added by you). Tables are shown as tables. A long document loads further parts as you scroll (or click «Показать дальше» (Show more)). The arrow buttons above the document, or Alt+↑ and Alt+↓, jump from one highlight to the next.

On the right you see how many fragments will be hidden and the found data grouped by type; each value in the list is marked the same way as in the document. An orange dot marks a finding the program is not sure about. Point at a finding, or step to it with the arrows, to read in the grey line below the list what it is, why it was found and how sure the program is:

- «точно» (certain) — the value passed a format or checksum check, for example IIN, IBAN, or a card number;
- «вероятно» (likely) — the value looks like data of this type, or it follows a label such as «ФИО:»;
- «возможно» (possible) — the program is unsure of the boundaries or the type, for example a number like «2.1.3.4» could be an IP address.

The filters above the list show «Все» (All), «Проверьте» (To check, the findings with an orange dot) or «Открытые» (Kept, what you leave readable). A long list also has a search field. The target button at the right of a value, «Показать в документе» (Show in the document), jumps to it; click again for its next place.

To keep a value readable, click its highlight in the document (or press Enter on it) or untick it in the list; the highlight becomes a dashed outline. Click again to hide it. Document numbers, IIN, BIN, Russian INN and OGRN, SNILS, bank accounts, cards, and crypto wallets are always hidden; they show a lock and «всегда» (always). Court case, complaint and application numbers written after a label such as «дело №», «іс №» or "application no." are offered for hiding and can be kept readable; the legal profile of an organization policy hides them always. A number without such a label is not found.

Search temporarily opens matching groups. You can collapse them while searching. Clearing both search and filters restores the original folds. In the list of values left readable, checking a value hides it in the output and removes it from this list.

### 3. Mark what the program missed

Automatic search does not find everything; the line «Автопоиск может пропустить данные» (Automatic search can miss data) below the list says so. People's names in Kazakh, Russian, and English text are searched by a trained local model (it finds most names in news and web text; short informal messages and court judgments have more misses: in English EU court judgments about three names in four were found, in small Kazakh local legal samples about eight in ten). Text with Kazakh letters gets a second local name check. Check surnames and initials for partial masking and review unnecessary highlights. In a table cell, sheet name, or Excel range name, a single capitalised word that the model marks as a name (for example a surname alone) is offered for hiding; common table words such as «Итого» or "Total" are not. Name columns are also offered as a whole when their header is «ФИО», «Фамилия», or «Имя». A full name found once is offered wherever it repeats in the document; for an organization found with its legal form, such as «ТОО «Береке Агро»», the name in quotes («Береке Агро») is offered wherever it repeats too. Different spellings of one person, organization, project or code share one number: «Иванова Анна Викторовна» is [ИМЯ-1] and «Ивановой Анной Викторовной» is [ИМЯ-1.2]; «ТОО «Альтаир Демо»» is [ОРГАНИЗАЦИЯ-1] and «Альтаир Демо» is [ОРГАНИЗАЦИЯ-1.2]. Each spelling is restored exactly as it was. A short name that fits two people keeps a number of its own. A male and a female form of one name («Александр Ким», «Александра Ким») can share a number, because the second also spells the first in the genitive case; each still restores exactly. Organization names in Kazakh text (with the letters ә, ғ, қ, ң, ө, ұ, ү, һ, і) are searched by a separate local model (`ner-kk`): almost nine names in ten are fully hidden in news and about three in four in recent acts, press releases and reference articles, where long compound names are missed most; Kazakh business letters and contracts have not been checked yet. Dates, positions («... әкімі», «... төрағасы») and generic words such as «Ұйым» are not attached to a name, and an acronym defined in brackets («Экономикалық ынтымақтастық ұйымы (ЭЫҰ)») is hidden with the full name, also with case endings («ЭЫҰ-ның»). Different spellings of one Kazakh organization («Қазалы ауданы әкімдігі», «Қызылорда облысы Қазалы ауданы әкімдігінің») share one number when only one organization fits; Kazakh state bodies with a place name and any case ending, such as district maslikhats, akimats, ministries and their committees, are also found by rules, and names written with initials («Б. Сәрсенов») are found in Kazakh and Russian text. Organization names in Russian, English, and mixed text are searched by a local model (`ner-org`) alongside legal-form rules (finding roughly half to two thirds of organizations in news, legal, financial, and administrative documents, with fewer hits in short informal posts). Postal addresses and commercial contract clauses still use rules only and are missed more often. Select the missed fragment with the mouse, choose what it is, and click «Скрыть здесь» (Hide here, this place only) or «Скрыть везде» (Hide everywhere, every identical place). Found boundaries are corrected the same way: select only the right words inside a mark, for example «Әлихан Нұрланұлы Сәрсенов» in «Жобаға Әлихан Нұрланұлы Сәрсенов», and the extra word becomes readable. A selection across two marks merges them, two selections inside one mark split it, and another category reclassifies it. Always hidden data (IIN, accounts, cards and categories mandatory under the policy) can only be extended, never shortened or reclassified. «Отменить изменение» (Undo) and «Вернуть изменение» (Redo) above the document (Ctrl+Z, Ctrl+Y) undo and redo marks and keep choices. You can also open «Скрыть другой фрагмент» (Hide another fragment) in the right panel and type the fragment; typed text only adds protection.

If you leave the document after changing marks, with the «Закрыть документ» (Close document) arrow left of its name or another section, the program asks «Закрыть документ?» (Close the document?), because your choices are not kept. It asks in the same way, «Закрыть без скачивания?» (Close without downloading?), before you leave a protected copy that you have not downloaded or copied.

### 4. Choose how to hide

Below the list is the protection switch; one line under it says what the selected choice means. Where only one way is possible, only the explanation is shown:

- **«С возвратом»** (Reversible). Data is replaced with labels such as `[ИМЯ-1]` or `[ТЕЛЕФОН-1]`. Equal values get equal labels, so the text stays understandable. The original values are stored encrypted on this computer and can be brought back for 365 days.
- **«Без возврата»** (Irreversible). The labels are the same, but the original values are not stored anywhere. The program asks you to confirm («Защитить без возврата?»). Such a copy is marked and no history record restores it, even if the same document was protected with restoration before: the program answers «Этот документ защищён без возврата» (This document was protected without restoration). Irreversible copies made before version 1.21 carry no such mark. Irreversible protection does not erase the original document or restorable copies already released.

For PDF only irreversible protection is available: the hidden text is cut out of the file and a black bar marks its place. Text that was covered by a shape in the original PDF is still in the file; the program shows it in grey, so check it too. If you leave some found values readable, the program asks you to confirm that too.

### 5. Compare and download

Click «Защитить» (Protect). If nothing is marked for hiding, the button reads «Сохранить копию» (Save a copy), and the result says that nothing was hidden. The result screen shows every changed fragment side by side: «Было» (Before) with the hidden values highlighted and «Стало» (After) with the labels, their long codes shortened on screen; on the right, what was hidden by type and what was done to the file. Click «Скачать» (Download). Protected and restored files get new names that omit the source name. Check the outcome in browser downloads (Ctrl+J). If the browser cancels or blocks a download, retry while the result is available. Before you get the file, PrivacyGuard opens it again and checks that no hidden value remains and that the rest of the text did not change («Проверено после записи», checked after writing). The author and company are removed from Word, Excel, and PowerPoint file properties, together with comment authors and the folder an Excel file was saved from. In Excel, text found inside a formula is replaced only within its quotation marks; stored formula results are removed, and Excel recalculates them when you open the file. The small preview picture of the first slide is not kept. Your original file does not change. The protected file is kept in memory; the line above the button shows how many of its 15 minutes are left. «Новый документ» (New document) returns to choosing a file.

If the document was not checked completely, for example because it contains pictures, charts, or formulas with links to other files, the program warns you and offers «Сохранить проверенный текст» (Save checked text) in TXT format. Unreadable parts are not included.

## Several documents and folders

Drop several files or a folder on «Защитить» (Protect), or click «Выбрать папку» (Choose a folder). The list «Несколько документов» (Several documents) opens. Choose «Защитить» (Protect) or «Только проверить» (Check only) and whether to protect «С возвратом, где возможно» (Restorable where possible), then click «Начать» (Start). Each file is checked and protected on its own, in the same isolated environment, and verified after writing; every finding is hidden except categories your organization keeps readable. Files that cannot be released in their original format are saved as checked text. The list shows each file's result and folder; «Отменить» (Cancel) stops the rest, «Повторить неудачные» (Retry failed files) tries failed ones again. After «Только проверить» (Check only) the button «Защитить эти файлы» (Protect these files) protects the same list. «Проверить вручную» (Review) opens any file in the normal review; your choice replaces its automatic result. «Скачать всё (ZIP)» (Download all) gives a flat archive and a report `PrivacyGuard-отчёт.csv`. Match files by the list number (such as `PG-001`). Original names and folders stay out of both. Tick files (or «Выбрать все», Select all) and click «Убрать из списка» (Remove from list), which appears with a selection, to drop the ones you do not need: results and the archive follow, files on the computer are not deleted, and a file being processed stops. A file with the same content added again is marked «Такой файл уже есть в списке» (This file is already in the list) and is not processed twice. Up to 300 files and 256 MB at once; results stay in memory for 15 minutes after your last action. You can go to another section and come back with «К списку файлов» (Back to the file list) on «Защитить» (Protect); the files are processed meanwhile.

## From Explorer, Word, Excel, PowerPoint and Outlook

Right-click a document in File Explorer: «PrivacyGuard: защитить» (protect), «PrivacyGuard: проверить» (check) or «PrivacyGuard: восстановить» (restore); for a folder, protect or check. «Отправить → PrivacyGuard» (Send to) takes several selected files at once. PrivacyGuard opens, or the open window takes the files. For an Outlook message or a passage of a Word document, copy the text and press Ctrl+V in the window; after protection click «Копировать защищённый текст» (Copy protected text) and paste it where you need it. Paste a reply with labels into «Восстановить» (Restore) to see the original values. An attachment can be dragged from Outlook into the window. If you are in the middle of a document, files from Explorer wait: a line under the top bar offers «Открыть» (Open) and your work stays as it is.

## Your organization's policy

Your organization can set a protection policy. On «Защитить» (Protect) you then see «Профиль защиты» (Protection profile), for example «Кадры» (HR) or «Финансы» (Finance), and can choose your department if allowed. Categories the policy makes mandatory show a lock and «обязательно» (mandatory) and cannot be left readable; some categories may be readable by default («По выбору», optional) — click them to hide. The policy can also add your company's names, projects, products and internal codes («Проект» Project, «Продукт» Product, «Внутренний термин» Internal term, «Внутренний код» Internal code), allow only permanent protection, shorten the restoration period or allow restoration only to some employees. «Настройки» (Settings) → «Политика защиты» (Protection policy) shows what applies to you.

In the review, the line below the list explains why a finding was made, for example «Из словаря организации» (From the organization dictionary) or «Похоже на имя или название. Проверьте» (Looks like a name. Check it). «Проверено после записи» (Verified after writing) means that every marked value was replaced in the file, not that automatic search found everything.

## Restore

«Восстановить» (Restore) works like «Защитить» (Protect):

- **File.** Drag or choose one protected DOCX, XLSX, PPTX, CSV, or TXT file at a time. Labels are replaced with the original values, and you download the restored copy. The program finds the file in its history by its exact content. If the file was changed after protection, open «Файл изменяли после защиты?» (Was the file changed after protection?), choose its document under «Метки из документа» (Labels from document), and choose the file again — or paste its text.
Keep the whole label, including the code after `#`. It identifies the source record. If a label belongs to another document, it will stay unchanged or restoration will stop. For older labels without a code, confirm the source only when you are sure.

- **Text.** Click «Вставить текст с метками» (Paste text with labels) or press Ctrl+V in the window, choose the document under «Метки из документа» (Labels from document), adjust the text if needed, for example an answer from a colleague, and click «Восстановить» (Restore). «Копировать» (Copy) copies the result.

The program asks «Показать исходные данные?» (Show original data?) before it shows the original values. Restoring works only in the Windows account where the document was protected.

## History

«История» (History) lists documents protected «С возвратом» (Reversible): name, date, number of hidden values, profile, and until when they can be restored, or «срок истёк» (expired) and «восстановление запрещено» (restoration blocked). Only the restore keys are kept, for at most 365 days or the shorter period your organization sets; the documents themselves are not stored. «Восстановить» (Restore) opens the restore section with that document already chosen. The «…» button opens two more actions. «Запретить восстановление» (Block restoration) ends restoration at once but keeps the entry. «Удалить из истории» (Delete from History) permanently deletes that document's keys, and «Удалить все» (Delete all) does so for every listed document; the program asks you to confirm.

## Settings

Open «Настройки» (Settings, at the top right):

- «Язык» (Language): Қазақша, Русский, English.
- «Оформление» (Appearance): «Как в Windows» (Same as Windows), «Светлое» (Light), or «Тёмное» (Dark). The choice is saved on this computer.
- «Политика защиты» (Protection policy): the policy, your profile, whether you may restore, and the organization dictionaries in force. «Управление» (Manage) opens policy management and the operations log; see the [administrator guide](../admin/deployment.md#organization-policy).
- «Проверка программы» (Program check): click «Проверить» (Check). The program checks data search, the name recognition models, the isolated environment, and the restore key store, and tells you what to do if something is wrong.
- «Хранение данных» (Data storage) says where documents are processed and how long open documents, finished files, and restore keys are kept.

«Справка» (Help) answers common questions.

## Messages

| Message | What it means | What to do |
| --- | --- | --- |
| «Этот тип файла не поддерживается» (This file type is not supported) | The file is not DOCX, XLSX, PPTX, PDF, CSV, or TXT | Save the document in one of these formats |
| «Картинки и сканы не проверяются» (Pictures and scans are not checked) | The file is an image (PNG, JPG, TIFF…) | Use the original Word or Excel file, a PDF with selectable text, or paste the text |
| «Файл пустой или повреждён» (The file is empty or damaged) | The content could not be read | Check that the file opens in its usual program, then choose it again |
| «Файл не соответствует своему типу» (The file does not match its type) | The extension does not match the content, or the file is damaged | Open the file in its usual program and save it again |
| «Документ слишком большой» (The document is too large) | The window file limit or a processing limit was exceeded | Split the document into parts |
| «Не удалось определить кодировку текста» (Text encoding not recognized) | The text is neither UTF-8 nor Windows-1251 | Save the file in UTF-8 |
| «Не удалось определить разделитель столбцов» (Column separator not recognized) | It is unclear what separates CSV columns | Save from Excel as «CSV UTF-8» |
| «Таблица CSV повреждена» (The CSV table is damaged) | Rows have different numbers of columns, or quotes are not closed | Check the table in Excel and save it again |
| «Файл защищён паролем или сохранён в старом формате» (Password-protected or old format) | An encrypted file or .doc/.xls/.ppt | Remove the password and save as .docx, .xlsx, or .pptx |
| «PDF защищён паролем» (The PDF is password-protected) | Encrypted PDF files are not processed | Save a copy of the PDF without a password and choose it again |
| «Документ проверен не полностью» (Document not fully checked) | The file has pictures, charts, video, formulas with links to other files or websites, attachments, or special PDF elements (curves, annotations, layers) | Save the checked text, or remove those parts |
| «Этот документ нельзя сохранить в исходном формате» (Cannot be saved in the original format) | Something found is a number or reference inside an Excel formula, a sheet name or a defined range name, or another place that cannot be changed without breaking the file | Save the checked text (TXT), or keep that value readable if it is not sensitive |
| «Защищённая среда обработки недоступна» (Protected processing environment unavailable) | The isolated Windows environment did not start | «Настройки» → «Проверить»; reinstall if needed |
| «Обработка заняла слишком много времени» (Processing took too long) | The document was too complex for the time limit | Split the document into smaller parts |
| «Не удалось разобрать документ» (The document could not be read) | The isolated environment stopped with an error; your data is not affected | Save the file again in its usual program and try again |
| «Проверка текста заняла слишком много времени» (Text check took too long) | One fragment was too complex to check | Split the document into smaller parts |
| «Защищённый файл не прошёл проверку» (The protected file failed the check) | The finished file differs from the expected result | The file is not given out. Save the checked text |
| «Эти данные нельзя оставить открытыми» (This data cannot stay readable) | You tried to untick an IIN, account, or similar | Keep the mark |
| «Фрагмент пересекается с уже найденными данными» (The fragment overlaps found data) | The typed text is already hidden whole by another mark | Nothing to do; to correct boundaries, select the text in the document |
| «Этот документ защищён без возврата» (This document was protected without restoration) | The labels come from irreversible protection | Use the original document or a restorable copy |
| «Такой файл уже есть в списке» (This file is already in the list) | A file with the same content was added again | Remove the repeat or leave it |
| «Документ больше не открыт» (The document is no longer open) | Nothing was done in the window for more than 30 minutes | Choose the document again |
| «Не найдены данные для восстановления» (No restore data found) | The file was protected on another computer, it was changed after protection, or its keys were deleted | If the file was changed, paste its text and choose the document from the list; otherwise use the original document |
| «В файле нет меток PrivacyGuard» (No PrivacyGuard labels in the file) | The file contains no labels such as `[ИМЯ-1]` | Choose a file that PrivacyGuard protected |
| «Восстановление больше недоступно» (Restoring is no longer available) | The 365-day term expired or the keys were deleted | Use the original document |
| «Ключ защиты недоступен» (Protection key unavailable) | Keys belong to another Windows account | Sign in to Windows with the same account |
| «Хранилище PrivacyGuard недоступно» (PrivacyGuard storage unavailable) | Storage files are damaged or not accessible | «Настройки» (Settings) → «Проверить» (Check) |
| «Окно не связано с программой» (The window is not connected to the program) | The window was reloaded or not opened from the PrivacyGuard shortcut | Close the window and start PrivacyGuard again from the desktop |
| «PrivacyGuard закрыт» (PrivacyGuard is closed) | The program stopped while the window was open | Start PrivacyGuard again from the desktop |
| «Не удалось сохранить настройку» (The setting could not be saved) | The data folder is not writable at the moment | The appearance applies until the window closes; try again later |
| «Не удалось завершить операцию» (The operation could not be completed) | PrivacyGuard stopped so as not to give out an unchecked result | Try again; if it repeats, «Настройки» (Settings) → «Проверить» (Check) |
| «Восстановление вам недоступно» (Restoration is not available to you) | Your organization allows restoring only to certain employees | Ask your administrator or an employee who may restore |
| «Политика организации повреждена / не найдена / могли изменить» (Organization policy damaged / not found / may have been changed) | The assigned policy is invalid, missing or changeable by non-administrators; PrivacyGuard stops until it is fixed | Contact your administrator |
| «Слишком много файлов» (Too many files) | More than 300 files or 256 MB in one list | Split the folder |
| «Пакет больше не доступен» (The batch is no longer available) | The file list is kept 15 minutes after your last action | Add the files again. Single documents and pasted text do not depend on it |
| «Журнал операций недоступен» (The operations log is unavailable) | A restoration could not be recorded, so nothing was shown | Check free disk space and try again |

## Uninstall

Open Windows **Settings → Apps → PrivacyGuard → Uninstall**. The program asks whether to delete the restore keys and history as well. If you keep them, restoring works again after you reinstall.

## Where data is stored

| What | Where |
| --- | --- |
| Program | `%LOCALAPPDATA%\Programs\PrivacyGuard` |
| Restore keys (encrypted with Windows DPAPI), history, settings, operations log (no names or values) | `%LOCALAPPDATA%\PrivacyGuard\data` |
| Window profile | `%LOCALAPPDATA%\PrivacyGuard\window` |

The program does not write your documents or protected copies to disk. A file is saved only where you save it.
