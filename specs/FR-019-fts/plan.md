# FR-019: технический план

## Подход

Postgres `to_tsvector('russian')` по `chunks.text` + GIN-индекс.
`purecontent/ops.py` (или новый `search.py`) — `search_chunks` с
параметрами; `search` CLI печатает таблицу со сниппетом.
`/search` в web/app.py — GET-форма + таблица результатов.

### schema.sql

```sql
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS tsv tsvector
  GENERATED ALWAYS AS (to_tsvector('russian', text)) STORED;
CREATE INDEX IF NOT EXISTS chunks_tsv_idx ON chunks USING GIN (tsv);
```

### purecontent/search.py (новый)

- `search_chunks(conn, query, kind=None, source_id=None,
  item_kind=None, limit=20) -> list[dict]` —
  `SELECT i.id, i.kind, i.title, s.ref, c.id, c.kind, c.seq,
          ts_rank(c.tsv, q) rank,
          ts_headline('russian', c.text, q, 'MaxWords=35') snip
   FROM chunks c JOIN items i JOIN sources s,
        websearch_to_tsquery('russian', %s) q
   WHERE c.tsv @@ q [AND c.kind=%s] [AND i.source_id=%s]
         [AND i.kind=%s]
   ORDER BY rank DESC LIMIT %s`.
- `run_search(conn, config, args)` — печать `id|kind|title|source|chunk|rank|snippet`.

### db.py — нет отдельных helpers (search.py сам достроит SQL).

### web/app.py — `/search` — форма `?q=` + таблица результатов
(те же параметры kind/source/limit).

### cli.py — `search <query> [--kind/--source/--item-kind/--limit]`.

## Затрагиваемые компоненты

```
purecontent/
├── search.py            # search_chunks, run_search
├── cli.py               # +search
├── web/app.py           # +/search
db/
└── schema.sql           # +tsv generated col + GIN idx
tests/
└── test_search.py       # parser + smoke
```

## Зависимости / риски

- `tsvector GENERATED ALWAYS AS` — PostgreSQL 12+; у нас ≥14.
- `russian` конфиг жёстко — en чанки стеммятся как ru (медленнее
  и по-другому, но работает; приёмлемо для v1).
- backfill: generated col заполняется на существующих строках
  автоматически при ALTER (таблица ~14k строк — мгновенно).
