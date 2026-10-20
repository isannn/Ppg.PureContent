# FR-001: технический план

## Подход

Плоская структура как у Ppg.TeleCoder/Py.*: пакет `purecontent/` + тонкий
`main.py`. Точка входа — `python -m purecontent` (через `__main__.py` →
`cli.main()`), CLI на argparse с сабкомандами — каркас под команды будущих
фич (`sources add`, `scan-library`, `export` …).

Конфиг — dataclass `Config` в `config.py`, грузится из `.env` +
переменных окружения (python-dotenv). Подключение к БД — psycopg3,
ленивое: `get_conn()` зовётся только внутри команд, которым БД нужна.

`init-db` читает `db/schema.sql` и выполняет целиком
(`conn.execute(script)` — psycopg умеет multi-statement). Все DDL
идемпотентны (`IF NOT EXISTS`). `status` — `SELECT 1`, список таблиц из
`information_schema` + `COUNT(*)` по каждой.

Схема (решения против спеки): у `media` unique `(item_id, path)` — путь
уже уникален в рамках item, `(kind,t_ms,path)` избыточен. PK — `bigint
GENERATED ALWAYS AS IDENTITY`; FK `ON DELETE CASCADE` вниз по дереву
(source→items→chunks/media/summaries), `runs.source_id/item_id` —
`SET NULL` (аудит переживает удаление источника). Enum'ы — `text` с
комментарием в схеме, без CHECK-ограничений (гибче на старте).

Git: `git init` → initial commit в `main` (AGENTS.md, .gitignore,
README.md) → `dev` → `features/FR-001-bootstrap-catalog` от `dev`;
spec/plan/tasks коммитятся в ветку фичи первыми (SDD).

## Затрагиваемые компоненты

```
Ppg.PureContent/
├── .gitignore              # .env, .venv/, media/, logs/, __pycache__, *.egg-info
├── .env.example            # плейсхолдеры всех env-переменных
├── AGENTS.md               # из templates/ TeleCoder, заполнен под PC
├── README.md               # назначение, prereqs, создание БД, команды
├── requirements.txt        # psycopg[binary]>=3.2, python-dotenv>=1.0, pytest
├── main.py                 # thin entry → purecontent.cli.main()
├── purecontent/
│   ├── __init__.py         # __version__
│   ├── __main__.py         # sys.exit(cli.main())
│   ├── cli.py              # argparse: init-db, status; код возврата
│   ├── config.py           # Config dataclass + load_config() (dotenv)
│   ├── db.py               # get_conn(), init_db(schema_path), db_status()
│   ├── log.py              # setup_logging(): console + rotating file
│   ├── ingest/__init__.py      # пустой — FR-002+
│   ├── extract/__init__.py     # пустой — FR-003+
│   └── summarize/__init__.py   # пустой — FR-005+
├── db/schema.sql           # sources/items/chunks/media/summaries/runs + индексы
├── tests/test_smoke.py     # импорт пакета, defaults конфига, парсинг CLI
└── specs/FR-001-bootstrap-catalog/{spec,plan,tasks}.md
```

## Зависимости

- `psycopg[binary] >= 3.2` — PG-драйвер (binary wheel, без компиляции)
- `python-dotenv >= 1.0` — `.env`
- `pytest >= 8` — smoke-тесты (БД не нужна)
- Центральный Postgres (`postgres-central-srv`, :5433) — `db_purecontent`
  и роль создаются админом один раз (инструкция в README); нужен только
  для ручной проверки AC-1/AC-2, не для pytest.
- Python 3.11+ — проверить `python --version` в task-1.

## Риски / открытые вопросы

- Центральный PG может быть выключен → AC-1/AC-2 проверяем когда поднят
  (`docker compose up -d` в `D:\projects\selfhosted\postgres`); в spec
  это зафиксировано, pytest от PG не зависит.
- `db_purecontent`/роль `purecontent` — надо создать вручную до первого
  `init-db` (шаг в README; сделаю сам, если PG поднят и есть креды).
- Имя ветки/ключа Jira: карточка фичи — `PC-1`, сабтаски под task-N
  создаются после tasks.md.
