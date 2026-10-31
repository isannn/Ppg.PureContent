# FR-006: технический план

## Подход

Новый модуль `purecontent/ingest/books.py` — walk + метаданные +
sha256 (как ingest/youtube.py по роли). БД-helpers в `db.py`
(переиспользуем upsert_source/run_*/list_sources + новые
book-варианты), команды `roots`/`scan` в `cli.py`.

### ingest/books.py

- Константы: `BOOK_EXTS = {".pdf", ".epub", ".fb2", ".djvu", ".mobi"}`,
  `HASH_CHUNK = 1<<20`, `PROGRESS_EVERY = 200`, `INSERT_BATCH = 500`.
- `canonical_root(path) -> str` — `os.path.abspath` + нормализация
  сепараторов, без трейлинг-слэша.
- `scan_files(root) -> Iterator[Path]` — os.walk sorted, фильтр по
  расширению (lower), yield путей; прогресс в лог каждые 200.
- `sha256_of(path) -> str` — потоковое чтение по 1МБ.
- `meta_filename(path) -> dict` — эвристика: strip ext, `_`→пробел,
  `Author - Title`, `Title (Author)`; всегда отдаёт title.
- `meta_epub(path) -> dict` — zipfile + первый `*.opf`: dc:title,
  dc:creator, dc:language, dc:identifier (ISBN regex); битый zip/
  нет OPF → BookError.
- `meta_fb2(path) -> dict` — xml.etree: `book-title`, `author
  (first-name+last-name)`, `lang`; fb2 бывает в zip — `*.fb2.zip`
  тоже пробуем как zip.
- `meta_pdf(path) -> dict` — pypdf `PdfReader`: docinfo
  `/Title` `/Author`, `len(pages)`; errors → BookError.
- `isbn_of(text) -> str | None` — regex `97[89][\d\- ]{9,}\d` с
  валидацией длины 13 после чистки.
- `build_item(path, root) -> dict` — sha256 + диспетчер метаданных
  по расширению + fallback filename; поля под insert_book_items.
- `scan_root(conn, source, config)` — walk → per-file try/except
  (files_error) → diff по `existing_ext_ids` → dup-проверка по
  `sha256_map` → `insert_book_items` батчами → stats.
- `run_scan(conn, config, root_id)` — список enabled book_dir
  (или один), per-source run_start('ingest') + run_finish со stats.

### БД (db.py)

- `set_source_enabled(conn, source_id, enabled)` — для roots remove.
- `insert_book_items(conn, source_id, rows)` — как insert_items, но
  с полями `path, size_bytes, sha256, pages` и `kind='book'`;
  `ON CONFLICT (source_id, ext_id) DO NOTHING`, коммит на батч 500.
- `sha256_map(conn) -> dict[str, int]` — `SELECT sha256, MIN(id)
  FROM items WHERE sha256 IS NOT NULL GROUP BY sha256` — база для
  `meta.duplicate_of`.
- `existing_ext_ids` — переиспользуется.

### CLI / config

- `cli.py`: `roots add <path>` / `roots remove <id>` / `roots list`
  (upsert_source с title=basename); `scan [root_id]` — runs audit.
- `requirements.txt`: `+ pypdf>=6.x` (pinned ≥7 дней).
- config: без новых полей.

## Затрагиваемые компоненты

```
purecontent/
├── ingest/books.py     # canonical_root, scan_files, sha256_of,
│                       #  meta_{filename,epub,fb2,pdf}, isbn_of,
│                       #  build_item, scan_root, run_scan
├── db.py               # +set_source_enabled, +insert_book_items,
│                       #  +sha256_map
├── cli.py              # +roots add/remove/list, +scan
├── requirements.txt    # +pypdf
tests/
└── test_books.py       # filename-эвристика, isbn, sha256, walk,
                        #  epub/fb2-фикстуры в tmp (zip+xml/pdfwriter)
```

## Зависимости

- `pypdf>=6` — единственная новая зависимость (≥7-дневный релиз).
- Живой AC: тестовая папка с pdf/epub/fb2 — сгенерирую фикстуры
  локально (не нужна реальная библиотека); при наличии — реальный
  корень `books/`.

## Риски / открытые вопросы

- mobi/djvu метаданных почти нет — filename fallback, страницы null.
- Переезд файла = новый ext_id (дубль по sha256 с duplicate_of —
  видно в данных; GC старых путей — отдельная тема).
- fb2 в zip — обрабатываем и `.zip`-версии через zipfile.
- Большие pdf: pypdf читает только xref/metadata — быстро.
