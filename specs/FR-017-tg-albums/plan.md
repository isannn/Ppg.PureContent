# FR-017: технический план

## Подход

`purecontent/ingest/albums.py` — по паттерну `digest.py`:
SQL-группировка по `meta->>'grouped_id'`, создание
`kind='album'` items с одним post_text-chunk, обратная связка
`meta.album_of` на членах. Команда `album` в CLI;
`summarize --kind album` — расширение `_CHUNK_KIND_FOR`.

### ingest/albums.py

- `album_groups(conn, source_id=None) -> list[(src, gid, cnt)]` —
  `SELECT source_id, meta->>'grouped_id', COUNT(*) FROM items
   WHERE kind='post' AND meta->>'grouped_id' IS NOT NULL
   GROUP BY 1,2 HAVING COUNT(*)>=2`.
- `posts_of_group(conn, sid, gid) -> list[{id,msg_id,text,at}]` —
  члены с текстом по published_at.
- `build_album_text(posts, ref, gid) -> str` — header +
  `\n\n---\n\n` join (pure, как build_digest_text).
- `_insert_album_item(conn, sid, ext_id, title, at, text, member_ids, force)`
  — item + chunk (force: delete+recreate).
- `mark_members(conn, album_item_id, member_ids)` —
  `meta = meta || {album_of: <id>}` UPDATE по id-массиву.
- `run_album(conn, config, source_id, force)` — цикл +
  stats {albums_created, members_linked}; `runs(kind='album')`.

### db.py

- `_CHUNK_KIND_FOR['album'] = 'post_text'` — album items
  автоматически подхватываются `summarize --kind album`.

### cli.py

- `album [--source ID] [--force]` — команда.

## Затрагиваемые компоненты

```
purecontent/
├── ingest/albums.py   # album_groups, posts_of_group,
│                      #  build_album_text, run_album
├── db.py              # _CHUNK_KIND_FOR + album
├── cli.py             # +album
tests/
└── test_albums.py     # build_album_text + parser
```

## Зависимости / риски

- Новых зависимостей нет — копия паттерна digest.
- ~7841 пост с grouped_id → ~3-4k album-items (по 2-7 членов).
- Члены без текста (media-only) — не входят в текст, но
  в member_ids входят (трассировка).
