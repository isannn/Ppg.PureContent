# FR-010: технический план

## Подход

Новый модуль `purecontent/export.py` — сборка дампа из каталога
(items + дочерние таблицы батчами) и JSON-сериализация. Команда
`export` в `cli.py`. Плюс `db/readonly_role.sql` и `docs/schema.md`.

### export.py

- `fetch_items(conn, item_id, source_id, kind, status, limit) ->
  list[dict]` — items JOIN sources (id, kind, ref) с фильтрами,
  ORDER BY id.
- `fetch_children(conn, item_ids, table) -> dict[int, list]` —
  chunks/summaries/media IN-батчами по 500 ids, группировка по
  item_id, ORDER BY seq.
- `build_dump(items, children) -> dict` — чистая функция:
  `{exported_at, items: [...]}` — тестируется без БД.
- `run_export(conn, args) -> str` — json.dumps(ensure_ascii=False,
  indent=2, default=str для datetime/Decimal/UUID) → stdout или
  `-o FILE`.

### Роль и документация

- `db/readonly_role.sql` — `CREATE ROLE purecontent_ro LOGIN
  PASSWORD 'CHANGEME'`, GRANT CONNECT/USAGE/SELECT на public-
  таблицы + ALTER DEFAULT PRIVILEGES FOR ROLE purecontent;
  комментарий с командой применения (docker exec postgres-
  central-srv psql -U pgadmin -d db_purecontent -f readonly_role.sql).
- `docs/schema.md` — таблицы (sources, items, chunks, media,
  summaries, runs), назначение колонок, enum-значения (item.kind,
  status, source.kind, chunk.kind, summary.level, run.kind),
  примеры запросов для InterviewGrocker/CurriculumNova.

### CLI

`cli.py`: `export` subparser — `--item`, `--source`, `--kind`,
`--status`, `--limit`, `-o FILE`, `--no-chunks`, `--no-summaries`,
`--no-media`. Без runs-аудита (read-only операция — аудит не нужен).

## Затрагиваемые компоненты

```
purecontent/
├── export.py            # fetch_items, fetch_children, build_dump, run_export
├── cli.py               # +export command
db/readonly_role.sql     # purecontent_ro
docs/schema.md           # схема для потребителей
tests/
└── test_export.py       # build_dump, фильтры SQL-генерации, JSON-сериализация
```

## Зависимости / риски

- Новых pip-зависимостей нет.
- Применение роли требует pgadmin — живой AC-2 зависит от наличия
  кредов суперюзера (проверю наличие pgadmin-пароля; если нет —
  скрипт готов к ручному применению, пометим в AC).
- Дамп большого каталога (19k постов) — вся выборка в память за
  батчами; для v1 приемлемо (JSON ~десятки МБ).
