# PrivacyGuard AI

Локальный шлюз для обработки конфиденциальных документов и безопасного взаимодействия с моделью. Текущая версия извлекает PDF, DOCX, XLSX и CSV, применяет детекцию KK/RU/EN, защищает чувствительные значения с помощью локального Vault и выполняет локальные вычисления над зарегистрированными наборами. Статус модулей и результаты проверок ведутся в [STATE](docs/STATE.md).

Профиль выпуска 0.10.1 — доверенная локальная учётная запись Windows, частный каталог Vault, Linux Docker и изолированный mock. Обработка поддерживает документные профили с полным подтверждённым покрытием. Реальные облачные маршруты для документов закрыты. [Качество детекции](docs/detection-quality.md) · [Приёмка 0.10.0](docs/release-acceptance.md)

## Локальный чат

`privacyguard-chat` принимает PDF, DOCX, XLSX или CSV, показывает статус и выдаёт проверенный ответ mock-провайдера. Консоль прекращает ввод вопроса при недоступности режима без эха. С `--restore` значения выданных ссылок восстанавливаются локально при живом праве `RESTORE`. Для запуска нужны приватный каталог Vault и ID локальных Docker-образов парсера и mock. Локальное API проверяет ссылки при выдаче в обоих режимах, включая чтение после перезапуска. [Запуск, формат профиля и контракты](docs/stage7-gateway.md)

## Claude Code и Codex

Обе платформы используют поставляемый skill для подготовки публичного плана. Команда `privacyguard-chat --agent-plan` принимает план в отдельной доверенной консоли, где оператор подтверждает локальную сводку или точное суммирование. У облачного сеанса нет API к PrivacyGuard. [Установка skill, пример и границы доступа](docs/agent-integration.md)

## Установка и тесты

Требуется Python 3.12 или новее. Пример для PowerShell из корня проекта.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -c evaluation/release-requirements.txt -e '.[test]'
.\.venv\Scripts\python.exe -m pytest
```

Установка загружает зависимости Python. Для офлайн-установки заранее подготовьте локальный каталог wheel-файлов и добавьте к команде установки `--no-index --find-links <каталог>`. Для анализа нужны только установленные пакеты. Presidio запускается с `NoOpNlpEngine`, без NLP-моделей и сетевых вызовов. Совместимый Presidio Anonymizer доступен через дополнительную зависимость `.[anonymization]`.

## Локальная детекция

```python
from privacyguard.detection import Detector
from privacyguard.segments import Segment

detector = Detector()
segment = Segment("demo", "Контакт: contact@example.test")
for finding in detector.detect(segment):
    print(finding.entity_type, finding.start, finding.end, finding.rule_id)
```

Детектор возвращает кортеж находок в порядке исходного текста. Смещения `[start, end)` отсчитываются в Unicode code points исходного `Segment`. `Finding` содержит ID сегмента, источник, сведения о правилах и оценку уверенности. Точное исходное значение доступно доверенному коду через `Segment.read_span`. При конфликте `requires_mask=True` отмечает весь диапазон, который нужно маскировать или блокировать, а `evidence` хранит исходные диапазоны всех правил.

| Категории | Формы и ограничения |
| --- | --- |
| `EMAIL_ADDRESS` | Распространённые Unicode-адреса, включая кириллицу и комбинируемые знаки. Проверяются длина в байтах и DNS-форма IDNA-меток. Адреса с quoted local part и адресные литералы вне профиля |
| `PHONE_NUMBER` | `+7` и `8` для KZ/RU, сплошной и ряд сгруппированных международных форм с `+`. Проверяются префикс и длина по метаданным phonenumbers. Национальные формы без однозначного региона остаются сомнительными. Короткие номера и добавочные части вне профиля |
| `KZ_IIN`, `KZ_BIN`, `KZ_IDENTIFIER` | 12 ASCII-цифр. Метка или доверенная схема назначает категорию. Для ИИН и БИН проверяется двухцикловая контрольная цифра. У БИН проверяются месяц и фасеты. У ИИН историческая дата используется как дополнительное свидетельство. Номер без метки остаётся общим сомнительным кандидатом |
| `DOCUMENT_NUMBER` | Номера документов KZ/RU рядом с меткой. Поддерживаются `A12345678`, девять цифр и серия из четырёх цифр с шестизначным номером. Нулевой номер отклоняется, непустая форма остаётся `FORMAT_ONLY` |
| `IBAN_CODE` | Компактный и сгруппированный KZ IBAN. Проверяются длина, числовой код банка и mod 97. IBAN другой страны в явно типизированном поле помечается как сомнительный |
| `PERSON`, `ADDRESS`, `ORGANIZATION` | Ограниченные именные формы и инициалы, адреса с маркером улицы и цифрой, названия организаций в явно подписанных полях |
| `COMMERCIAL_AMOUNT`, `COMMERCIAL_TERMS` | Сумма с валютой или процентом и короткие условия договора при явной метке. Обнаружение суммы не интерпретирует неоднозначный locale |

Общие правила работают во всех режимах. Контекстные метки `kk` включают «аты-жөні», «мекенжай», «ұйым», «өзіндік құн» и «шарт талаптары». `ru` поддерживает «ФИО», «адрес», «компания», «маржа» и «условия договора». `en` поддерживает `full name`, `street address`, `company`, `unit price` и `contract terms`. Контекстные пары «метка и значение» разделяются двоеточием или знаком равенства, заканчиваются переносом строки, точкой с запятой или концом сегмента. По умолчанию `mixed` применяет контекстные правила всех трёх языков. Поддерживаемые формы охватывают казахскую и русскую кириллицу и латиницу. Разбор произвольного повествования вне профиля.

`DetectionContext(field_name=..., header=..., metadata_key=...)` принимает метки из подтверждённой локальной схемы. При совпадении с известным алиасом защищается всё значение поля с сохранением его диапазона. `Detector.scan` возвращает находки, язык, выполненные правила и категории. `Detector.detect` сохраняет контракт. Доверенный код может передать `extra_rules` с именованной группой `value` и детерминированным `validator` либо прежним `checksum`. Контрольная сумма и структура указывают на соответствие формату. Факт выдачи, существование, доставка и принадлежность значения локально не проверяются.

При неверной конфигурации, неподдерживаемом языке, таймауте или сбое распознавателя компонент выбрасывает `DetectionError` со стабильным `code`. Пустой кортеж отражает только отсутствие совпадений в пределах выполненных правил.

## Решения политик и оценка

```python
from privacyguard.detection import DetectionContext
from privacyguard.policies import Channel, PolicyContext, PolicyEngine
from privacyguard.segments import Segment

decision = PolicyEngine().evaluate(
    Segment("demo", "contact@example.test"),
    profile="financial_analysis",
    context=PolicyContext(channel=Channel.LOCAL, access_granted=True),
    detection_context=DetectionContext(metadata_key="email"),
)
print(decision.action)  # TOKENIZE
```

Профили `strict`, `financial_analysis`, `basic_pii` возвращают общий результат и решения по каждому диапазону. Причины кодированы, исходные значения исключены из решений. `TOKENIZE` планирует замену через локальный Vault. Условия `ALLOW` и смысл отчёта покрытия описаны в [политиках](docs/policies.md).

После установки запустите `.\.venv\Scripts\python.exe evaluation/run_stage3.py` из корня. [Отчёт](docs/stage3-evaluation.md) содержит точные метрики по категориям и языкам на зафиксированной синтетической выборке.

## Документы

Соберите worker и получите ID образа в PowerShell. Для Linux Engine требуются cgroup v2 и локальный endpoint.

```powershell
docker build --pull=false --tag privacyguard-parser:0.10.0 --file containers/parser.Dockerfile .
$env:PRIVACYGUARD_PARSER_IMAGE = docker image inspect privacyguard-parser:0.10.0 --format '{{.Id}}'
```

```python
import os

from privacyguard.ingestion import ParserSandbox, analyze_document, ingest_document

sandbox = ParserSandbox(os.environ["PRIVACYGUARD_PARSER_IMAGE"])
document = ingest_document(
    b"field,value\nemail,contact@example.test\n", "csv", sandbox=sandbox, first_row_header=True,
)
analysis = analyze_document(document, access_granted=True)
print(document.complete, analysis.action, analysis.external_action)  # True MASK BLOCK
```

Для интеграционных тестов укажите этот ID в `PRIVACYGUARD_TEST_IMAGE` и запустите pytest. Без ID запускаются тесты извлечения на синтетике и тесты IPC. [Профиль, ограничения и контракт этапа 4](docs/stage4-documents.md).

## Псевдонимизация и восстановление

Доверенный локальный Core регистрирует Scope и права через `VaultAuthority`, передаёт анализ документа в `Vault.tokenize` и выдаёт восстановленные значения через `restore_document` или `restore_fragments`. Следующий пример использует Windows DPAPI. Каталоги должны быть подготовлены для сервисной учётной записи Core, файлы базы при первом запуске отсутствуют.

```python
from pathlib import Path
from time import time

from privacyguard.vault import Permission, Scope, TrustedContext, Vault, VaultAuthority
from privacyguard.vault_keys import WindowsKeyStore

root = Path(r"C:\ProgramData\PrivacyGuard\core")
keys = WindowsKeyStore(root / "keys")
paths = (root / "authority.db", root / "values.db", keys)
authority = VaultAuthority(*paths)
authority.initialize()  # Однократное создание экземпляра.

scope = Scope("tenant", "owner", "session", document.document_id, document.document_version)
epoch = authority.enroll(scope, Permission.TOKENIZE | Permission.RESTORE, expires_at=int(time()) + 900)
context = TrustedContext("tenant", "owner", "session", epoch)
vault = Vault(*paths)
plan = analyze_document(document, access_granted=True, profile="financial_analysis")
projection = vault.tokenize(scope, context, plan)
restored = vault.restore_document(scope, context, projection.projection_id)
```

[Контракты Vault, ротация ключей и восстановление снимков](docs/stage5-vault.md).

## Локальные вычисления

`SecureComputation` исполняет разрешённые операции над фиксированными наборами ячеек. `execute` выдаёт защищённую ссылку. `restore` возвращает Decimal только для одобренной локальной выдачи по текущим правам. [Пример и контракт этапа 6](docs/stage6-computation.md).

## Пакетная обработка

`LocalBatch` принимает упорядоченный манифест локальных PDF, DOCX, XLSX и CSV до 100 000 логических записей. Каждый файл проходит изолированное извлечение, контроль покрытия и политику. Результат содержит счётчики и выдаёт локальные квитанции Vault по мере завершения частей. [Контракт, запуск и измерения этапа 8](docs/stage8-performance.md)

- [Архитектура](docs/ARCHITECTURE.md) и [C4-модель](docs/workspace.dsl).
- [Дорожная карта](docs/ROADMAP.md) и [журнал состояния](docs/STATE.md).
- [Критерии качества](docs/QUALITY.md).
- [Правила работы агента](AGENTS.md).
