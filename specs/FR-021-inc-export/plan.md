# FR-021: технический план

## Подход

Расширяем `purecontent/export.py`: `--since` фильтр в
`fetch_items`, `--watermark` state-file в `run_export`,
`build_dump_<fmt>` форматтеры для ig/cn.

### export.py

- `fetch_items(..., since: str|None)` — `AND COALESCE(i.updated_at,
  i.created_at) > %s::timestamptz`.
- `read_watermark(path)/write_watermark(path, ts)` — JSON
  `{last_export}`; запись `path.tmp` → `os.replace`.
- `format_ig(items) -> list` — item→{id, source_ref,
  published_at, text=chunks[0].text, summary=level'item'.text}.
- `format_cn(items) -> list` — item→{id, source_ref, title,
  lang, sections=[{seq,heading,text,summary}] из chunk+section-
  summary join по seq}.
- `build_dump(items, format) -> dict|list` — dispatch.
- `run_export(..., since, watermark_path, format)` — since из
  watermark если задан, stats в runs.

### cli.py

- `export --since/--watermark/--format json|ig|cn` (format и
  consumer — один аргумент `--format` с алиасами ig/cn).

## Затрагиваемые компоненты

```
purecontent/
├── export.py   # since-фильтр, watermark io, format_ig/cn
├── cli.py      # +--since/--watermark/--format
tests/
└── test_export_fmt.py  # format_ig/cn build + watermark io
```

## Зависимости / риски

- items имеют `created_at` но не `updated_at`? — проверить
  схему: updated_at нет → используем created_at для since
  (инкремент = новые items), что и нужно для sync-дайджестов.
- ig-формат требует level='item' summary — без неё summary=null
  (потребитель сам фильтрует).
- cn-формат требует chapter/transcript chunks — посты исключены
  фильтром kind.
