"""Plain-language explanations for stable error codes in Russian, Kazakh and English.

No document content is ever included. Russian is the reference text; every code has all three.
"""

from dataclasses import dataclass

LANGUAGES = ("ru", "kk", "en")


@dataclass(frozen=True, slots=True)
class Explanation:
    title: str
    detail: str
    action: str


def _e(ru: tuple[str, str, str], kk: tuple[str, str, str], en: tuple[str, str, str]) -> dict[str, Explanation]:
    return {"ru": Explanation(*ru), "kk": Explanation(*kk), "en": Explanation(*en)}


_DEFAULT = _e(
    ("Не удалось завершить операцию",
     "PrivacyGuard остановил обработку, чтобы не выдать непроверенный результат.",
     "Попробуйте ещё раз. Если ошибка повторяется, откройте «Настройки» и нажмите «Проверить»."),
    ("Операцияны аяқтау мүмкін болмады",
     "Тексерілмеген нәтиже бермеу үшін PrivacyGuard өңдеуді тоқтатты.",
     "Қайталап көріңіз. Қате қайталанса, «Баптаулар» бөлімін ашып, «Тексеру» түймесін басыңыз."),
    ("The operation could not be completed",
     "PrivacyGuard stopped so that it would not release an unverified result.",
     "Try again. If the error repeats, open Settings and choose Check."),
)

_POLICY_FIX = (
    "Обратитесь к администратору: политику нужно установить заново.",
    "Әкімшіге хабарласыңыз: саясатты қайта орнату керек.",
    "Contact your administrator: the policy must be installed again.",
)

_MESSAGES = {
    "FILE_TYPE_UNSUPPORTED": _e(
        ("Этот тип файла не поддерживается", "PrivacyGuard работает с файлами PDF, DOCX, XLSX, PPTX, CSV и TXT.",
         "Сохраните документ в одном из этих форматов, например через «Файл → Сохранить как» в Word, Excel "
         "или PowerPoint."),
        ("Бұл файл түрі қолдау көрсетілмейді", "PrivacyGuard PDF, DOCX, XLSX, PPTX, CSV және TXT файлдарымен жұмыс "
         "істейді.", "Құжатты осы пішімдердің бірінде сақтаңыз, мысалы Word, Excel немесе PowerPoint бағдарламасында "
         "«Файл → Басқаша сақтау» арқылы."),
        ("This file type is not supported", "PrivacyGuard works with PDF, DOCX, XLSX, PPTX, CSV and TXT files.",
         "Save the document in one of these formats, for example with File → Save As in Word, Excel or PowerPoint."),
    ),
    "IMAGE_UNSUPPORTED": _e(
        ("Картинки и сканы не проверяются",
         "PrivacyGuard не распознаёт текст на изображениях, поэтому не может гарантировать, что в защищённой копии "
         "не останется личных данных.",
         "Используйте документ с текстом: исходный файл Word или Excel, PDF с выделяемым текстом или вставьте текст "
         "кнопкой «Вставить текст»."),
        ("Суреттер мен сканерленген құжаттар тексерілмейді",
         "PrivacyGuard суреттердегі мәтінді танымайды, сондықтан қорғалған көшірмеде жеке деректер қалмайтынына "
         "кепілдік бере алмайды.",
         "Мәтіні бар құжатты пайдаланыңыз: Word немесе Excel файлы, мәтіні белгіленетін PDF, немесе «Мәтін қою» "
         "түймесімен мәтінді қойыңыз."),
        ("Pictures and scans are not checked",
         "PrivacyGuard does not read text in images, so it cannot guarantee that no personal data remains in the "
         "protected copy.",
         "Use a document with text: the original Word or Excel file, a PDF with selectable text, or paste the text "
         "with Paste text."),
    ),
    "INPUT_INVALID": _e(
        ("Файл пустой или повреждён", "Не удалось прочитать содержимое файла.",
         "Проверьте, что файл открывается в обычной программе, и выберите его снова."),
        ("Файл бос немесе бүлінген", "Файлдың мазмұнын оқу мүмкін болмады.",
         "Файл әдеттегі бағдарламада ашылатынын тексеріп, оны қайта таңдаңыз."),
        ("The file is empty or damaged", "The file content could not be read.",
         "Check that the file opens in its usual program and choose it again."),
    ),
    "FORMAT_INVALID": _e(
        ("Файл повреждён или не соответствует своему типу",
         "Файл сохранён не полностью, повреждён, имеет небезопасное внутреннее устройство или его содержимое не "
         "похоже на документ этого формата. Такой файл не открывается.",
         "Откройте файл в Word, Excel, PowerPoint или программе просмотра PDF и сохраните его заново."),
        ("Файл бүлінген немесе өз түріне сәйкес келмейді",
         "Файл толық сақталмаған, бүлінген, ішкі құрылымы қауіпті немесе мазмұны осы пішімдегі құжатқа ұқсамайды. "
         "Мұндай файл ашылмайды.",
         "Файлды Word, Excel, PowerPoint немесе PDF қарау бағдарламасында ашып, қайта сақтаңыз."),
        ("The file is damaged or does not match its type",
         "The file was not saved completely, is damaged, has an unsafe internal structure, or its content does not "
         "look like a document of this format. Such a file is not opened.",
         "Open the file in Word, Excel, PowerPoint or a PDF viewer and save it again."),
    ),
    "RESOURCE_LIMIT": _e(
        ("Документ слишком большой",
         "Файл больше 16 МБ, или в нём больше 500 000 элементов (строк, ячеек, абзацев), или он слишком сильно сжат.",
         "Разделите документ на несколько частей и защитите их по очереди."),
        ("Құжат тым үлкен", "Файл 16 МБ-тан үлкен, немесе онда 500 000-нан астам элемент (жол, ұяшық, абзац) бар, немесе "
         "ол тым қатты сығылған.", "Құжатты бірнеше бөлікке бөліп, оларды кезекпен қорғаңыз."),
        ("The document is too large", "The file is larger than 16 MB, has more than 500,000 elements (lines, cells, "
         "paragraphs), or is compressed too strongly.", "Split the document into several parts and protect them one "
         "by one."),
    ),
    "APP_BUSY": _e(
        ("Слишком много открытых проверок",
         "PrivacyGuard ограничивает число документов и операций, которые одновременно держит в памяти.",
         "Дождитесь завершения текущей операции или закройте проверку и попробуйте снова."),
        ("Ашық тексерулер тым көп", "PrivacyGuard жадта бір уақытта сақтайтын құжаттар мен операциялар санын "
         "шектейді.", "Ағымдағы операцияның аяқталуын күтіңіз немесе тексеруді жауып, қайталап көріңіз."),
        ("Too many open checks", "PrivacyGuard limits how many documents and operations it keeps in memory at once.",
         "Wait for the current operation to finish, or close a check and try again."),
    ),
    "ENCODING_INVALID": _e(
        ("Не удалось определить кодировку текста", "Текст сохранён в кодировке, которую нельзя прочитать без потерь.",
         "Сохраните файл в кодировке UTF-8, например в Блокноте через «Сохранить как»."),
        ("Мәтін кодтауын анықтау мүмкін болмады", "Мәтін шығынсыз оқуға болмайтын кодтауда сақталған.",
         "Файлды UTF-8 кодтауында сақтаңыз, мысалы Блокнотта «Басқаша сақтау» арқылы."),
        ("The text encoding could not be determined", "The text is saved in an encoding that cannot be read "
         "without loss.", "Save the file as UTF-8, for example in Notepad with Save As."),
    ),
    "CSV_DIALECT_AMBIGUOUS": _e(
        ("Не удалось определить разделитель столбцов",
         "В таблице CSV нельзя однозначно определить, чем разделены столбцы.",
         "Сохраните таблицу из Excel в формате «CSV UTF-8 (разделитель — запятая)»."),
        ("Баған бөлгішін анықтау мүмкін болмады", "CSV кестесінде бағандардың немен бөлінгенін нақты анықтау мүмкін "
         "емес.", "Кестені Excel-ден «CSV UTF-8 (үтірмен бөлінген)» пішімінде сақтаңыз."),
        ("The column separator could not be determined", "It is unclear what separates the columns of this CSV "
         "table.", "Save the table from Excel as CSV UTF-8 (comma delimited)."),
    ),
    "CSV_STRUCTURE_INVALID": _e(
        ("Таблица CSV повреждена", "В строках разное число столбцов или есть незакрытые кавычки.",
         "Откройте файл в Excel, проверьте таблицу и сохраните её заново."),
        ("CSV кестесі бүлінген", "Жолдарда бағандар саны әртүрлі немесе жабылмаған тырнақшалар бар.",
         "Файлды Excel-де ашып, кестені тексеріп, қайта сақтаңыз."),
        ("The CSV table is damaged", "Rows have different numbers of columns or a quote is not closed.",
         "Open the file in Excel, check the table and save it again."),
    ),
    "OFFICE_ENCRYPTED_OR_LEGACY": _e(
        ("Файл защищён паролем или сохранён в старом формате",
         "Зашифрованные файлы и форматы .doc, .xls, .ppt не обрабатываются.",
         "Снимите пароль и сохраните документ как .docx, .xlsx или .pptx."),
        ("Файл құпиясөзбен қорғалған немесе ескі пішімде сақталған",
         "Шифрланған файлдар мен .doc, .xls, .ppt пішімдері өңделмейді.",
         "Құпиясөзді алып тастап, құжатты .docx, .xlsx немесе .pptx ретінде сақтаңыз."),
        ("The file is password-protected or in an old format",
         "Encrypted files and the .doc, .xls and .ppt formats are not processed.",
         "Remove the password and save the document as .docx, .xlsx or .pptx."),
    ),
    "PDF_ENCRYPTED": _e(
        ("PDF защищён паролем", "Зашифрованные PDF не обрабатываются.",
         "Сохраните копию PDF без пароля и выберите её снова."),
        ("PDF құпиясөзбен қорғалған", "Шифрланған PDF файлдары өңделмейді.",
         "PDF көшірмесін құпиясөзсіз сақтап, оны қайта таңдаңыз."),
        ("The PDF is password-protected", "Encrypted PDF files are not processed.",
         "Save a copy of the PDF without a password and choose it again."),
    ),
    "SANDBOX_UNAVAILABLE": _e(
        ("Защищённая среда обработки недоступна",
         "Документы открываются только в изолированной среде без доступа к сети и вашим файлам. Она не запустилась.",
         "Откройте «Настройки» и нажмите «Проверить». Если проблема не исчезла, переустановите PrivacyGuard."),
        ("Қорғалған өңдеу ортасы қолжетімсіз",
         "Құжаттар желіге және файлдарыңызға қолжетімі жоқ оқшауланған ортада ғана ашылады. Ол іске қосылмады.",
         "«Баптаулар» бөлімін ашып, «Тексеру» түймесін басыңыз. Мәселе кетпесе, PrivacyGuard-ты қайта орнатыңыз."),
        ("The protected processing environment is unavailable",
         "Documents open only in an isolated environment without network or access to your files. It did not start.",
         "Open Settings and choose Check. If the problem remains, reinstall PrivacyGuard."),
    ),
    "PARSER_TIMEOUT": _e(
        ("Обработка заняла слишком много времени", "Документ не удалось разобрать за отведённое время.",
         "Разделите документ на части поменьше."),
        ("Өңдеу тым ұзаққа созылды", "Құжатты бөлінген уақыт ішінде талдау мүмкін болмады.",
         "Құжатты кішірек бөліктерге бөліңіз."),
        ("Processing took too long", "The document could not be read within the allowed time.",
         "Split the document into smaller parts."),
    ),
    "PARSER_FAILED": _e(
        ("Не удалось разобрать документ", "Изолированная среда завершила разбор с ошибкой. Ваши данные не пострадали.",
         "Сохраните документ заново в исходной программе и попробуйте ещё раз."),
        ("Құжатты талдау мүмкін болмады", "Оқшауланған орта талдауды қатемен аяқтады. Деректеріңіз зардап шеккен жоқ.",
         "Құжатты бастапқы бағдарламада қайта сақтап, қайталап көріңіз."),
        ("The document could not be read", "The isolated environment stopped with an error. Your data is unaffected.",
         "Save the document again in its program and try once more."),
    ),
    "OUTPUT_UNSUPPORTED": _e(
        ("Этот документ нельзя сохранить в исходном формате",
         "Часть найденных данных находится там, где её нельзя заменить, не сломав документ: например, в числе или "
         "ссылке формулы, в названии листа или диапазона, в коде поля или в служебном параметре файла.",
         "Сохраните проверенную текстовую версию (TXT) или оставьте эти данные открытыми, если они не секретны."),
        ("Бұл құжатты бастапқы пішімде сақтау мүмкін емес",
         "Табылған деректердің бір бөлігі құжатты бұзбай ауыстыруға болмайтын жерде: мысалы, формуладағы санда "
         "немесе сілтемеде, парақ не ауқым атауында, өріс кодында немесе файлдың қызметтік параметрінде.",
         "Тексерілген мәтіндік нұсқаны (TXT) сақтаңыз немесе құпия болмаса, бұл деректерді ашық қалдырыңыз."),
        ("This document cannot be saved in its original format",
         "Some findings are where they cannot be replaced without breaking the document: a number or reference "
         "in a formula, a sheet or range name, a field code or an internal setting of the file.",
         "Save the verified text version (TXT), or keep this data readable if it is not confidential."),
    ),
    "OUTPUT_UNVERIFIED": _e(
        ("Защищённый файл не прошёл проверку",
         "После записи PrivacyGuard проверяет результат повторно. Проверка не прошла, поэтому файл не выдан.",
         "Сохраните проверенную текстовую версию (TXT)."),
        ("Қорғалған файл тексеруден өтпеді",
         "Жазғаннан кейін PrivacyGuard нәтижені қайта тексереді. Тексеру өтпеді, сондықтан файл берілмеді.",
         "Тексерілген мәтіндік нұсқаны (TXT) сақтаңыз."),
        ("The protected file failed verification",
         "After writing, PrivacyGuard checks the result again. The check failed, so the file was not released.",
         "Save the verified text version (TXT)."),
    ),
    "COVERAGE_INCOMPLETE": _e(
        ("Документ проверен не полностью",
         "PrivacyGuard не смог проверить всё содержимое и остановил обработку. Файл не выдан.",
         "Повторите проверку или попробуйте другой поддерживаемый формат."),
        ("Құжат толық тексерілмеді",
         "PrivacyGuard құжаттың бүкіл мазмұнын тексере алмады, сондықтан өңдеуді тоқтатты. Файл берілмеді.",
         "Қайта тексеріңіз немесе қолдау көрсетілетін басқа пішімді қолданып көріңіз."),
        ("The document was not fully checked",
         "PrivacyGuard could not check all the content and stopped processing. No file was released.",
         "Try again or use another supported format."),
    ),
    "NER_MODEL_UNAVAILABLE": _e(
        ("Не работает поиск имён и названий организаций",
         "Файлы моделей, которые находят имена людей и названия организаций, повреждены или удалены. Без них "
         "проверка была бы неполной, поэтому PrivacyGuard остановил работу.",
         "Запустите установщик PrivacyGuard ещё раз."),
        ("Есімдер мен ұйым атауларын іздеу жұмыс істемейді",
         "Адам есімдері мен ұйым атауларын табатын модель файлдары бүлінген немесе жойылған. Оларсыз тексеру толық "
         "болмас еді, сондықтан PrivacyGuard жұмысын тоқтатты.",
         "PrivacyGuard орнатушысын қайта іске қосыңыз."),
        ("Search for names and organizations is not working",
         "The model files that find personal and organization names are damaged or missing. Without them the check "
         "would be incomplete, so PrivacyGuard stopped.",
         "Run the PrivacyGuard installer again."),
    ),
    "DETECTION_TIMEOUT": _e(
        ("Проверка текста заняла слишком много времени", "Один из фрагментов оказался слишком сложным для проверки.",
         "Разделите документ на части поменьше."),
        ("Мәтінді тексеру тым ұзаққа созылды", "Үзінділердің бірі тексеру үшін тым күрделі болып шықты.",
         "Құжатты кішірек бөліктерге бөліңіз."),
        ("Checking the text took too long", "One fragment was too complex to check.",
         "Split the document into smaller parts."),
    ),
    "REVIEW_LOCKED": _e(
        ("Эти данные нельзя оставить открытыми",
         "Номера документов, ИИН, БИН, ИНН, ОГРН, СНИЛС, банковские счета и карты, а также категории, которые "
         "ваша организация сделала обязательными, всегда скрываются.",
         "Оставьте отметку на этих данных."),
        ("Бұл деректерді ашық қалдыруға болмайды",
         "Құжат нөмірлері, ЖСН, БСН, ИНН, ОГРН, СНИЛС, банк шоттары мен карталары, сондай-ақ ұйымыңыз міндетті "
         "еткен санаттар әрқашан жасырылады.",
         "Бұл деректердегі белгіні қалдырыңыз."),
        ("This data cannot be left readable",
         "Document numbers, IIN, BIN, INN, OGRN, SNILS, bank accounts and cards, and the categories your "
         "organization made mandatory, are always hidden.",
         "Keep the mark on this data."),
    ),
    "REVIEW_OVERLAP": _e(
        ("Фрагмент пересекается с уже найденными данными", "Выделенный текст частично совпадает с другой находкой.",
         "Выделите фрагмент целиком, без соседних найденных значений."),
        ("Үзінді табылған деректермен қиылысады", "Белгіленген мәтін басқа табылған мәнмен ішінара сәйкес келеді.",
         "Көршілес табылған мәндерсіз үзіндіні толық белгілеңіз."),
        ("The fragment overlaps data already found", "The selected text partly overlaps another finding.",
         "Select the whole fragment without neighbouring findings."),
    ),
    "SESSION_EXPIRED": _e(
        ("Документ больше не открыт", "Для безопасности PrivacyGuard держит документы в памяти только во время работы.",
         "Выберите документ заново."),
        ("Құжат енді ашық емес", "Қауіпсіздік үшін PrivacyGuard құжаттарды жадта тек жұмыс кезінде сақтайды.",
         "Құжатты қайта таңдаңыз."),
        ("The document is no longer open", "For safety, PrivacyGuard keeps documents in memory only while you work.",
         "Choose the document again."),
    ),
    "RESTORE_NOT_FOUND": _e(
        ("Не найдены данные для восстановления",
         "Для этого файла нет записи восстановления: он защищён без возврата, защищён на другом компьютере "
         "или запись уже удалена.",
         "Если файл защищали с возвратом на этом компьютере, выберите запись в истории вручную. Иначе используйте "
         "исходный документ."),
        ("Қалпына келтіру деректері табылмады",
         "Бұл файл үшін қалпына келтіру жазбасы жоқ: ол қайтарусыз қорғалған, басқа компьютерде қорғалған немесе "
         "жазба жойылған.",
         "Файл осы компьютерде қайтарумен қорғалған болса, тарихтан жазбаны қолмен таңдаңыз. Әйтпесе бастапқы "
         "құжатты пайдаланыңыз."),
        ("No restoration data was found",
         "There is no restoration record for this file: it was protected without restoration, protected on "
         "another computer, or the record was deleted.",
         "If it was protected with restoration on this computer, choose the record in History yourself. "
         "Otherwise use the original document."),
    ),
    "RESTORE_RECORD_MISMATCH": _e(
        ("Метки из другого документа",
         "Метки в этом тексте или файле не относятся к выбранной записи. Чужие значения не подставлены.",
         "Выберите запись документа, из которого получен текст, или оставьте выбор «Определить по меткам»."),
        ("Белгілер басқа құжаттан",
         "Бұл мәтіндегі немесе файлдағы белгілер таңдалған жазбаға жатпайды. Басқа мәндер қойылмады.",
         "Мәтін алынған құжаттың жазбасын таңдаңыз немесе «Белгілер бойынша анықтау» таңдауын қалдырыңыз."),
        ("The labels come from another document",
         "The labels in this text or file do not belong to the chosen record. No other values were inserted.",
         "Choose the record of the document this text came from, or keep Detect from labels."),
    ),
    "RESTORE_RECORD_UNVERIFIED": _e(
        ("Нельзя проверить, к какому документу относятся метки",
         "Метки без отметки документа: они созданы версией до 1.20 или изменены при редактировании. PrivacyGuard "
         "не может сам убедиться, что выбрана нужная запись.",
         "Проверьте название и дату выбранного документа и подтвердите восстановление."),
        ("Белгілердің қай құжатқа жататынын тексеру мүмкін емес",
         "Құжат белгісі жоқ белгілер: олар 1.20 нұсқасына дейін жасалған немесе өңдеу кезінде өзгертілген. "
         "PrivacyGuard дұрыс жазба таңдалғанына өзі көз жеткізе алмайды.",
         "Таңдалған құжаттың атауы мен күнін тексеріп, қалпына келтіруді растаңыз."),
        ("It cannot be checked which document the labels belong to",
         "The labels carry no document mark: they were made before version 1.20 or changed while editing. "
         "PrivacyGuard cannot confirm by itself that the right record is chosen.",
         "Check the name and date of the chosen document and confirm the restoration."),
    ),
    "RESTORE_RECORD_REQUIRED": _e(
        ("Выберите документ, из которого получены метки",
         "Метки в тексте не указывают на документ, поэтому его нужно выбрать.",
         "Выберите документ в списке «Метки из документа»."),
        ("Белгілер алынған құжатты таңдаңыз",
         "Мәтіндегі белгілер құжатты көрсетпейді, сондықтан оны таңдау керек.",
         "«Белгілер қай құжаттан» тізімінен құжатты таңдаңыз."),
        ("Choose the document the labels came from",
         "The labels in the text do not point to a document, so it has to be chosen.",
         "Choose the document in the Labels come from list."),
    ),
    "RESTORE_NO_LABELS": _e(
        ("В файле нет меток PrivacyGuard", "Метки вида [ИМЯ-1] не найдены, восстанавливать нечего.",
         "Выберите защищённый файл, который создал PrivacyGuard."),
        ("Файлда PrivacyGuard белгілері жоқ", "[ИМЯ-1] түріндегі белгілер табылмады, қалпына келтіретін ештеңе жоқ.",
         "PrivacyGuard жасаған қорғалған файлды таңдаңыз."),
        ("The file has no PrivacyGuard labels", "No labels such as [ИМЯ-1] were found; there is nothing to restore.",
         "Choose a protected file that PrivacyGuard created."),
    ),
    "RESTORE_IRREVERSIBLE": _e(
        ("Этот документ защищён без возврата",
         "Метки в нём созданы при защите без возврата. Исходные значения для них не сохранялись, поэтому "
         "их нельзя восстановить ни по одной записи истории.",
         "Используйте исходный документ или копию, защищённую с возвратом."),
        ("Бұл құжат қайтарусыз қорғалған",
         "Ондағы белгілер қайтарусыз қорғау кезінде жасалған. Олардың бастапқы мәндері сақталмаған, "
         "сондықтан тарихтағы ешбір жазба бойынша қалпына келтіру мүмкін емес.",
         "Бастапқы құжатты немесе қайтарумен қорғалған көшірмені пайдаланыңыз."),
        ("This document was protected without restoration",
         "Its labels were made by protection without restoration. Their original values were not kept, so "
         "no history record can restore them.",
         "Use the original document or a copy protected with restoration."),
    ),
    "RESTORE_PDF": _e(
        ("PDF восстановить нельзя", "Из PDF данные удаляются при защите, ключей для них нет.",
         "Используйте исходный документ."),
        ("PDF қалпына келтірілмейді", "Қорғау кезінде PDF-тен деректер жойылады, олар үшін кілттер жоқ.",
         "Бастапқы құжатты пайдаланыңыз."),
        ("A PDF cannot be restored", "Protection removes the data from a PDF; no keys exist for it.",
         "Use the original document."),
    ),
    "RESTORE_FORBIDDEN": _e(
        ("Восстановление вам недоступно",
         "Политика вашей организации разрешает возвращать исходные данные только определённым сотрудникам.",
         "Обратитесь к администратору или к сотруднику, которому разрешено восстановление."),
        ("Қалпына келтіру сізге қолжетімсіз",
         "Ұйымыңыздың саясаты бастапқы деректерді тек белгілі қызметкерлерге қайтаруға рұқсат етеді.",
         "Әкімшіге немесе қалпына келтіруге рұқсаты бар қызметкерге хабарласыңыз."),
        ("Restoration is not available to you",
         "Your organization's policy allows only certain employees to bring back original data.",
         "Contact your administrator or an employee who is allowed to restore."),
    ),
    "AUTH_SCOPE_INVALID": _e(
        ("Восстановление больше недоступно", "Срок хранения истёк или возможность восстановления отозвана или удалена.",
         "Восстановить значения нельзя. Используйте исходный документ."),
        ("Қалпына келтіру енді қолжетімсіз", "Сақтау мерзімі аяқталды немесе қалпына келтіру мүмкіндігі қайтарылды "
         "не жойылды.", "Мәндерді қалпына келтіру мүмкін емес. Бастапқы құжатты пайдаланыңыз."),
        ("Restoration is no longer available", "The retention period ended, or restoration was revoked or deleted.",
         "The values cannot be restored. Use the original document."),
    ),
    "KEY_UNAVAILABLE": _e(
        ("Ключ защиты недоступен", "Ключи хранятся в учётной записи Windows, в которой их создали.",
         "Войдите в Windows под той же учётной записью."),
        ("Қорғау кілті қолжетімсіз", "Кілттер оларды жасаған Windows тіркелгісінде сақталады.",
         "Windows жүйесіне сол тіркелгімен кіріңіз."),
        ("The protection key is unavailable", "Keys are kept in the Windows account that created them.",
         "Sign in to Windows with that same account."),
    ),
    "FORBIDDEN": _e(
        ("Окно не связано с программой",
         "Окно открыто не с ярлыка PrivacyGuard или было обновлено, поэтому программа не может подтвердить, что это "
         "её окно.", "Закройте это окно и запустите PrivacyGuard снова с рабочего стола."),
        ("Терезе бағдарламаға байланысты емес",
         "Терезе PrivacyGuard белгішесінен ашылмаған немесе жаңартылған, сондықтан бағдарлама оның өз терезесі екенін "
         "растай алмайды.", "Бұл терезені жауып, PrivacyGuard-ты жұмыс үстелінен қайта іске қосыңыз."),
        ("This window is not connected to the program",
         "The window was not opened from the PrivacyGuard shortcut or was reloaded, so the program cannot confirm "
         "that it is its own window.", "Close this window and start PrivacyGuard again from the desktop."),
    ),
    "SETTINGS_UNAVAILABLE": _e(
        ("Не удалось сохранить настройку", "Папка данных PrivacyGuard сейчас недоступна для записи.",
         "Настройка действует до закрытия окна. Попробуйте сохранить её ещё раз позже."),
        ("Баптауды сақтау мүмкін болмады", "PrivacyGuard деректер қалтасына қазір жазу мүмкін емес.",
         "Баптау терезе жабылғанға дейін әрекет етеді. Кейінірек қайта сақтап көріңіз."),
        ("The setting could not be saved", "The PrivacyGuard data folder cannot be written right now.",
         "The setting applies until the window closes. Try saving it again later."),
    ),
    "JOB_NOT_FOUND": _e(
        ("Операция уже завершена", "PrivacyGuard не нашёл эту операцию: она закончилась или результат больше не "
         "хранится.", "Начните действие заново."),
        ("Операция аяқталған", "PrivacyGuard бұл операцияны таппады: ол аяқталды немесе нәтиже енді сақталмайды.",
         "Әрекетті қайта бастаңыз."),
        ("The operation has already finished", "PrivacyGuard could not find this operation: it ended or its result "
         "is no longer kept.", "Start the action again."),
    ),
    "VAULT_UNAVAILABLE": _e(
        ("Хранилище PrivacyGuard недоступно", "Файлы хранилища повреждены или к ним нет доступа.",
         "Откройте «Настройки» и нажмите «Проверить»."),
        ("PrivacyGuard қоймасы қолжетімсіз", "Қойма файлдары бүлінген немесе оларға қолжетім жоқ.",
         "«Баптаулар» бөлімін ашып, «Тексеру» түймесін басыңыз."),
        ("The PrivacyGuard store is unavailable", "The store files are damaged or cannot be accessed.",
         "Open Settings and choose Check."),
    ),
    "VAULT_RECORD_NEWER": _e(
        ("Документ защищён более новой версией PrivacyGuard",
         "Эта версия старше той, что защитила документ, и не может вернуть его значения. Они сохранены.",
         "Установите версию PrivacyGuard, которой защищён документ, или более новую и повторите."),
        ("Құжат PrivacyGuard-тың жаңарақ нұсқасымен қорғалған",
         "Бұл нұсқа құжатты қорғаған нұсқадан ескі, сондықтан оның мәндерін қайтара алмайды. Мәндер сақталған.",
         "Құжатты қорғаған PrivacyGuard нұсқасын немесе одан жаңасын орнатып, қайталаңыз."),
        ("The document was protected by a newer PrivacyGuard",
         "This version is older than the one that protected the document and cannot return its values. "
         "They are kept.", "Install the PrivacyGuard version that protected the document, or a newer one, "
         "and try again."),
    ),
    "AUDIT_UNAVAILABLE": _e(
        ("Журнал операций недоступен",
         "Восстановление записывается в журнал до показа данных. Записать не удалось, поэтому данные не показаны.",
         "Проверьте место на диске и повторите. Если ошибка повторяется, откройте «Настройки» и нажмите «Проверить»."),
        ("Операциялар журналы қолжетімсіз",
         "Қалпына келтіру деректер көрсетілмес бұрын журналға жазылады. Жазу мүмкін болмады, сондықтан деректер "
         "көрсетілмеді.", "Дискідегі орынды тексеріп, қайталаңыз. Қате қайталанса, «Баптаулар» → «Тексеру»."),
        ("The operations log is unavailable",
         "Restoration is recorded before data is shown. The record could not be written, so nothing was shown.",
         "Check the free disk space and try again. If it repeats, open Settings and choose Check."),
    ),
    "ORG_DRAFT_INVALID": _e(
        ("В черновике политики есть ошибка",
         "Одно из полей заполнено так, что политику нельзя сохранить. Например, код политики пишется латинскими "
         "строчными буквами, цифрами и знаком _ и начинается с буквы.",
         "Исправьте поле и сохраните черновик снова. Установленная политика при этом не меняется."),
        ("Саясат жобасында қате бар",
         "Өрістердің бірі саясатты сақтауға болмайтындай толтырылған. Мысалы, саясат коды латынның кіші "
         "әріптерімен, цифрлармен және _ белгісімен жазылып, әріптен басталады.",
         "Өрісті түзетіп, жобаны қайта сақтаңыз. Орнатылған саясат өзгермейді."),
        ("The policy draft has an error",
         "One of the fields is filled in so that the policy cannot be saved. For example, the policy code uses "
         "lower-case Latin letters, digits and _ and starts with a letter.",
         "Correct the field and save the draft again. The installed policy does not change."),
    ),
    "ORG_POLICY_INVALID": _e(
        ("Политика организации повреждена",
         "Файл политики защиты не прошёл проверку. Без действующей политики PrivacyGuard не обрабатывает документы.",
         _POLICY_FIX[0]),
        ("Ұйым саясаты бүлінген",
         "Қорғау саясатының файлы тексеруден өтпеді. Жарамды саясатсыз PrivacyGuard құжаттарды өңдемейді.",
         _POLICY_FIX[1]),
        ("The organization policy is damaged",
         "The protection policy file failed validation. Without a valid policy PrivacyGuard does not process "
         "documents.", _POLICY_FIX[2]),
    ),
    "ORG_POLICY_UNTRUSTED": _e(
        ("Политику организации могли изменить",
         "Файл политики или его папку может изменять не только администратор, поэтому PrivacyGuard ему не доверяет.",
         _POLICY_FIX[0]),
        ("Ұйым саясаты өзгертілуі мүмкін",
         "Саясат файлын немесе оның қалтасын әкімшіден басқа адам өзгерте алады, сондықтан PrivacyGuard оған сенбейді.",
         _POLICY_FIX[1]),
        ("The organization policy may have been changed",
         "Someone other than an administrator can change the policy file or its folder, so PrivacyGuard does not "
         "trust it.", _POLICY_FIX[2]),
    ),
    "ORG_POLICY_UNAVAILABLE": _e(
        ("Политика организации не найдена",
         "На этом компьютере назначена политика защиты, но её файл отсутствует или не читается.", _POLICY_FIX[0]),
        ("Ұйым саясаты табылмады",
         "Бұл компьютерге қорғау саясаты тағайындалған, бірақ оның файлы жоқ немесе оқылмайды.", _POLICY_FIX[1]),
        ("The organization policy was not found",
         "A protection policy is assigned to this computer, but its file is missing or unreadable.", _POLICY_FIX[2]),
    ),
    "ORG_POLICY_WEAKENS_LOCKED": _e(
        ("Политика ослабляет обязательную защиту",
         "Номера документов, ИИН, БИН, счета и карты должны скрываться всегда. Политика, которая разрешает их "
         "оставлять, не применяется.", "Сделайте эти категории обязательными."),
        ("Саясат міндетті қорғауды әлсіретеді",
         "Құжат нөмірлері, ЖСН, БСН, шоттар мен карталар әрқашан жасырылуы тиіс. Оларды қалдыруға рұқсат беретін "
         "саясат қолданылмайды.", "Бұл санаттарды міндетті етіңіз."),
        ("The policy weakens mandatory protection",
         "Document numbers, IIN, BIN, accounts and cards must always be hidden. A policy that allows keeping them "
         "is not applied.", "Make these categories mandatory."),
    ),
    "ORG_POLICY_PATTERN_INVALID": _e(
        ("Шаблон поиска не подходит",
         "Шаблон пустой, совпадает с пустым текстом или проверяется слишком долго.",
         "Упростите шаблон и проверьте его на примере."),
        ("Іздеу үлгісі жарамсыз", "Үлгі бос, бос мәтінге сәйкес келеді немесе тым ұзақ тексеріледі.",
         "Үлгіні жеңілдетіп, мысалда тексеріңіз."),
        ("The search pattern cannot be used", "The pattern is empty, matches empty text or takes too long to check.",
         "Simplify the pattern and test it on an example."),
    ),
    "ORG_POLICY_TERM_INVALID": _e(
        ("Термин словаря не подходит",
         "Термин должен содержать от 3 букв или цифр, не больше 8 слов и 200 знаков и не переносить строку.",
         "Исправьте термин и сохраните снова."),
        ("Сөздік термині жарамсыз",
         "Терминде кемінде 3 әріп не сан, 8 сөзден және 200 таңбадан аспауы, жол ауыспауы тиіс.",
         "Терминді түзетіп, қайта сақтаңыз."),
        ("The dictionary term cannot be used",
         "A term needs at least 3 letters or digits, at most 8 words and 200 characters, on one line.",
         "Correct the term and save again."),
    ),
    "ORG_POLICY_TERM_CONFLICT": _e(
        ("Термин записан в двух категориях", "Один и тот же термин нельзя отнести к разным категориям.",
         "Оставьте термин только в одной категории и сохраните снова."),
        ("Термин екі санатта жазылған", "Бір терминді әртүрлі санаттарға жатқызуға болмайды.",
         "Терминді тек бір санатта қалдырып, қайта сақтаңыз."),
        ("A term is listed in two categories", "The same term cannot belong to different categories.",
         "Keep the term in one category only and save again."),
    ),
    "ORG_POLICY_DICTIONARY_TOO_LARGE": _e(
        ("Словарь слишком большой", "В политике может быть не больше 50 000 терминов.",
         "Удалите устаревшие термины или разделите словари по отделам."),
        ("Сөздік тым үлкен", "Саясатта 50 000-нан аспайтын термин болуы мүмкін.",
         "Ескірген терминдерді жойыңыз немесе сөздіктерді бөлімдерге бөліңіз."),
        ("The dictionary is too large", "A policy can hold at most 50,000 terms.",
         "Remove outdated terms or split dictionaries by department."),
    ),
    "ORG_POLICY_MANAGED": _e(
        ("Политикой управляет администратор",
         "На этом компьютере действует политика организации. Изменить её из окна нельзя.",
         "Сохраните политику в файл и передайте её администратору для установки."),
        ("Саясатты әкімші басқарады",
         "Бұл компьютерде ұйым саясаты әрекет етеді. Оны терезеден өзгерту мүмкін емес.",
         "Саясатты файлға сақтап, орнату үшін әкімшіге беріңіз."),
        ("The policy is managed by an administrator",
         "An organization policy is in force on this computer. It cannot be changed from the window.",
         "Save the policy to a file and give it to your administrator to install."),
    ),
    "ORG_GROUP_NOT_FOUND": _e(
        ("Группа Windows не найдена", "Такой группы нет на этом компьютере или в домене.",
         "Введите имя группы так, как оно показано в Windows, или её идентификатор (SID)."),
        ("Windows тобы табылмады", "Мұндай топ бұл компьютерде немесе доменде жоқ.",
         "Топ атауын Windows-та көрсетілгендей немесе оның идентификаторын (SID) енгізіңіз."),
        ("Windows group not found", "There is no such group on this computer or in the domain.",
         "Enter the group name as Windows shows it, or its identifier (SID)."),
    ),
    "ORG_DRAFT_UNAVAILABLE": _e(
        ("Черновик политики недоступен", "Черновик зашифрован для другой учётной записи Windows или повреждён.",
         "Начните новый черновик или импортируйте политику из файла."),
        ("Саясат жобасы қолжетімсіз", "Жоба басқа Windows тіркелгісі үшін шифрланған немесе бүлінген.",
         "Жаңа жоба бастаңыз немесе саясатты файлдан импорттаңыз."),
        ("The policy draft is unavailable", "The draft is encrypted for another Windows account or damaged.",
         "Start a new draft or import a policy from a file."),
    ),
    "ORG_ELEVATION_DECLINED": _e(
        ("Установка политики отменена", "Для установки политики для всех пользователей нужны права администратора.",
         "Повторите и подтвердите запрос Windows или передайте файл политики администратору."),
        ("Саясатты орнату тоқтатылды", "Барлық пайдаланушыларға саясат орнату үшін әкімші құқықтары қажет.",
         "Қайталап, Windows сұрауын растаңыз немесе саясат файлын әкімшіге беріңіз."),
        ("Policy installation was cancelled", "Installing a policy for all users needs administrator rights.",
         "Try again and confirm the Windows prompt, or give the policy file to your administrator."),
    ),
    "BATCH_LIMIT": _e(
        ("Слишком много файлов", "За один раз можно обработать до 300 файлов общим объёмом до 256 МБ.",
         "Разделите папку на несколько частей."),
        ("Файлдар тым көп", "Бір рет 300 файлға дейін, жалпы көлемі 256 МБ-қа дейін өңдеуге болады.",
         "Қалтаны бірнеше бөлікке бөліңіз."),
        ("Too many files", "Up to 300 files with a total of 256 MB can be processed at once.",
         "Split the folder into several parts."),
    ),
    "BATCH_NOT_FOUND": _e(
        ("Пакет больше не доступен",
         "Результаты пакетной обработки хранятся в памяти 15 минут после последнего действия.",
         "Добавьте файлы заново."),
        ("Пакет енді қолжетімсіз", "Пакеттік өңдеу нәтижелері соңғы әрекеттен кейін 15 минут жадта сақталады.",
         "Файлдарды қайта қосыңыз."),
        ("The batch is no longer available", "Batch results stay in memory for 15 minutes after the last action.",
         "Add the files again."),
    ),
    "BATCH_DUPLICATE": _e(
        ("Такой файл уже есть в списке",
         "Содержимое этого файла совпадает с файлом, который уже добавлен. Повторно он не обрабатывается.",
         "Уберите повтор из списка или оставьте его: результат будет только у первого файла."),
        ("Мұндай файл тізімде бар",
         "Бұл файлдың мазмұны бұрын қосылған файлмен бірдей. Ол қайта өңделмейді.",
         "Қайталанған файлды тізімнен алып тастаңыз немесе қалдырыңыз: нәтиже тек бірінші файлда болады."),
        ("This file is already in the list",
         "Its content is the same as a file already added, so it is not processed again.",
         "Remove the repeat from the list or leave it: only the first file gets a result."),
    ),
    "BATCH_EMPTY": _e(
        ("Нечего обрабатывать", "В очереди нет файлов, которые можно проверить.", "Добавьте файлы или папку."),
        ("Өңдейтін ештеңе жоқ", "Кезекте тексеруге болатын файлдар жоқ.", "Файлдар немесе қалта қосыңыз."),
        ("Nothing to process", "The queue has no files that can be checked.", "Add files or a folder."),
    ),
    "FILE_UNREADABLE": _e(
        ("Файл не открывается", "Файл занят другой программой, удалён или к нему нет доступа.",
         "Закройте файл в другой программе и попробуйте снова."),
        ("Файл ашылмайды", "Файлды басқа бағдарлама пайдаланып жатыр, ол жойылған немесе оған қолжетім жоқ.",
         "Файлды басқа бағдарламада жауып, қайталап көріңіз."),
        ("The file cannot be opened", "The file is in use by another program, was deleted or cannot be accessed.",
         "Close the file in the other program and try again."),
    ),
}
_MESSAGES["RESPONSE_INVALID"] = _DEFAULT
_MESSAGES["REVIEW_INVALID"] = _DEFAULT


def explain(code: str, language: str = "ru") -> Explanation:
    entry = _MESSAGES.get(code, _DEFAULT)
    return entry.get(language, entry["ru"])


_ISSUES = {
    "PDF_IMAGE": ("Изображения в PDF (текст на картинках не проверяется)",
                  "PDF ішіндегі суреттер (суреттегі мәтін тексерілмейді)",
                  "Images in the PDF (text in pictures is not checked)"),
    "PDF_SCAN_ONLY": ("Скан без текстового слоя", "Мәтін қабаты жоқ сканерленген бет", "A scan without a text layer"),
    "PDF_MIXED_CONTENT": ("Страница с картинками и текстом", "Суреті мен мәтіні бар бет",
                          "A page with pictures and text"),
    "PDF_ATTACHMENT": ("Вложенные файлы в PDF", "PDF ішіндегі тіркелген файлдар", "Files attached to the PDF"),
    "PDF_FORM": ("Поля формы PDF", "PDF пішін өрістері", "PDF form fields"),
    "PDF_FEATURE_UNSUPPORTED": ("Особые элементы PDF: кривые и наклонные линии, аннотации, слои, прозрачность или "
                                "нестандартные шрифты",
                                "PDF ерекше элементтері: қисықтар мен көлбеу сызықтар, аңдатпалар, қабаттар, "
                                "мөлдірлік немесе стандартты емес қаріптер",
                                "Special PDF elements: curves and diagonal lines, annotations, layers, transparency "
                                "or unusual fonts"),
    "PDF_TEXT_UNVERIFIED": ("Текст PDF, который не удалось однозначно прочитать",
                            "Біржақты оқу мүмкін болмаған PDF мәтіні", "PDF text that could not be read unambiguously"),
    "OFFICE_PART_UNSUPPORTED": ("Рисунки, диаграммы, видео, встроенные объекты или служебные части документа",
                                "Суреттер, диаграммалар, бейне, ендірілген нысандар немесе құжаттың қызметтік бөліктері",
                                "Pictures, charts, video, embedded objects or internal parts of the document"),
    "OFFICE_MARKUP_UNSUPPORTED": ("Особая разметка: записанные исправления, элементы управления, надписи или "
                                  "вложенные объекты",
                                  "Ерекше белгілеу: жазылған түзетулер, басқару элементтері, жазбалар немесе "
                                  "ендірілген нысандар",
                                  "Special markup: tracked changes, content controls, text boxes or embedded objects"),
    "OFFICE_EXTERNAL_RELATIONSHIP": ("Внешние ссылки на другие файлы или сайты",
                                     "Басқа файлдарға немесе сайттарға сыртқы сілтемелер",
                                     "External links to other files or sites"),
    "OFFICE_RELATIONSHIP_UNSUPPORTED": ("Связанные части документа неизвестного типа",
                                        "Белгісіз түрдегі байланысты құжат бөліктері",
                                        "Linked document parts of an unknown type"),
    "FORMULA_UNVERIFIED": ("Формулы Excel, которые PrivacyGuard не может проверить: ссылки на другие файлы, "
                           "сайты или надстройки, редкие функции или повреждённый сохранённый результат",
                           "PrivacyGuard тексере алмайтын Excel формулалары: басқа файлдарға, сайттарға немесе "
                           "қондырмаларға сілтемелер, сирек функциялар немесе бүлінген сақталған нәтиже",
                           "Excel formulas PrivacyGuard cannot check: links to other files, sites or add-ins, rare "
                           "functions, or a damaged stored result"),
}
_UNKNOWN_ISSUE = ("Часть документа неизвестного типа", "Белгісіз түрдегі құжат бөлігі",
                  "A part of the document of an unknown type")


def describe_issue(code: str, language: str = "ru") -> str:
    texts = _ISSUES.get(code, _UNKNOWN_ISSUE)
    return texts[LANGUAGES.index(language) if language in LANGUAGES else 0]


BULK = {
    "ru": {
        "intro": "Маскирование без восстановления. Возможны пропуски. Проверьте копии. Ctrl+C — пауза.",
        "names": "Показывать пути файлов с ошибками", "saved": "Сохранено", "resumed": "Проверено повторно",
        "duplicate": "Повтор", "failed": "Ошибка", "partial": "Неполное покрытие, только TXT", "pending": "Осталось",
        "snapshot": "Прочитано исходных файлов: {}", "unsupported": "Не обрабатываются, формат не поддерживается: {}",
        "temporary": "Не обрабатываются, временные файлы Office: {}", "link": "Не обрабатываются, ссылки: {}",
        "folder": "Недоступные папки: {}. Их документы не защищены.",
        "added": "Добавлены после начала и не защищены: {}. Обработайте их в новую пустую папку.",
        "audit": "Не записано в журнал операций: {}. Проверьте свободное место и доступ к папке данных PrivacyGuard.",
        "complete": "Готово: у каждого документа из списка есть проверенная копия.",
        "listed": "У каждого документа из списка есть проверенная копия, но в папке есть и незащищённые документы.",
        "incomplete": "Не завершено: проверенная копия есть не у всех документов. Для продолжения повторите команду.",
        "paused": "Пауза. Готовые копии сохранены. Для продолжения повторите команду.",
    },
    "kk": {
        "intro": "Қалпына келтіру мүмкін емес. Деректер қалып қоюы мүмкін. Көшірмелерді тексеріңіз. Ctrl+C — кідіріс.",
        "names": "Қатесі бар файлдардың жолын көрсету", "saved": "Сақталды", "resumed": "Қайта тексерілді",
        "duplicate": "Қайталанады", "failed": "Қате", "partial": "Толық қамтылмады, тек TXT", "pending": "Қалды",
        "snapshot": "Оқылған бастапқы файлдар: {}", "unsupported": "Өңделмейді, пішімге қолдау жоқ: {}",
        "temporary": "Өңделмейді, Office уақытша файлдары: {}", "link": "Өңделмейді, сілтемелер: {}",
        "folder": "Қолжетімсіз қалталар: {}. Олардағы құжаттар қорғалмаған.",
        "added": "Басталғаннан кейін қосылған, қорғалмаған: {}. Оларды жаңа бос қалтаға өңдеңіз.",
        "audit": "Операциялар журналына жазылмады: {}. Бос орынды және PrivacyGuard деректер қалтасына қолжетімді тексеріңіз.",
        "complete": "Дайын: тізімдегі әр құжаттың тексерілген көшірмесі бар.",
        "listed": "Тізімдегі әр құжаттың тексерілген көшірмесі бар, бірақ қалтада қорғалмаған құжаттар да бар.",
        "incomplete": "Аяқталмады: тексерілген көшірме барлық құжатта жоқ. Жалғастыру үшін пәрменді қайталаңыз.",
        "paused": "Кідіріс. Дайын көшірмелер сақталды. Жалғастыру үшін пәрменді қайталаңыз.",
    },
    "en": {
        "intro": "Irreversible masking. Detection can miss data. Review copies. Ctrl+C pauses.",
        "names": "Show the paths of files that failed", "saved": "Saved", "resumed": "Rechecked",
        "duplicate": "Duplicate", "failed": "Failed", "partial": "Partial coverage, TXT only", "pending": "Pending",
        "snapshot": "Source files read: {}", "unsupported": "Not processed, unsupported format: {}",
        "temporary": "Not processed, Office temporary files: {}", "link": "Not processed, links: {}",
        "folder": "Folders without access: {}. Their documents are not protected.",
        "added": "Added after the start and not protected: {}. Process them into a new empty folder.",
        "audit": "Entries missing in the operations log: {}. Check free space and access to the PrivacyGuard data folder.",
        "complete": "Complete: every listed document has a verified copy.",
        "listed": "Every listed document has a verified copy, but the folder also holds documents that are not protected.",
        "incomplete": "Not complete: some documents have no verified copy. Repeat the command to resume.",
        "paused": "Paused. Finished copies are saved. Repeat the command to resume.",
    },
}
"""Texts of the folder command. Its first words of a status are read by `evaluation/load_bulk.py`."""

BULK_RUNNING = {
    "ru": "Идёт обработка папки. Окно PrivacyGuard откроется, когда она закончится или будет остановлена (Ctrl+C).",
    "kk": "Қалта өңделіп жатыр. PrivacyGuard терезесі ол аяқталғанда немесе тоқтатылғанда (Ctrl+C) ашылады.",
    "en": "A folder is being processed. The PrivacyGuard window opens after it finishes or is paused (Ctrl+C).",
}

_BULK_ERRORS = {
    "INPUT_INVALID": (
        "Нужны две отдельные существующие папки на локальном диске NTFS, без ссылок. Папка результатов должна быть доступна только вам.",
        "Жергілікті NTFS дискісінде сілтемесіз екі бөлек қалта қажет. Нәтижелер қалтасына тек сіздің қолжетіміңіз болуы керек.",
        "Two separate existing folders on a local NTFS disk without links are needed. Only you may have access to the destination."),
    "BULK_NOT_EMPTY": (
        "Папка результатов не пуста, и в ней нет начатого задания. Выберите новую пустую папку.",
        "Нәтижелер қалтасы бос емес және онда басталған тапсырма жоқ. Жаңа бос қалтаны таңдаңыз.",
        "The destination is not empty and holds no job to resume. Choose a new empty folder."),
    "BULK_NO_FILES": (
        "В папке нет документов поддерживаемых форматов.",
        "Қалтада қолдау көрсетілетін пішімдегі құжаттар жоқ.",
        "The folder has no documents in a supported format."),
    "BULK_SOURCE": (
        "Часть вложенных папок недоступна, поэтому список документов был бы неполным. Дайте доступ или выберите другую папку.",
        "Ішкі қалталардың бір бөлігі қолжетімсіз, сондықтан құжаттар тізімі толық болмас еді. Қолжетім беріңіз немесе басқа қалтаны таңдаңыз.",
        "Some subfolders cannot be opened, so the list of documents would be incomplete. Grant access or choose another folder."),
    "BULK_OTHER_FOLDERS": (
        "Папка результатов принадлежит заданию с другой исходной папкой. Укажите прежнюю или новую пустую папку результатов.",
        "Нәтижелер қалтасы басқа бастапқы қалтасы бар тапсырмаға тиесілі. Бұрынғысын немесе жаңа бос нәтижелер қалтасын көрсетіңіз.",
        "The destination belongs to a job with another source folder. Use that source or a new empty destination."),
    "BULK_OTHER_RULES": (
        "Правила защиты изменились после начала. Верните прежнюю политику и версию или начните в новой пустой папке.",
        "Қорғау ережелері басталғаннан кейін өзгерді. Бұрынғы саясат пен нұсқаны қайтарыңыз немесе жаңа бос қалтада бастаңыз.",
        "The protection rules changed after the start. Restore the earlier policy and version or start in a new empty folder."),
    "BULK_OTHER_LANGUAGE": (
        "Задание начато на другом языке меток. Укажите прежний язык в --language.",
        "Тапсырма белгілердің басқа тілінде басталған. --language ішінде бұрынғы тілді көрсетіңіз.",
        "The job was started with another label language. Pass that language in --language."),
    "BULK_SPACE": (
        "На диске меньше 256 МБ. Обработка остановлена, готовые копии сохранены. Освободите место и повторите команду.",
        "Дискіде 256 МБ-тан аз орын қалды. Өңдеу тоқтатылды, дайын көшірмелер сақталды. Орын босатып, пәрменді қайталаңыз.",
        "Less than 256 MB is free. Processing stopped and finished copies are saved. Free up space and repeat the command."),
    "BULK_IO": (
        "Проверьте права, свободное место и доступ к папкам.",
        "Рұқсаттарды, бос орынды және қалталарға кіруді тексеріңіз.",
        "Check permissions, free space and folder access."),
    "BULK_COPY_KEPT": (
        "Исходного файла уже нет. Его проверенная копия сохранена.",
        "Бастапқы файл енді жоқ. Оның тексерілген көшірмесі сақталған.",
        "The source file is gone. Its verified copy is kept."),
    "SOURCE_MISSING": (
        "Исходного файла нет, и копия не создана. Верните файл на прежнее место и повторите команду.",
        "Бастапқы файл жоқ, көшірме жасалмады. Файлды бұрынғы орнына қайтарып, пәрменді қайталаңыз.",
        "The source file is gone and has no copy. Put it back in its place and repeat the command."),
    "SOURCE_CHANGED": (
        "Файл изменился после начала, новая версия не защищена. Верните прежнюю версию или обработайте новую в другую папку.",
        "Файл басталғаннан кейін өзгерді, жаңа нұсқасы қорғалмаған. Бұрынғы нұсқаны қайтарыңыз немесе жаңасын басқа қалтаға өңдеңіз.",
        "The file changed after the start and its new version is not protected. Restore it or process the new version into another folder."),
    "SOURCE_EMPTY": (
        "Файл пустой, копия не создана. Замените его или уберите из папки.",
        "Файл бос, көшірме жасалмады. Оны ауыстырыңыз немесе қалтадан алып тастаңыз.",
        "The file is empty and has no copy. Replace it or take it out of the folder."),
    "SOURCE_LINK": (
        "Вместо файла или папки стоит ссылка. По ссылкам PrivacyGuard не читает.",
        "Файлдың немесе қалтаның орнында сілтеме тұр. PrivacyGuard сілтемелер арқылы оқымайды.",
        "A link stands in place of the file or its folder. PrivacyGuard does not read through links."),
    "OUTPUT_UNVERIFIED": (
        "Копия не прошла проверку. Переместите её из папки результатов и повторите команду.",
        "Көшірме тексеруден өтпеді. Оны нәтижелер қалтасынан жылжытып, пәрменді қайталаңыз.",
        "Copy failed verification. Move it out of the destination and retry."),
    "BATCH_LIMIT": (
        "Слишком много файлов или папок. Разделите их на группы до 100 000 документов.",
        "Файлдар немесе қалталар тым көп. Әр топқа 100 000 құжаттан асырмай бөліңіз.",
        "Too many files or folders. Split into groups of up to 100,000 documents."),
    "RESOURCE_LIMIT": (
        "Документ больше 64 МБ или в нём слишком много элементов. Разделите его на части.",
        "Құжат 64 МБ-тан үлкен немесе онда элементтер тым көп. Оны бөліктерге бөліңіз.",
        "The document is larger than 64 MB or has too many elements. Split it into parts."),
    "PARSER_TIMEOUT": (
        "Чтение или запись заняли слишком много времени. Повторите команду, когда компьютер свободнее. Если ошибка повторится, разделите документ.",
        "Оқу немесе жазу тым ұзаққа созылды. Компьютер бос кезде пәрменді қайталаңыз. Қате қайталанса, құжатты бөліңіз.",
        "Reading or writing took too long. Repeat the command when the computer is less busy. If it fails again, split the document."),
    "APP_BUSY": (
        "PrivacyGuard уже работает. Закройте окно, подождите две минуты и повторите команду.",
        "PrivacyGuard жұмыс істеп тұр. Терезені жауып, екі минут күтіп, пәрменді қайталаңыз.",
        "PrivacyGuard is already running. Close its window, wait two minutes and repeat the command."),
    "VAULT_INTEGRITY": (
        "Журнал задания повреждён. Готовые копии не изменены. Начните в новой пустой папке.",
        "Тапсырма журналы бүлінген. Дайын көшірмелер өзгерген жоқ. Жаңа бос қалтада бастаңыз.",
        "The job's journal is damaged. Finished copies are unchanged. Start in a new empty folder."),
}


def bulk_error(code: str, language: str) -> str:
    if code in _BULK_ERRORS:
        return _BULK_ERRORS[code][LANGUAGES.index(language)]
    message = explain(code, language)
    return f"{message.title}. {message.detail} {message.action}"
