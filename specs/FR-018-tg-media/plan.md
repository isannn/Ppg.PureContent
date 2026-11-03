# FR-018: технический план

## Подход

Новый модуль `purecontent/ingest/postmedia.py` — регистрация
media-rows из `items.meta.media` (SubScope-формат) + pull-
копирование файлов из `SUBSCOPE_MEDIA_DIR` в `MEDIA_DIR/tg/`.
Команды `media register` / `media pull`.

### ingest/postmedia.py

- `register_post_media(conn, source_id=None) -> stats` —
  posts с `jsonb_array_length(meta->'media') > 0`; per entry
  `INSERT media (item_id, kind='post_media', t_ms=NULL, path,
  size_bytes, meta)` ON CONFLICT DO NOTHING. `meta` row:
  `{mime, type, subscope_path, file_present: false}`.
- `pull_post_media(conn, config, source_id, limit) -> stats` —
  rows `kind='post_media' AND meta->>'file_present'='false'`;
  src = `subscope_media_dir/meta.subscope_path`; dst =
  `MEDIA_DIR/tg/<item_id>/<basename>`; copy2 →
  `UPDATE path=<rel>, meta.file_present=true, meta.pulled_at`;
  missing → `meta.pull_error` (не падаем). Пустой
  `config.subscope_media_dir` → skip-сообщение.
- `run_media(conn, config, cmd, source_id, limit)` —
  диспетчер register/pull + `runs(kind='media')`.

### db.py

- `insert_media_row(conn, item_id, path, size, meta)` —
  ON CONFLICT (item_id, path) DO NOTHING RETURNING id.
- `media_rows_for_pull(conn, source_id, limit)` — post_media
  с file_present=false.
- `mark_media_pulled(conn, media_id, path, size)` /
  `mark_media_error(conn, media_id, error)`.

### config.py / .env.example

- `subscope_media_dir` из `SUBSCOPE_MEDIA_DIR` (None default).

### cli.py

- `media register|pull [--source ID] [--limit N]` — команда.

## Затрагиваемые компоненты

```
purecontent/
├── ingest/postmedia.py  # register_post_media, pull_post_media
├── db.py                # +insert_media_row, +media_rows_for_pull,
│                        #  +mark_media_pulled, +mark_media_error
├── cli.py               # +media register|pull
├── config.py            # +subscope_media_dir
├── .env.example         # +SUBSCOPE_MEDIA_DIR
tests/
└── test_postmedia.py    # mapping paths, pull с tmp dirs
```

## Зависимости / риски

- Новых зависимостей нет (shutil.copy2).
- Уникальность media(item_id, path) — уже в схеме.
- 4888 posts * ~1-3 файла = ~5-7k rows; register батчится.
