# FR-008: технический план

## Подход

Новый модуль `purecontent/ingest/subscope.py` — читает `db_subscope`
(sources+posts), мапит в catalog. Две коннекции: source-conn
(`SUBSCOPE_CONN`, read-only) + catalog-conn (`PG_CONN`). БД-helpers
в `db.py`, команда `import subscope` в `cli.py`, `subscope_conn` в
`config.py`.

### ingest/subscope.py

- `fetch_sources(sconn, source_id) -> list[dict]` — `SELECT id,
  type, username, title, participants FROM sources WHERE enabled
  AND type IN ('channel','group')` (+ `AND id=%s` при фильтре).
- `fetch_posts(sconn, tg_source_id) -> Iterator[dict]` — server-side
  cursor батчами 1000: `SELECT msg_id, date, text, views,
  reply_to_msg_id, grouped_id, media FROM posts WHERE source_id=%s
  ORDER BY msg_id`.
- `map_source(tg) -> (ref, title, meta)` — ref = `@username` или
  `str(tg.id)`; meta {type, username, participants}.
- `map_post(post) -> item dict` — ext_id=str(msg_id), title=первая
  непустая строка текста (обрезка 120) или `post <msg_id>`,
  author=None (заполняет title канала на уровне source), lang=None,
  published_at=date, meta {msg_id, grouped_id, views,
  reply_to_msg_id, media}.
- `run_import(cconn, sconn, source_id)` — per tg-source:
  `run_start('import')` → fetch_sources → upsert_source →
  `existing_ext_ids` diff → insert items + chunk seq=0 (батчи 500)
  → `run_finish(stats)`; `last_seen_at` обновляется.

### БД (db.py)

- `insert_post_items(conn, source_id, rows)` — `kind='post'`
  + поля published_at/meta; `ON CONFLICT DO NOTHING`, батчи 500.
- `insert_post_chunks(conn, item_map)` — chunks `kind='post_text'`
  seq=0 для вставленных items: нужен маппинг ext_id→item_id —
  `SELECT id, ext_id FROM items WHERE source_id=%s AND kind='post'`
  после вставки (upsert `ON CONFLICT (item_id, seq) DO NOTHING`).
- `existing_ext_ids`, `upsert_source`, `run_start/finish` — reuse.

### CLI / config

- `cli.py`: `import` subparser → `subscope [source_id]`; две
  коннекции; `SUBSCOPE_CONN` пуст → RuntimeError чистый.
- `config.py`: `subscope_conn` (env `SUBSCOPE_CONN`).
- `.env.example`: `# SUBSCOPE_CONN=host=localhost port=5433
  dbname=db_subscope user=purecontent_ro password=...`
- Read-only роль (в plan как заметка, исполнение отдельно):
  `CREATE ROLE purecontent_ro LOGIN PASSWORD '…'; GRANT CONNECT ON
  DATABASE db_subscope; GRANT USAGE ON SCHEMA public; GRANT SELECT
  ON ALL TABLES IN SCHEMA public;`

## Затрагиваемые компоненты

```
purecontent/
├── ingest/subscope.py    # fetch_sources/posts, map_source/map_post,
│                         #  run_import
├── db.py                 # +insert_post_items, +insert_post_chunks,
│                         #  +item_ids_map
├── cli.py                # +import subscope
├── config.py             # +subscope_conn
├── .env.example          # +SUBSCOPE_CONN
tests/
└── test_subscope.py      # map_post/map_source чистые; fetch замокан
```

## Зависимости / риски

- Новых pip-зависимостей нет (psycopg есть).
- db_subscope должна быть доступна с этой машины на :5433 — проверю
  live-прогоном; read-only роль может отсутствовать (коннектимся
  тем, что в env — для AC сойдёт и read-write пользователь).
- Пост-альбомы (grouped_id) — каждый msg_id отдельный item (v1).
- Длинные тексты постов — chunk целиком (TG лимит ~4к знаков).
