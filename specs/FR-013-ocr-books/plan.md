# FR-013: технический план

## Подход

Новый модуль `purecontent/extract/ocr.py` — рендер страниц через
PyMuPDF + внешний OCR по `OCR_CMD` (паттерн `PC_TRANSCRIBER_CMD`).
БД-helpers — `items_for_ocr` + reuse `replace_chapter_chunks`.
`extract ocr` — в существующий `_cmd_extract`.

### extract/ocr.py

- `render_pages(pdf_path, out_dir, dpi=200) -> list[Path]` —
  fitz.open → `page.get_pixmap(dpi)` → `page-NNNN.png`; reuse
  существующих файлов при retry (FT-5).
- `run_ocr_cmd(cmd_tpl, image, timeout) -> str` — подстановка
  `{image}`/`{out}` как в transcriber; stdout или `{out}.txt` —
  зависит от шаблона (берём stdout; если пуст — `{out}` файл).
- `extract_item_ocr(conn, item, config)` — needs_ocr → render →
  per-page OCR → `replace_chapter_chunks(status='extracted',
  meta={extract:{format,ocr:true,pages,errors[]}})`; все страницы
  фейл → `fail_item_extract` (ключ `extract`).
- `run_ocr(conn, config, item_id, source_id, limit, force)` —
  цикл + stats; `OCR_CMD` пуст → clean skip (log + `skipped`
  outcome), как subscope без DSN.
- `MIN_TEXT_CHARS` (из chapters) — суммарный распознанный текст
  < порога → считаем фейлом движка (пустой скан/мусор).

### БД (db.py)

- `items_for_ocr(conn, item_id, source_id, limit, force)` —
  `kind='book'`, status `needs_ocr` (+ `failed` при force).
- `replace_chapter_chunks`, `fail_item_extract` — reuse.

### CLI / config

- `cli.py`: `extract ocr --item/--source/--limit/--force` — та же
  ветка в `_cmd_extract` (сейчас `else` → chapters; разделить).
- `config.py`: `ocr_cmd`, `ocr_timeout_sec` (env `OCR_CMD`,
  `OCR_TIMEOUT_SEC`, default 120).
- `.env.example` — примеры: tesseract
  `tesseract {image} {out} -l rus eng` и easyocr-обёртка.
- `requirements.txt`: `pymupdf` (fitz).

## Затрагиваемые компоненты

```
purecontent/
├── extract/ocr.py       # render_pages, run_ocr_cmd,
│                        #  extract_item_ocr, run_ocr
├── db.py                # +items_for_ocr
├── cli.py               # +extract ocr
├── config.py            # +ocr_cmd, +ocr_timeout_sec
├── .env.example         # +OCR_CMD, +OCR_TIMEOUT_SEC
├── requirements.txt     # +pymupdf
tests/
└── test_ocr.py          # render на fitz-созданном pdf,
                        #  OCR_CMD-заглушка, extract_item_ocr mocks
```

## Зависимости / риски

- `pymupdf` — единственная новая pip-зависимость.
- tesseract на машине нет — live-AC через заглушку-скрипт
  (python -c "print('ocr text')"), реальный tesseract — AC-4 опц.
- `{out}`-режим: если шаблон содержит `{out}`, движок пишет
  `<out>.txt` (как tesseract — tesseract image out → out.txt);
  иначе читаем stdout.
- Большие сканы (500+ страниц) — минуты-час; лог каждые 10 стр.
