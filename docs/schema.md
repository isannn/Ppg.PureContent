# db_purecontent — схема каталога для потребителей

PostgreSQL `postgres-central-srv:5433`, БД `db_purecontent`.
Прямой доступ — read-only роль `purecontent_ro` (`db/readonly_role.sql`,
применение — команда в шапке файла). Файловый формат — `export`
(см. ниже «JSON-дамп»).

Канонический DDL: `db/schema.sql` (идемпотентный, `init-db`).

## Таблицы

### sources — реестр источников

| Колонка | Тип | Описание |
|---|---|---|
| id | bigint PK | |
| kind | text | `yt_video` / `yt_playlist` / `yt_channel` / `book_dir` / `tg_channel` |
| ref | text | url / абсолютный путь / `@username` или tg id |
| title | text | |
| enabled | bool | парсить/сканировать ли |
| meta | jsonb | per-kind: `frames` (opt-in кадров), `frames_done`, `type`, `username`, `tg_source_id`, `items_count` |
| created_at, last_seen_at | timestamptz | |

UNIQUE (kind, ref).

### items — элементы каталога

| Колонка | Тип | Описание |
|---|---|---|
| id | bigint PK | |
| source_id | bigint FK→sources | |
| kind | text | `video` / `book` / `post` |
| ext_id | text | yt video id / отн. путь файла / tg msg_id |
| title, author, lang | text | метаданные |
| duration_sec, pages | int | видео / книги |
| published_at | timestamptz | дата поста/видео |
| path | text | абсолютный путь (книги) |
| size_bytes, sha256 | bigint, text | файловые атрибуты книг |
| status | text | см. ниже |
| meta | jsonb | `ext` (расширение книги), `extract` (формат/главы), `summary`, `frames`, `duplicate_of`, `msg_id`, `grouped_id`, `views`, `media[]` |
| fetched_at | timestamptz | |

UNIQUE (source_id, ext_id).

**status**: `new` → `extracting` → `extracted` → `summarized`;
побочные — `failed` (ошибка в meta.<stage>.error), `needs_ocr`
(скан-пdf без текстового слоя).

### chunks — текстовые фрагменты

| Колонка | Тип | Описание |
|---|---|---|
| id, item_id FK | | |
| seq | int | порядок внутри item |
| kind | text | `transcript` (видео) / `chapter` (книги) / `post_text` (посты) |
| t_start_ms, t_end_ms | bigint | тайминги transcript |
| heading | text | заголовок главы/секции |
| text | text | |
| meta | jsonb | `page_start`/`page_end` у chapter |

UNIQUE (item_id, seq).

### media — кадры и прочие ассеты

| Колонка | Тип | Описание |
|---|---|---|
| kind | text | `frame` (ключевые кадры видео) |
| t_ms | bigint | таймкод кадра — join с transcript chunks |
| path | text | `media/items/<id>/frames/<n>.jpg` относительно `MEDIA_DIR` |
| size_bytes | bigint | |

UNIQUE (item_id, path).

### summaries — LLM-выжимки

| Колонка | Тип | Описание |
|---|---|---|
| level | text | `section` (тезисы по секции) / `item` (итоговая выжимка) |
| seq | int | порядок секций; у `item` = 0 |
| model, prompt | text | какой моделью и каким промптом |
| text | text | текст выжимки |
| created_at | timestamptz | |

UNIQUE (item_id, level, seq).

### runs — аудит прогонов

| Колонка | Тип | Описание |
|---|---|---|
| kind | text | `ingest` / `extract` / `summarize` / `import` |
| source_id, item_id | bigint FK | scope прогона (nullable) |
| started_at, finished_at | timestamptz | |
| status | text | `running` / `ok` / `error` |
| stats | jsonb | счётчики прогона (items_done, chunks_total, ...) |
| error | text | |

## Типичные запросы для потребителей

```sql
-- все саммари по видео одного канала
SELECT i.id, i.title, s.text
FROM items i
JOIN sources src ON src.id = i.source_id
JOIN summaries s ON s.item_id = i.id AND s.level = 'item'
WHERE src.kind = 'yt_channel' AND src.ref = 'https://...'
  AND i.status = 'summarized';

-- транскрипт с таймкодами + ближайшие кадры
SELECT c.seq, c.t_start_ms, c.t_end_ms, c.text,
       m.path AS frame, m.t_ms
FROM chunks c
LEFT JOIN media m ON m.item_id = c.item_id AND m.kind = 'frame'
  AND m.t_ms BETWEEN c.t_start_ms AND c.t_end_ms
WHERE c.item_id = :id AND c.kind = 'transcript'
ORDER BY c.seq, m.t_ms;

-- главы книги
SELECT seq, heading, text
FROM chunks WHERE item_id = :book_id AND kind = 'chapter'
ORDER BY seq;

-- посты tg-канала (InterviewGrocker)
SELECT i.ext_id AS msg_id, i.published_at, c.text
FROM items i JOIN chunks c ON c.item_id = i.id AND c.kind = 'post_text'
WHERE i.source_id = :sid AND i.kind = 'post'
ORDER BY i.published_at;
```

## JSON-дамп (`export`)

`python -m purecontent export [--item|--source|--kind|--status|--limit]
[-o FILE] [--no-chunks|--no-summaries|--no-media]`

```json
{
  "exported_at": "2026-01-01T00:00:00+00:00",
  "items": [
    {
      "id": 1, "kind": "video", "ext_id": "...", "title": "...",
      "status": "summarized", "meta": {},
      "source": {"id": 1, "kind": "yt_channel", "ref": "..."},
      "chunks": [{"seq": 0, "kind": "transcript", "t_start_ms": 0, "text": "..."}],
      "summaries": [{"level": "item", "seq": 0, "text": "...", "model": "qwen3:8b"}],
      "media": [{"kind": "frame", "t_ms": 1234, "path": "..."}]
    }
  ]
}
```
