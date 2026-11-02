# FR-013: OCR для скан-книг — needs_ocr → extracted

Статус: Approved

## Описание

Добиваем книжный пайплайн: pdf без текстового слоя (`needs_ocr`)
рендерятся страницами в картинки и распознаются внешним
OCR-движком → chapter-chunks в каталоге. Паттерн — как у
`PC_TRANSCRIBER_CMD` в FR-003: PureContent готовит вход (рендер
страниц через PyMuPDF), OCR-движок — внешняя команда по env
(tesseract, easyocr-обёртка и т.п.).

## Функциональные требования

- ФТ-1: `OCR_CMD` env — шаблон команды `{image}`/`{out}` →
  stdout или файл с текстом страницы. Пусто — ocr-стадия чисто
  пропускается (items остаются needs_ocr).
- ФТ-2: CLI `extract ocr [--item ID] [--source ID] [--limit N]
  [--force]` — обходит items `status='needs_ocr'`
  (`--force` — также failed); в `extract`-семейство рядом с
  chapters.
- ФТ-3: Процесс на item: PyMuPDF → PNG ~200 dpi в
  `MEDIA_DIR/items/<id>/ocr/` → per-page `OCR_CMD` → текст
  страниц → `chunks(kind='chapter')` — одна глава на весь документ
  (outline из сканов недоступен; meta.page_start/end), статус
  `needs_ocr → extracted`, `meta.extract = {format:'.pdf',
  ocr:true, pages:N}`.
- ФТ-4: Timeout per page (`OCR_TIMEOUT_SEC`, default 120); фейл
  одной страницы → в meta.extract.errors[], продолжаем;
  фейл всех → item failed.
- ФТ-5: Идемпотентность: replace-семантика как у chapters —
  `replace_chapter_chunks`; ocr-файлы остаются на диске для
  retry (очищаются при --force-перезаписи вместе с chunks? нет —
  остаются, reuse).
- ФТ-6: `runs(kind='extract')` со stats {items_done, items_failed,
  pages_total}.

## Нефункциональные требования

- НФТ-1: Зависимости: `PyMuPDF` (fitz, pip) для рендера; OCR —
  внешний бинарь по env (tesseract/easyocr и т.п.) — не внутри
  пакета.
- НФТ-2: OCR медленный (страница ~1-3 сек) — log.progress каждые
  10 страниц; большие книги — часовой масштаб, это ок для v1.
- НФТ-3: Язык задаётся в OCR_CMD-движке самом (tesseract -l rus).
- НФТ-4: Тесты: OCR_CMD замокан скриптом-заглушкой; рендер на
  сгенерированном pdf фикстурой.

## Критерии приёмки

- [x] AC-1: `OCR_CMD` заглушка → item 220: needs_ocr →
  2 PNG-страницы → chapter-chunk с meta.page_start/end →
  `extracted`, `meta.extract.ocr=true`.
- [x] AC-2: Пустой OCR_CMD → `skipped` без фейла; фейл всех
  страниц → `failed` + error в meta (unit).
- [x] AC-3: `runs(kind='extract')` со stats; `pytest` — 155
  зелёных.
- [ ] AC-4 (опц. live): tesseract не установлен на машине —
  отложено до установки; механика `{image}`/`{out}` проверена
  юнит-тестами (stdout и out-file режимы).

## Out of scope

- Распознавание структуры глав внутри скана (всё — одна глава).
- Кадры видео (OCR keyframes — FR-014).
- Встраиваемый python-OCR движок (easyocr/paddle) — внешняя
  команда намеренно (тяжёлые зависимости остаются у пользователя).
