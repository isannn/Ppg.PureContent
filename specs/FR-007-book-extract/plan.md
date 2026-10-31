# FR-007: технический план

## Подход

Новый модуль `purecontent/extract/chapters.py` — парсеры по форматам
(pdf/epub/fb2) → `list[Chapter(heading, text, meta)]` + оркестрация
item. БД-helpers в `db.py`, `extract chapters` в `cli.py`.
Паттерны FR-003/004: ItemResult, run-цикл, replace-семантика.

### Парсеры (chapters.py)

- `@dataclass Chapter { heading: str|None, text: str, meta: dict }`.
- `chapters_pdf(path) -> list[Chapter]` — pypdf: `reader.outline`
  → плоский список (title, page) через `get_destination_page_number`;
  текст страниц главы `page.extract_text()` склейка; `meta` =
  {page_start,page_end}; нет outline → одна глава. Суммарный текст
  `< MIN_TEXT_CHARS=100` → `NeedsOcr`-признак (status='needs_ocr').
- `chapters_epub(path)` — zipfile: container.xml → OPF → spine
  (idref → href порядок) + nav/ncx для заголовков; xhtml → strip
  тегов/entities (html.parser stdlib). Глава = spine-документ с
  непустым текстом.
- `chapters_fb2(path)` — xml: секции `body/section`: `<title>` →
  heading, `<p>` → текст; нет секций → весь body.
- `clean_page_text(text)` — убрать строки-номера страниц
  (`^\s*\d{1,4}\s*$`), схлопнуть whitespace.
- `MIN_TEXT_CHARS = 100` — порог needs_ocr.

### Оркестрация

`extract_item_chapters(conn, item, config, force)` — диспетчер по
`meta.ext`: mobi/djvu → `meta.note='unsupported'` + skipped-result
(status не меняем); `set_item_extracting` → chapters_* →
`db.replace_chapter_chunks` → status='extracted' или 'needs_ocr'
(пустой текст); исключение → `db.fail_item_extract`.
`run_chapters(conn, config, item_id, source_id, limit, force)` —
цикл, stats {items_done, items_failed, items_needs_ocr,
items_skipped, chunks_total}.

### БД (db.py)

- `items_for_chapters(conn, item_id, source_id, limit, force)` —
  `kind='book'`, status 'new' (+ 'failed','needs_ocr' при force).
- `replace_chapter_chunks(conn, item_id, rows, status, meta_patch)` —
  одна tx: DELETE `kind='chapter'` + INSERT (item_id, seq, kind,
  heading, text, meta) + UPDATE status + `meta || patch`.
- `set_item_extracting` — переиспользуем из FR-003.
- `fail_item_extract(conn, item_id, key, error)` — status='failed' +
  meta.{key}.error (generic вариант fail_item).

### CLI

`extract chapters --item/--source/--limit/--force` — тот же
`_cmd_extract` с веткой `extract_cmd == 'chapters'` →
`chapters.run_chapters`; stats-ключи расширены (exit-логика по
items_done/items_failed та же).

## Затрагиваемые компоненты

```
purecontent/
├── extract/chapters.py   # Chapter, chapters_{pdf,epub,fb2},
│                         #  clean_page_text, extract_item_chapters,
│                         #  run_chapters, NeedsOcr
├── db.py                 # +items_for_chapters, +replace_chapter_chunks,
│                         #  +fail_item_extract
├── cli.py                # +extract chapters в _cmd_extract
tests/
└── test_chapters.py      # fb2/epub фикстуры, pdf writer+outline,
                        #  clean_page_text, CLI парсер
```

## Зависимости

- Новых pip-зависимостей нет (pypdf ≥6 уже стоит; epub/fb2 — stdlib).
- Живой AC: фикстуры — epub/fb2/pdf с outline + pdf-без-текста
  (пустой writer) + mobi-stub.

## Риски / открытые вопросы

- pypdf outline бывает глубокой вложенности — берём только верхний
  уровень глав (v1); вложенные сливаются в родительскую.
- epub spine без nav/toc — heading=имя файла.
- pdf-главы >100к символов — пишем целиком (FR-005 секционер
  порежет при саммаризации).
- OCR — out of scope; `needs_ocr` items видны по status.
