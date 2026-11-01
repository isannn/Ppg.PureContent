# FR-009: технический план

## Подход

Тонкая фича: агрегационные SQL-запросы в `db.py` + команды в
`cli.py`. Новый модуль `purecontent/ops.py` для сборки отчёта и
retry-логики — чистый, без сети.

### db.py — новые helpers

- `status_matrix(conn)` — `SELECT kind, status, COUNT(*) FROM
  items GROUP BY kind, status` → dict[(kind,status)→count].
- `chunk_counts(conn)` — `SELECT kind, COUNT(*) FROM chunks
  GROUP BY kind`.
- `recent_runs(conn, limit)` — `SELECT id, kind, status,
  started_at, finished_at, stats, error FROM runs ORDER BY id DESC
  LIMIT %s`.
- `top_failed_items(conn, limit)` — `SELECT id, kind, title, meta
  FROM items WHERE status IN ('failed','needs_ocr') ORDER BY id
  DESC LIMIT %s` → по meta.*.error достаём stage+error на
  Python-стороне.
- `retry_items(conn, kind, source_id, item_id, stage, dry)` —
  `UPDATE items SET status='new', meta = meta - <keys> WHERE
  status IN ('failed','needs_ocr') AND <scope>`; возврат COUNT(*).
  Stage-ключи: `transcript`, `frames`, `extract`, `summary` →
  `meta - ARRAY[k]`; без stage — удаляем все известные error-ключи.
- `close_stale_runs(conn, hours)` — `UPDATE runs SET status='error',
  finished_at=now(), error='stale run auto-closed' WHERE
  status='running' AND started_at < now() - interval %s` → count;
  вызывается из `run_start` перед вставкой.
- `list_runs(conn, kind, status, limit)` — фильтруемый список.

### ops.py

- `build_status_report(conn) -> str` — собирает матрицу/каунты/
  runs/failed в читаемый текст (табличный формат через табуляции,
  как в `sources list`).
- `run_retry(conn, kind, source_id, item_id, stage, dry) ->
  (count, ids)` — обёртка над `retry_items`; dry — только
  `SELECT COUNT(*) + ids`.

### cli.py

- `status` — заменяем тело на `ops.build_status_report` (БД
  требуется, как и раньше).
- `retry [--kind][--source][--item][--stage][--dry]` →
  `ops.run_retry`.
- `runs list [--kind][--status][--limit]` + `runs cleanup [--hours]` —
  новый subparser.

### run_start-интеграция

В `db.run_start` перед INSERT: `close_stale_runs(conn,
STALE_HOURS=2)` — не коммитит отдельно (использует текущую tx
run_start'а).

## Затрагиваемые компоненты

```
purecontent/
├── ops.py               # build_status_report, run_retry
├── db.py                # +status_matrix, chunk_counts, recent_runs,
│                        #  top_failed_items, retry_items,
│                        #  close_stale_runs, list_runs; run_start hook
├── cli.py               # status rewrite, +retry, +runs
tests/
└── test_ops.py          # build_status_report на фейковых данных,
                        #  парсинг retry/runs аргументов
```

## Зависимости / риски

- Новых зависимостей нет.
- run_start-hook: закрытие stale-runs в той же tx — при фейле
  основного SQL не ломает прогон (UPDATE до INSERT).
- Stage-ключи должны совпадать с тем, что пишут fail_item/
  fail_item_frames/fail_item_extract — проверить при реализации
  (`transcript`, `frames`, `extract`, `summary` — сверю с кодом).
