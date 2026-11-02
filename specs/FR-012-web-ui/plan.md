# FR-012: технический план

## Подход

Новый пакет `purecontent/web/` — `app.py` (FastAPI-приложение,
роуты) + `html.py` (layout-функции: table/esc/nav — HTML собирается
строками без Jinja). `web` — команда в `cli.py` → `uvicorn.run`.
DB-helpers — существующие (`status_matrix`, `list_runs`,
`top_failed_items`, `retry_items`) + новые `items_page`,
`item_detail`, `media_row`.

### web/html.py

- `page(title, body) -> str` — обёртка (минимальный CSS в <style>,
  навигация /  /sources  /items  /runs).
- `esc(s)`, `table(headers, rows)`, `badge(status)` — утилиты.

### web/app.py

- `create_app(config) -> FastAPI` — app.state.config; коннекция
  открывается per-request (get_conn → close), не глобальная.
- `GET /` — матрица status_matrix + recent_runs + top_failed.
- `GET /sources` — list_sources.
- `GET /items?kind&status&source_id&q&page` — `items_page`
  (WHERE + `title ILIKE %q%`, LIMIT 50 OFFSET page*50).
- `GET /items/{id}?full=1` — `item_detail` (item + summaries +
  chunks + media); без full — первые 5 chunks + ссылка «показать
  все N».
- `GET /media/{id}` — `media_row` → `FileResponse(path)`;
  `path.resolve()` должен лежать внутри `config.media_dir` —
  иначе 404 (path traversal guard).
- `POST /items/{id}/retry` — `retry_items(item_id=id)` →
  `RedirectResponse(/items/{id}, 303)`.
- `GET /runs` — list_runs таблицей.

### db.py — новые helpers

- `items_page(conn, kind, status, source_id, q, page, size)` —
  SELECT с фильтрами + `COUNT(*)` для пагинации.
- `item_detail(conn, item_id)` — item + source + summaries +
  chunks + media (одним проходом запросов).
- `media_row(conn, media_id)` — (id, item_id, kind, path, size).

### cli.py / deps

- `web` subparser: `--host` (default 127.0.0.1), `--port`
  (default 8765) → `uvicorn.run(create_app(config), ...)`.
- `requirements.txt`: `fastapi>=0.115`, `uvicorn>=0.30`
  (pinned-ish минимумы, ставятся 1 раз).

## Затрагиваемые компоненты

```
purecontent/
├── web/__init__.py
├── web/app.py           # create_app + роуты
├── web/html.py          # page/esc/table/badge
├── db.py                # +items_page, +item_detail, +media_row
├── cli.py               # +web command
├── requirements.txt     # +fastapi, +uvicorn
tests/
└── test_web.py          # TestClient: /, /items filters, 404,
                        #  retry-post на замоканной БД
```

## Зависимости / риски

- `fastapi` + `uvicorn` — 2 новых pip-пакета (оба >7 дней
  опубликованных веток, pinned минимумы).
- TestClient тянет httpx — идёт вместе с fastapi.
- Пагинация: size=50 фиксирован, page — параметром.
- Media-файлы могут отсутствовать на диске → 404, не крах.
