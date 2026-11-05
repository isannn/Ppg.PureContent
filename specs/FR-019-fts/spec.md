# FR-019: Полнотекстовый поиск по chunks

Статус: Approved

## Описание

Главная потребительская операция каталога — «где в книгах/видео/
постах говорили про X». Полнотекстовый поиск по `chunks.text`
на PostgreSQL tsvector: `search` CLI + web-страница `/search`,
с ранжированием `ts_rank` и выдачей item-ссылок.

## Функциональные требования

- ФТ-1: DDL: `chunks_tsv` — generated column
  `to_tsvector('russian', text)` (russian как основной язык
  каталога) + GIN-индекс; идемпотентно в `schema.sql`/`init-db`.
- ФТ-2: `search "<query>" [--kind K] [--source ID] [--limit N]
  [--lang L]` — `websearch_to_tsquery` (рус.синтаксис AND/OR,
  кавычки); вывод `item_id | kind | title | source | chunk# |
  rank | snippet`.
- ФТ-3: Snippet — `ts_headline('russian', text, query,
  'MaxFragments=2, MaxWords=35')` — показ контекста.
- ФТ-4: Фильтры по kind chunk'а (transcript/chapter/post_text),
  source, item.kind; limit default 20.
- ФТ-5: Web `/search?q=` — та же выборка в UI (после FR-023
  будет и форма; сейчас — страница с GET).
- ФТ-6: `runs` для search не нужен (read-only); CLI exit 0.

## Нефункциональные требования

- НФТ-1: Только PostgreSQL FTS — без внешних индексов/es;
  идемпотентная миграция.
- НФТ-2: Запросы параметризованы; `websearch_to_tsquery` —
  встроенный (PostgreSQL ≥11 — у нас ≥14).
- НФТ-3: `search` работает без web/fastapi — чистый CLI;
  web-endpoint опционально.
- НФТ-4: Тесты: SQL-выборка на фикстурной БД не требуется —
  parser/params unit-тесты.

## Критерии приёмки

- [x] AC-1: `search "второй закон Ньютона"` → physics_lib digest,
  rank 0.5475, snippet `>>закон<< Ньютона`; `search "физика"
  --kind post_text` — посты с подсветкой.
- [x] AC-2: `init-db` применил tsv generated col + GIN —
  мгновенно на ~30k chunks; запросы субсекундные.
- [x] AC-3: `/search?q=` — форма + таблица хитов с ссылками;
  `pytest` — 174 зелёных.

## Out of scope

- Морфология/синонимы (pg dict русский базовый, без custom
  dictionaries).
- Cross-language (ru+en) — tsvector 'russian' приоритет; en
  частично покрыт стеммингом.
