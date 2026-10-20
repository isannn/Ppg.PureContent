# FR-002: технический план

## Подход

Новый модуль `purecontent/ingest/youtube.py` — вся логика резолва поверх
`yt_dlp`; БД-helpers добавляются в `purecontent/db.py` (upsert source,
batch insert items, runs audit). Команды `sources add|list|sync` — в
`cli.py` через вложенные сабпарсеры.

### Резолв URL

Ранний regex-гейт до сети: URL с `/shorts/` → отказ; не-youtube домен →
отказ. Дальше `YoutubeDL({'extract_flat': 'in_playlist', 'download':
False, 'quiet': True, 'proxy': cfg.pc_proxy, 'socket_timeout': 30})` +
`extract_info(url)`:

- `_type == 'video'` (extractor `youtube`) → `yt_video`, entry — сам
  объект (полные метаданные, включая `upload_date`).
- extractor `youtube:playlist` / `list=` в URL → `yt_playlist`,
  `entries` — flat-словари.
- `/@handle`, `/channel/`, `/c/`, `/user/` → `yt_channel`: нормализуем
  URL к `<base>/videos` до extract — иначе yt-dlp тянет все табы
  (включая shorts). Если yt-dlp вернул таб-объект с entries-табами —
  берём ветку `id == 'videos'`.

Канонический `sources.ref`: video → `watch?v=<id>`; playlist →
`playlist?list=<id>`; channel → `channel_url`/`uploader_url` из ответа.
Дедуп разных написаний одного источника обеспечивает каноникализация
(но не гарантирует для экзотических URL — принимаем).

### items

Маппинг entry → item: `ext_id=entry.id`, `title`, `author=channel|
uploader`, `duration_sec=duration`, `published_at` — из `upload_date`/
`timestamp`, если есть (flat-entries часто без даты → NULL; backfill
при extract в FR-003 — зафиксировано, не блокер), `meta={webpage_url,
channel_id, playlist_id}`, `status='new'`.

Shorts-фильтр: `entry.url`/`webpage_url` содержит `/shorts/` или
`duration <= 60` (константа `SHORTS_MAX_SEC=60`) → skip, счётчик.

### Запись в БД

`db.py` + репозиторные функции:

- `upsert_source(conn, kind, ref, title, meta)` — `INSERT … ON CONFLICT
  (kind,ref) DO UPDATE SET title, meta, last_seen_at=now()` + `RETURNING
  id`; при новом источнике `enabled` остаётся default TRUE.
- `existing_ext_ids(conn, source_id) -> set[str]` — для diff'а sync.
- `insert_items(conn, source_id, rows)` — `executemany` батчами по 500
  с `ON CONFLICT (source_id, ext_id) DO NOTHING`, коммит после каждого
  батча — частичный прогресс сохраняется (НФТ-3).
- `run_start(conn, kind, source_id)` — отдельный коммит сразу;
  `run_finish(conn, run_id, status, stats, error)` — коммит по
  завершении/исключении.
- `list_sources(conn)` — `sources LEFT JOIN items` агрегатом COUNT.

Diff для sync — чистая функция `filter_new(entries, existing_ids)`
(тестируется без БД и сети).

### CLI

`sources` — subparser с `dest=sources_cmd` вложенными командами
`add <url>`, `list`, `sync [source_id]` (без id → все enabled `yt_*`).

## Затрагиваемые компоненты

```
purecontent/
├── ingest/
│   ├── __init__.py            # было пустым
│   └── youtube.py             # classify/resolve/map/shorts-фильтр
├── db.py                      # +upsert_source, +insert_items, +run_*,
│                              #  +list_sources, +existing_ext_ids
├── cli.py                     # +sources add|list|sync
requirements.txt               # +yt-dlp>=2026.8.19
tests/
└── test_youtube_resolve.py    # classify_url, is_short, filter_new,
                               # маппинг entry→item, sync-diff; yt_dlp замокан
```

## Зависимости

- `yt-dlp>=2026.8.19` — последний стабильный релиз (2026-08-19), dev-
  билды не берём. Только metadata extract — без скачивания, cookie, auth.
- Живой прогон AC требует YouTube-доступ — `PC_PROXY` (Hiddify
  socks5://127.0.0.1:12334) скорее всего обязателен из этой сети;
  в `.env` уже предусмотрен (закомментирован).
- pytest — замокан `yt_dlp.YoutubeDL`, сеть/БД не нужны (diff и маппинг —
  чистые функции; БД-запись проверяется ручным прогоном на db_purecontent).

## Риски / открытые вопросы

- `published_at` у flat-entries часто NULL — принято, backfill в FR-003.
- Время резолва большого канала — минуты; лог прогресса каждые 200
  entries, без прерываний.
- yt-dlp периодически ломается об изменения YouTube — pinned версия
  ухудшает это; обновление вручную по факту.
- Канал с тысячами видео при первом add вставит все — нормально,
  batch-коммиты ограничивают потери при обрыве.
