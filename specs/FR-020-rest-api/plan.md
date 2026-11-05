# FR-020: технический план

## Подход

`purecontent/web/api.py` — `build_api(app, conn_factory)` или
`APIRouter`, подключённый в `create_app`. Read-only JSON; reuse
существующих db-helpers (`items_page`, `item_detail`,
`status_matrix`, `search_chunks`).

### web/api.py

```
@router.get("/api/v1/status")   # status_matrix + chunk_counts + recent_runs
@router.get("/api/v1/sources")  # sources + items_count per source
@router.get("/api/v1/items")    # items_page(filters) → list
@router.get("/api/v1/items/{id}")  # item_detail → item+chunks+summaries+media
@router.get("/api/v1/search")   # search_chunks → hits
@router.get("/api/v1/summaries")   # ?item_id=&level= → summaries rows
```

- `api_router()` — фабрика APIRouter с доступом к `config` для
  `_conn`; регистрация в `create_app`: `app.include_router(...)`.
- Datetime/Decimal → JSON через `default=str` или явный mapping
  (FastAPI сериализует datetime сам; Decimal — нет, cast float).
- Новые db-helpers (минимум): `summaries_for_item` (join),
  `sources_with_counts`. Остальное — существующее.

### Тесты — TestClient на JSON-структуру.

## Затрагиваемые компоненты

```
purecontent/
├── web/api.py        # api_router(config) → APIRouter
├── web/app.py        # include_router
├── db.py             # +sources_with_counts, +summaries_query
tests/
└── test_api.py       # /api/v1/* TestClient
```

## Зависимости / риски

- FastAPI/uvicorn уже в deps (FR-012).
- `Decimal` от `COUNT`/`ts_rank` — psycopg возвращает Decimal —
  cast `float()`/`int()` в выборках чтобы JSON-сериализация
  не падала.
- OpenAPI — бесплатно у FastAPI (`/docs`).
