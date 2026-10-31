# FR-006: Скан библиотеки книг

Статус: Approved

## Описание

Ingest-шаг для книг: реестр корней библиотеки (`roots add/remove/list`
— источники `kind='book_dir'`) и обход: рекурсивный поиск
pdf/epub/fb2/djvu/mobi → `items` (`kind='book'`) с метаданными
(title/author/ISBN/lang/pages), sha256 для дедупликации, устойчивость
к битым файлам. Повторный скан инкрементален — подхватывает новые
файлы (watermark = список ext_id, как в FR-002).

Дальше по этим items работают FR-007 (book extraction → chapter
chunks) и FR-005 (summaries).

## Функциональные требования

- ФТ-1: CLI `python -m purecontent roots add <path>` — upsert источника
  `kind='book_dir'`, `ref` = абсолютный путь (canonical: абсолютный +
  нормализация слэшей, без трейлинг-сепаратора). `roots remove <id>` —
  источник `enabled=false` (items не трогаем — история сохраняется).
  `roots list` — таблица id/ref/title/enabled/items/last_seen_at.
- ФТ-2: `scan [root_id]` — обход enabled book_dir-источников (или
  одного по id): рекурсивный walk, фильтр по расширениям
  `.pdf .epub .fb2 .djvu .mobi` (case-insensitive). Файл →
  `items(kind='book', ext_id=путь относительно корня, title, author,
  lang, pages, path=абсолютный, size_bytes, sha256, status='new',
  meta)`.
- ФТ-3: Метаданные best-effort без новых тяжёлых зависимостей:
  - epub: zipfile + OPF — `dc:title`, `dc:creator`, `dc:language`,
    `dc:identifier` (ISBN);
  - fb2: xml — `<book-title>`, `<author>`, `<lang>`;
  - pdf: `pypdf` — docinfo title/author + page count;
  - mobi/djvu и пустые поля — fallback на имя файла
    (`author - title` / `title (author)` эвристика, lang=None).
  ISBN — из identifier или regex `97[89]-?\d[\d -]{8,}\d` по имени/
  метаданным.
- ФТ-4: sha256: потоковое чтение (chunks 1МБ); файл с тем же sha256
  уже в каталоге → вставляем, но `meta.duplicate_of=<item_id>` —
  потребители фильтруют сами.
- ФТ-5: Устойчивость к битым файлам: нечитаемый/нулевой/обрыв —
  файл пропускается, `stats.files_error`, в лог; прогон не падает.
- ФТ-6: Идемпотентность/incremental: `items` unique (source_id,
  ext_id) — существующие пропускаются (метаданные не трогаем,
  первичный снимок эталонный — как FR-002), новые вставляются.
  Удалённые из ФС файлы НЕ удаляются из каталога (v1-семантика,
  отдельная фича при надобности).
- ФТ-7: Аудит: `runs(kind='ingest')` на команду/источник, stats
  `{files_seen, items_new, files_error}`; `last_seen_at` источника
  обновляется. Ошибки — чистое сообщение, exit≠0 при полном фейле.

## Нефункциональные требования

- НФТ-1: Новая зависимость: `pypdf` (pinned ≥7-дневный релиз).
  epub/fb2 — stdlib (zipfile, xml.etree). Без скачиваний/сети.
- НФТ-2: Большие корни: прогресс в лог каждые 200 файлов; batch-
  insert по 500 (как insert_items).
- НФТ-3: Файл без расширения/неизвестного типа игнорируется;
  битые архивы epub/fb2 — в files_error, не роняют скан.
- НФТ-4: Тесты без реальной библиотеки: фикстуры — синтетические
  epub (zip+OPF), fb2 (xml), pdf через pypdf-writer в tmp_path;
  filename-эвристика и dedup — чистые функции.

## Критерии приёмки

- [x] AC-1: `roots add` → `sources(book_dir)` canonical ref (id=8);
  `roots list` показывает корни со счётчиками; `roots remove` →
  enabled=false, items сохранены.
- [x] AC-2: `scan` по testlib (epub+fb2+dup+битый pdf+txt) →
  items с метаданными (epub OPF, fb2 xml), битый → files_error=1,
  run со stats.
- [x] AC-3: повторный `scan` → items_new=0 (existing ext_ids
  пропускаются).
- [x] AC-4: dup.epub получил `meta.duplicate_of=216` — пост-проход
  `mark_duplicates` ловит дубли и внутри прогона.
- [x] AC-5: `pytest` — 114 зелёных без сети (фикстуры в tmp).

## Out of scope

- Извлечение текста/глав книг (FR-007), OCR, обложки.
- Удаление items при исчезновении файла; переезд файла = новый item
  (ext_id — относительный путь).
- Конвертация форматов, DRM.
