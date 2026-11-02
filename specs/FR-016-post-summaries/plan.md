# FR-016: технический план

## Подход

Две части: (a) `summarize --kind` фильтр — расширение существующего
`items_for_summarize`; (b) `digest` — команда-генератор
digest-items из постов канала/дня + обычный summarize их.

### digest.py (новый `purecontent/ingest/digest.py` или `ops`-модуль)

- `digest_days(conn, source_id=None, date=None) -> list[(source_id, day, post_count)]` —
  `SELECT source_id, date_trunc('day', published_at)::date, COUNT(*)
   FROM items i JOIN chunks c ON c.item_id=i.id AND c.kind='post_text'
   WHERE i.kind='post' AND published_at IS NOT NULL [AND source_id/date]
   GROUP BY 1,2 HAVING COUNT(*)>=3`.
- `build_digest_text(conn, source_id, day) -> (text, msg_ids)` —
  посты дня с post_text ORDER BY published_at, конкатенация
  `\n\n---\n\n`, вверху заголовок `# digest <ref> <day>`.
- `run_digest(conn, config, source_id, date)` — per (src,day):
  digest-item `kind='digest'`, ext_id `digest-<sid>-<YYYY-MM-DD>`,
  title `digest <ref> <day>`; skip по ext_id; `--force` —
  `replace_chapter_chunks`-подобный replace. `runs(kind='digest')`.

### summarize.py / db.py

- `items_for_summarize(conn, kind=None, ...)` — `+AND i.kind=%s`
  при фильтре; без фильтра — текущее поведение (video+book? нет —
  сейчас все kinds с chunks; оставляем без ограничения, posts тоже
  пройдут — но posts eligibility по «есть chunks» само сработает).
- `summarize` CLI: `+--kind video|book|post|digest` фильтр.

### CLI

- `digest [--source ID] [--date YYYY-MM-DD] [--force]` — новая
  команда.
- `summarize --kind` — добавить аргумент.

## Затрагиваемые компоненты

```
purecontent/
├── ingest/digest.py     # digest_days, build_digest_text, run_digest
├── db.py                # items_for_summarize +kind filter;
│                        #  upsert digest item (insert_post_items-подобный)
├── cli.py               # +digest command, +summarize --kind
tests/
└── test_digest.py       # build_digest_text/digest_days с моками
```

## Зависимости / риски

- Новых зависимостей нет.
- 13k+ постов → тысячи digest-items на 5 каналов — это ОК (день на
  канал ~= 2-3 дайджеста * 700 дней = до ~1.5k items для proboknet).
- Digest как kind='digest' — consumers фильтруют по kind.
- `--force` на digest заменит chunks digest-item'а.
