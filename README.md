# PrivacyGuard AI

Локальный шлюз между конфиденциальными документами и внешними ИИ-агентами. Проектная цепочка включает извлечение, rule-based детекцию, псевдонимизацию, локальные вычисления и контролируемое восстановление. Текущая версия содержит архитектуру и Python-фундамент. Статус модулей и подтверждённые проверки ведутся в [STATE](docs/STATE.md).

## Установка и тесты

Требуется Python 3.12 или новее. Пример для PowerShell из корня проекта.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[test]'
.\.venv\Scripts\python.exe -m pytest
```

## Локальный запуск Python-фундамента

```powershell
.\.venv\Scripts\python.exe -c "from privacyguard.segments import Segment; print(Segment('demo', 'Пример').read_span(0, 6))"
```

Пример выводит `Пример`. Текущий этап предоставляет библиотечный контракт сегмента. API, UI, Presidio и внешний шлюз появятся на этапах дорожной карты.

## Документы

- [Архитектура](docs/ARCHITECTURE.md) и [C4-модель](docs/workspace.dsl).
- [Дорожная карта](docs/ROADMAP.md) и [журнал состояния](docs/STATE.md).
- [Критерии качества](docs/QUALITY.md).
- [Правила работы агента](AGENTS.md).
