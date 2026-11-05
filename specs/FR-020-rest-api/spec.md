# FR-020: REST API — JSON-эндпоинты для потребителей

Статус: Approved

## Описание

InterviewGrocker/CurriculumNova сейчас читают каталог напрямую из
PostgreSQL (read-only роль) или через `export`. REST API поверх
существующего FastAPI `web` даёт им стабильный JSON-контракт
вместо SQL — `/api/v1/*` рядом с HTML-страницами.

## Функциональные требования

- ФТ-1: `GET /api/v1/status` — матрица items (kind×status) +
  runs-summary (из `ops.build_status_report`-данных).
- ФТ-2: `GET /api/v1/items?kind=&status=&source_id=&q=&limit=&offset=`
  — список items с пагинацией; поля: id, kind, ext_id, title,
  status, published_at, source_id.
- ФТ-3: `GET /api/v1/items/{id}` — item + `chunks[]` +
  `summaries[]` + `media[]` (id, kind, t_ms, path, ocr_text).
- ФТ-4: `GET /api/v1/search?q=&kind=&limit=` — FTS-хиты
  (тот же `search_chunks`) в JSON.
- ФТ-5: `GET /api/v1/sources` — источники со счётчиками items.
- ФТ-6: `GET /api/v1/summaries?item_id=&level=` — саммари
  (level=item|section) для потребителей.
- ФТ-7: Аутентификация — отсутствует (localhost/внутренняя сеть,
  read-only); авторизация — out of scope.
- ФТ-8: Ответы JSON, `Content-Type: application/json;
  charset=utf-8`, ошибки `{error: "..."}` с 4xx/5xx.

## Нефункциональные требования

- НФТ-1: Эндпоинты read-only; все SQL параметризованы (как сейчас).
- НФТ-2: OpenAPI/docs FastAPI генерируются автоматически
  (`/docs`, `/openapi.json`) — бесплатно.
- НФТ-3: Обратная совместимость: HTML-страницы не меняются.
- НФТ-4: Тесты: TestClient на /api/v1/* эндпоинты (200 +
  структура JSON).

## Критерии приёмки

- [x] AC-1: `/api/v1/items?kind=post&limit=2` → `{total,items}`;
  `/items/{id}` — chunks/summaries/media; 404 на чужом id.
- [x] AC-2: `/search?q=закон` → hits; `/status` — матрица+runs;
  `/sources` — items_count; `/summaries` — фильтры.
- [x] AC-3: `/openapi.json` 200, `/docs` свежая; `pytest` — 181.

## Out of scope

- Мутации (POST/PUT/DELETE) — отдельная фича.
- Auth/RBAC — localhost only.
- Rate limit на API.
