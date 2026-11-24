# PrivacyGuard для разработчиков

[README](../../README.md) · [Архитектура](../ARCHITECTURE.md) · [Модель безопасности](../security-model.md) · [Качество](../quality/README.md)

Версия 1.0 даёт один стабильный программный интерфейс — `privacyguard.protection.Workspace`. Его же использует окно приложения. Низкоуровневые модули (`detection`, `policies`, `ingestion`, `vault`, `llm_gateway`, `batch`) сохранены и описаны в [архитектуре](../ARCHITECTURE.md).

## Подключение

PrivacyGuard — локальная библиотека Python 3.12. Сетевого API нет, и это сделано намеренно: документы и ключи не покидают доверенный процесс.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test]"
```

Документы разбираются только в изолированном рабочем процессе. Подойдёт один из двух вариантов:

| Изоляция | Как получить | Когда |
| --- | --- | --- |
| Windows AppContainer | Установить программу [установщиком](../admin/deployment.md) и указать `PRIVACYGUARD_RUNTIME=%LOCALAPPDATA%\Programs\PrivacyGuard\runtime` или запускать код установленным `runtime\python.exe -I` | Обычный рабочий профиль Windows |
| Linux Docker | Собрать `containers/parser.Dockerfile`, передать ID образа в `ParserSandbox` или `PRIVACYGUARD_PARSER_IMAGE` | Серверы, CI с Docker |

`privacyguard.app.launch.find_sandbox()` выбирает доступный вариант. Без песочницы анализ документов невозможен: это проверяемое ограничение, а не настройка.

## Сценарий целиком

Рабочий пример: [examples/protect_file.py](../../examples/protect_file.py). Его проверяет тест `test_developer_example_runs`.

```python
from pathlib import Path
from privacyguard.app.launch import find_sandbox
from privacyguard.protection import Workspace, ProtectionError

workspace = Workspace(Path(r"C:\path\to\private-data"), find_sandbox()[0])
session = workspace.analyze("contract.docx", Path("contract.docx").read_bytes())
for item in session.items.values():
    print(item.item_id, item.entity_type, item.confidence, item.locked, len(item.occurrences))

workspace.add_manual(session.session_id, "Жанар Ибраева", "PERSON")    # Пропуск, найденный человеком.
keep = frozenset(i.item_id for i in session.items.values() if i.entity_type == "ORGANIZATION")
output = workspace.protect(session.session_id, kept=keep, reversible=True)
Path(output.name).write_bytes(output.content)                         # «contract (защищено).docx»

restored = workspace.restore(output.name, output.content)              # Нужна запись в истории.
text, count = workspace.restore_text("Позвоните [ИМЯ-1]", output.record_id)
```

## Что передавать и что получать

| Метод | Вход | Результат |
| --- | --- | --- |
| `analyze(name, blob)` | Имя файла (по расширению выбирается формат) и байты до 16 МБ | `Session`: `items` — уникальные пары «категория + значение» со всеми вхождениями, `complete`, `issues` (коды непроверенных частей), `notes` |
| `analyze_text(text)` | Строка | `Session` формата TXT |
| `preview(session_id)` | — | Список читаемых элементов с диапазонами отметок, до 3 000 |
| `add_manual(session_id, text, category)` | Точный фрагмент и категория из `privacyguard.categories.CATEGORIES` | Новый `Item` со всеми вхождениями, не пересекающимися с уже найденным |
| `protect(session_id, kept=..., reversible=..., text_only=...)` | `kept` — `item_id`, которые нужно оставить открытыми | `Output(name, media_type, content, summary, record_id)`. Для неполного документа — только проверенный TXT |
| `restore(name, blob, record_id=None)` | Защищённый DOCX, XLSX, CSV или TXT | `Output` с исходными значениями. Запись истории ищется по SHA-256 файла или передаётся явно |
| `restore_text(text, record_id)` | Текст с метками | `(текст, число восстановленных меток)` |
| `history()`, `forget(record_id)` | — | Список записей. `forget` уничтожает ключи записи в Vault |

`Item.source` равен `detector` (Presidio и правила PrivacyGuard), `column` (предложение по заголовку столбца, становится защитой только после проверки человеком) или `manual`. Поле `locked=True` означает, что значение нельзя оставить открытым.

## Ошибки

Все отказы — `ProtectionError` со стабильным `code` и без содержимого документа. `privacyguard.messages.explain(code)` возвращает заголовок, объяснение и действие на русском. Основные коды:

| Код | Когда |
| --- | --- |
| `FILE_TYPE_UNSUPPORTED`, `FORMAT_INVALID`, `INPUT_INVALID`, `OFFICE_ENCRYPTED_OR_LEGACY`, `PDF_ENCRYPTED` | Файл нельзя принять |
| `RESOURCE_LIMIT`, `PARSER_TIMEOUT` | Превышены лимиты: 16 МБ, 150 000 элементов, 384 МБ памяти и 12 с CPU рабочего процесса |
| `SANDBOX_UNAVAILABLE`, `PARSER_FAILED`, `RESPONSE_INVALID` | Изолированный процесс не запустился, не подтвердил ограничения или вернул недопустимый ответ |
| `ENCODING_INVALID`, `CSV_DIALECT_AMBIGUOUS`, `CSV_STRUCTURE_INVALID` | Текст или таблица неоднозначны |
| `REVIEW_LOCKED`, `REVIEW_OVERLAP`, `REVIEW_INVALID`, `MANUAL_NOT_FOUND` | Решение проверяющего нарушает политику |
| `OUTPUT_UNSUPPORTED` | Найденное значение стоит в элементе, который писатель не изменяет. Используйте `text_only=True` |
| `OUTPUT_UNVERIFIED` | Повторное извлечение результата не совпало с ожиданием. Файл не выдаётся, ключи записи уничтожаются |
| `RESTORE_NOT_FOUND`, `RESTORE_NO_LABELS`, `RESTORE_PDF`, `AUTH_SCOPE_INVALID`, `KEY_UNAVAILABLE` | Восстановление невозможно |
| `SESSION_EXPIRED` | Сеанс старше 30 минут без обращений |

## Гарантии и ограничения безопасности

- Документ разбирается и записывается только в изолированном процессе. Результат записи считается недоверенным, пока повторное извлечение в новом процессе не совпадёт с ожидаемым текстом каждого элемента. Для PDF сверяется отсутствие скрытых фрагментов на странице.
- Неполное покрытие (картинки, формулы, вложения, неизвестные части) запрещает выдачу файла в исходном формате и обратимую защиту.
- Обратимые метки создаёт только `Vault.tokenize` по проверенному анализу. Ключи хранятся с DPAPI текущей учётной записи. Публичного метода «прочитать Vault» нет. Восстановление идёт через `restore`/`restore_text` с проверкой прав области и срока.
- Решение человека проходит через `ingestion.apply_review` и политику `detection.v5`. Проверка подтверждает точный диапазон одной категории, но не может открыть значения заблокированных категорий.
- Внешняя отправка документов из `Workspace` отсутствует. Исторический `LLMGateway` с mock-провайдером закрыт для реальных маршрутов, облачный допуск — `BLOCK` (см. [состояние](../STATE.md)).
- Ошибки, история и журнал не содержат значений. Имена файлов в истории шифруются DPAPI.

## Окно приложения

`python -m privacyguard.app` поднимает HTTP-сервер только на `127.0.0.1` со случайным портом и открывает окно Edge в режиме приложения. Каждый запрос `/api/*` требует заголовок `X-PrivacyGuard-Token` со случайным ключом запуска. Ключ передаётся окну во фрагменте URL. Сервер проверяет `Host` и `Origin`, запрещает кэширование и встроенные скрипты (CSP). Это внутренний интерфейс окна, а не API для интеграций: он меняется вместе с интерфейсом.

## Расширение распознавания

Новые форматы идентификаторов добавляются правилом `privacyguard.detection_rules.Rule` с валидатором или распознавателем Presidio в `detection.PRESIDIO_RULES`. Затем:

1. Добавьте категорию с понятным названием в `privacyguard/categories.py`. Тест `test_every_detected_category_has_a_plain_name` проверит это.
2. Покройте правило модульными тестами формы и контрольной суммы. Они проверяют корректность, но не являются доказательством качества.
3. Измерьте качество на реальном размеченном наборе: добавьте его в `evaluation/datasets.json` с лицензией, SHA-256 и ролью `held_out`, затем запустите `python evaluation/real_data.py`. Синтетические наборы в реестр не принимаются.
4. Сравните результат с предыдущим отчётом в `docs/quality/real-data.json` и опишите изменение в [STATE](../STATE.md).

Тесты: `python -m pytest`. Тесты реального AppContainer запускаются при заданном `PRIVACYGUARD_RUNTIME`, тесты Docker — при `PRIVACYGUARD_TEST_IMAGE`.
