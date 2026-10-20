# AGENTS.md — PureContent

Конституция проекта: обязательные правила для агентов, работающих в этом
репозитории. Разработкой управляет **TeleCoder** (Telegram-бот → devin acp) —
сверяйся с этим файлом в каждой сессии.

## Проект

- Назначение: извлечение контента с видеокурсов/плейлистов YouTube и из книг,
  выжимки по ним; единый каталог-БД `db_purecontent` — источник данных для
  других PPG-систем (InterviewGrocker, CurriculumNova)
- Стек: Python 3.11+, psycopg v3 (PostgreSQL `postgres-central-srv:5433`),
  python-dotenv, argparse CLI; далее yt-dlp + ffmpeg, pdfplumber/ebooklib,
  LLM через Ollama/внешний API по env
- Карточка проекта: `D:\projects\hlam\vscode_agentic_experiments\ppg_projects\PureContent\`
  (описание, индекс фич `features.md`)

## Spec-driven design (обязательно)

Вся работа идёт через спеки в `specs/`:

```
specs/FR-xxx-<slug>/
├── spec.md   — что/зачем: описание, ФТ, НФТ, критерии приёмки
├── plan.md   — как: подход, затрагиваемые файлы, зависимости
└── tasks.md  — декомпозиция на task-N
```

- **Не пиши код без аппрувнутой spec.md** (статус `Approved` в шапке файла).
- Фазы строго по порядку: spec → аппрув → plan → аппрув → tasks → implement.
- Требования поменялись — сначала правь spec.md, потом код. Не молча.
- После мержа фичи `specs/FR-xxx-*/` остаются в репо как документация.

## Git-flow (обязательно)

- `main` — стабильная, `dev` — интеграционная (default). **Никогда не
  коммить напрямую в `main` или `dev`.**
- Ветка фичи: `features/FR-xxx-<slug>` — от `dev`; spec/plan/tasks
  коммитятся в неё первыми.
- Ветка задачи: `tasks/task-N-<slug>` — от ветки фичи. `N` — глобальный
  счётчик задач проекта (смотри существующие ветки и `tasks.md` фич).
- Фича без задач — работа прямо в ветке фичи.
- Мержи только через MR и только снизу вверх:
  `tasks/*` → `features/*` → `dev` → (релиз) `main`.
- Коммиты: `<type>: <что сделано>`, type = feat/fix/refactor/docs/test/chore;
  при необходимости ссылка на `specs/FR-xxx-*/` в теле.

## Код

- Specs/README — на русском (как карточка проекта); docstrings, inline
  comments, help-тексты CLI — только на английском
- `main.py` — тонкий вход (`sys.exit(cli.main())`), логика в пакете
  `purecontent/`; точки роста — `ingest/`, `extract/`, `summarize/`
- `from __future__ import annotations`, type hints
- Конфиг — dataclass `Config` в `purecontent/config.py`, env через
  python-dotenv; секреты и хосты — только из `.env`, без хардкода
- Подключение к БД ленивое: команды, которым БД не нужна, работают без PG;
  ошибки коннекта — понятное сообщение, не traceback
- Тесты: pytest (`tests/`); новая функциональность — с тестами.
  Запуск: `pytest`
- Скриншоты UI-тестов → `_shots/` (TeleCoder перешлёт их в чат).
- Файлы от пользователя → `_inbox/` (не удалять).

## Нефункциональные требования (дефолтные)

- Логирование `logging`: консоль + `logs/purecontent.log` (rotating file),
  уровень из `LOG_LEVEL` (default `INFO`), формат
  `%(asctime)s %(name)s %(levelname)s %(message)s`
- DDL и команды идемпотентны: повторный запуск — no-op без ошибок
- `.env` и секреты не коммитятся; `.env.example` — с плейсхолдерами
- `PC_PROXY` (socks5, для YouTube) опционален: пусто = прямое соединение

## Jira

- Фича = epic/story `PC-N`, задача = subtask. Статусы карточек двигает
  TeleCoder вместе с MR — вручную не трогать.

## Полезное

- Долговременная память проекта: `memory/<chat>/<project>.md` в
  `Ppg.TeleCoder`; устойчивые факты пиши через `mcp__memory__*`.
- Билд/запуск: `.venv\Scripts\python.exe -m purecontent <command>`
  (после `pip install -r requirements.txt`)
