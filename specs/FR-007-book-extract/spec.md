# FR-007: Book extraction — текст и главы книг → chunks

Статус: Approved

## Описание

Extract-шаг для книг: из items `kind='book'` достаём текстовый слой
и оглавление → `chunks` (`kind='chapter'`, seq, `heading`, `text`,
`meta` с page_start/page_end для pdf). Дальше по ним работает
FR-005 (summaries — вход уже готов: status='extracted' + chunks).

Scanned PDF без текстового слоя → `status='needs_ocr'` (OCR сам —
отдельная опция позже). mobi/djvu в v1 не извлекаются — формат
помечается unsupported.

## Функциональные требования

- ФТ-1: CLI `python -m purecontent extract chapters` с фильтрами
  как у остальных extract: `--item ID`, `--source ID`, `--limit N`,
  `--force` (переизвлечь: удалить `chapter`-chunks item'а и
  проставить заново; снимает и `needs_ocr`-флаг).
- ФТ-2: Выбор items: `kind='book'`, `status='new'` (+ `failed`/
  `needs_ocr` при `--force`).
- ФТ-3: По форматам (meta.ext из FR-006):
  - **pdf**: pypdf outline → список глав (title → стартовая
    страница); текст — `page.extract_text()` по страницам главы;
    `meta={page_start, page_end}`. Нет outline → одна глава на
    весь документ (heading=None). Пустой текст суммарно
    (`< MIN_TEXT_CHARS=100` по всем страницам) → `status='needs_ocr'`.
  - **epub**: zipfile + OPF spine — порядок документов; каждый
    spine-item xhtml → strip тегов (stdlib html.parser/regex) →
    глава; heading — title из nav/toc если есть, иначе имя файла.
    Пустой spine → BookError.
  - **fb2**: xml — `<section>` верхнего уровня `<body>`: heading —
    вложенный `<title>`, текст — параграфы секции. Без секций →
    весь body одной главой.
  - **mobi/djvu**: `meta.note='unsupported format'`, item
    пропускается, в stats `items_skipped` (это не ошибка).
- ФТ-4: Chunks: `seq` по порядку глав, `kind='chapter'`,
  `heading` (может быть NULL), `text` — текст главы с базовой
  очисткой (whitespace, мусорные строки вроде одиночных цифр
  страниц — де-page-numbers). Пустые главы не пишутся.
- ФТ-5: Статусы item: старт → `extracting`; успех → `extracted`;
  нет текстового слоя → `needs_ocr` (+ `meta.extract.note`);
  ошибка → `failed` + `meta.extract.error`. Replace-семантика
  chunks как в FR-003.
- ФТ-6: Аудит: `runs(kind='extract')` на команду, stats
  `{items_done, items_failed, items_needs_ocr, items_skipped,
  chunks_total}`; exit-коды как в остальных extract.

## Нефункциональные требования

- НФТ-1: Новых зависимостей нет — pypdf уже в requirements;
  epub/fb2 разбираем stdlib (zipfile, xml, html.parser).
- НФТ-2: Большие книги: текст режем на страницах/секциях — в память
  одна глава за раз; длинная глава допустима целиком (FR-005
  секционеру пофиг размер chunks — он по символам окна режет).
- НФТ-3: Одна транзакция на item: delete старых chapter-chunks +
  insert новых + update status/meta (как FR-003).
- НФТ-4: Тесты без реальной библиотеки: epub/fb2 фикстуры,
  pdf через pypdf-writer с outline в tmp; парсеры — чистые функции.

## Критерии приёмки

- [x] AC-1: epub → 2 chapter-chunks, `status='extracted'` (live
  item 216); битый spine → clean failed (item 217).
- [x] AC-2: fb2 `<section>` → 2 главы с heading (live item 218).
- [x] AC-3: pdf без текста → `needs_ocr` (live item 220); pdf с
  outline/границами — unit-код (pypdf outline → page ranges).
- [x] AC-4: `--force` переизвлекает failed; mobi → `skipped` +
  note (live item 219); повтор без force — только 'new'.
- [x] AC-5: `runs(kind='extract')` со stats incl. needs_ocr/
  skipped; `pytest` — 121+ зелёный.

## Out of scope

- OCR сканов (отдельная опция), извлечение картинок/обложек.
- mobi/djvu парсинг (v1 — skip), djvu вообще почти всегда скан.
- Саммаризация книг — уже работает через FR-005 (chunks есть →
  status='extracted' → summarize подхватывает; промпт-шаблон
  книжный — точка расширения).
