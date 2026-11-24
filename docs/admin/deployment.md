# Установка и обслуживание PrivacyGuard

[README](../../README.md) · [Модель безопасности](../security-model.md)

## Что делает установщик

`Установить PrivacyGuard.cmd` запускает `installer\install.ps1` для текущего пользователя, без прав администратора:

1. Проверяет Windows 10/11 x64, 800 МБ свободного места и то, что программа не запущена.
2. Скачивает `python-3.12.10-embed-amd64.zip` с python.org и `pip-26.3` с PyPI. Оба файла проверяются по SHA-256, записанным в скрипте.
3. Ставит 58 пакетов из `installer\requirements.lock` в режиме `--require-hashes --only-binary=:all: --no-deps`. Каждый пакет проверяется по SHA-256, исходники не собираются.
4. Копирует `src\privacyguard` в `runtime\Lib\site-packages`.
5. Создаёт профиль AppContainer `PrivacyGuard.DocumentWorker` и выдаёт его SID только чтение и запуск папки программы (`icacls … (OI)(CI)RX`). К остальным файлам у рабочего процесса доступа нет.
6. Запускает `python -m privacyguard.doctor`. При неудачной самопроверке установка прерывается, а прежняя версия остаётся на месте.
7. Заменяет прежнюю версию, создаёт ярлыки на рабочем столе и в «Пуске» и запись в «Приложения и возможности» (HKCU).

Размер установки — около 305 МБ. Измеренное время на тестовом компьютере — 4 мин 13 с с загрузкой из интернета.

## Параметры

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File installer\install.ps1 -InstallDir D:\Apps\PrivacyGuard
```

| Параметр | Назначение |
| --- | --- |
| `-InstallDir` | Папка программы. По умолчанию `%LOCALAPPDATA%\Programs\PrivacyGuard` |
| `-WheelDir` | Установка без интернета из подготовленной папки |
| `-NoShortcuts` | Без ярлыков, записи в «Приложения и возможности» и автозапуска, например для проверочной установки |
| `-NoLaunch` | Не открывать программу после установки |

## Установка без интернета

На компьютере с интернетом подготовьте папку:

```powershell
python -m pip download --only-binary=:all: --platform win_amd64 --python-version 3.12 --implementation cp --abi cp312 --no-deps -r installer\requirements.lock -d offline
```

Добавьте в эту папку `python-3.12.10-embed-amd64.zip` и `pip-26.3-py3-none-any.whl`, затем перенесите её и запустите:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File installer\install.ps1 -WheelDir E:\offline
```

Контрольные суммы проверяются и при установке без интернета.

## Данные и права

| Путь | Содержимое | Доступ |
| --- | --- | --- |
| `%LOCALAPPDATA%\Programs\PrivacyGuard\runtime` | Python, пакеты, PrivacyGuard, маркер `privacyguard-runtime.json` | Пользователь; AppContainer — только чтение |
| `%LOCALAPPDATA%\PrivacyGuard\data\vault` | `authority.db`, `data.db` (шифрование AES-GCM), ключи `keys\*.dpapi` (DPAPI пользователя) | Только пользователь |
| `%LOCALAPPDATA%\PrivacyGuard\data\history.db` | Записи истории: SHA-256 выданного файла, сроки, зашифрованные DPAPI имя и карта меток | Только пользователь |
| `%LOCALAPPDATA%\PrivacyGuard\window` | Профиль окна Edge. Ответы программы не кэшируются | Только пользователь |

Резервная копия ключей восстановления работает только в той же учётной записи Windows: DPAPI привязан к пользователю. Ключи хранятся 365 дней, затем удаляются при следующем запуске.

## Диагностика

- В программе: «Помощь» → «Проверить».
- В консоли: `"%LOCALAPPDATA%\Programs\PrivacyGuard\runtime\python.exe" -I -m privacyguard.doctor`. Код 0 — всё готово.

| Проблема | Причина и решение |
| --- | --- |
| «Изолированная среда — проблема» | Права папки программы сброшены, например после копирования. Запустите установщик ещё раз |
| «Хранилище восстановления — проблема» | Файлы Vault повреждены или принадлежат другой учётной записи. Войдите под нужной учётной записью; при повреждении удалите `%LOCALAPPDATA%\PrivacyGuard\data` (восстановление старых файлов станет невозможным) |
| Окно не открывается | Нет Microsoft Edge: программа откроется в браузере по умолчанию. Если не открывается ничего, запустите `runtime\python.exe -I -m privacyguard.app --no-window` и откройте выведенный адрес |
| SmartScreen блокирует `.cmd` | Файл скачан из интернета. «Подробнее» → «Выполнить в любом случае» или «Свойства» → «Разблокировать» |

## Удаление

«Параметры Windows» → «Приложения» → PrivacyGuard → «Удалить» или `installer\uninstall.ps1`. Скрипт удаляет ярлыки, запись реестра, профиль AppContainer и папку программы. Ключи восстановления удаляются только после подтверждения или с параметром `-RemoveData`.

## Docker-профиль

Для серверных сценариев и `LocalBatch` поддерживается изоляция в Linux Docker: `containers/parser.Dockerfile`, параметры в [stage4-documents.md](../stage4-documents.md). Окно приложения использует Docker, если задан `PRIVACYGUARD_PARSER_IMAGE`, а установленной среды AppContainer нет.
