# FR-014: технический план

## Подход

Новый модуль `purecontent/extract/frameocr.py` — перебирает
media-кадры items и OCR'ит их через `run_ocr_cmd` из FR-013.
Текст на `media.meta.ocr_text`, сводка на `items.meta.frame_ocr`.
`extract frameocr` — в `_cmd_extract`.

### extract/frameocr.py

- `extract_item_frameocr(conn, item, config)` — кадры item'а
  (media kind='frame' без ocr_text; все при force) → per-frame
  `run_ocr_cmd(path)`; пустой ответ → `ocr_error='empty'`,
  missing file → `ocr_error='missing file'`, фейл → `ocr_error=
  <msg>`; успех → `set_media_ocr`. По итогу `patch_item_meta(
  frame_ocr={frames_done, frames_error})`. Item.status не
  трогаем.
- `run_frameocr(conn, config, item_id, source_id, limit, force)`
  — цикл + stats {items_done, frames_done, frames_error};
  `OCR_CMD` пуст → skip.

### БД (db.py)

- `items_for_frameocr(conn, item_id, source_id, limit, force)` —
  items с ≥1 frame без `meta->>'ocr_text'` (все с кадрами при
  force): `EXISTS media kind='frame'` + `NOT EXISTS (frame с
  ocr_text)` при не-force.
- `frames_for_item(conn, item_id, force)` — (id, path) кадров.
- `set_media_ocr(conn, media_id, text=None, error=None)` —
  `meta = meta || {ocr_text|ocr_error}` (второй ключ удаляется
  через `meta - 'ocr_error'`/`meta - 'ocr_text'`).
- `patch_item_meta` — reuse.

### CLI

`extract frameocr --item/--source/--limit/--force` — третья
ветка перед ocr в `_cmd_extract` (elif-цепочка: transcripts /
frames / chapters / ocr / frameocr).

## Затрагиваемые компоненты

```
purecontent/
├── extract/frameocr.py  # extract_item_frameocr, run_frameocr
├── db.py                # +items_for_frameocr, +frames_for_item,
│                        #  +set_media_ocr
├── cli.py               # +extract frameocr
tests/
└── test_frameocr.py     # extract_item_frameocr с моками
                        #  run_ocr_cmd + фейковый conn
```

## Зависимости / риски

- Новых зависимостей нет — reuse `OCR_CMD`, `ocr_timeout_sec`,
  `run_ocr_cmd` из `extract/ocr.py`.
- MEDIA_DIR из config — путь кадра = `config.media_dir / media.path`.
- Кадров много (74 у item 2) — лог каждые 10; per-frame timeout
  120с потолок на весь item может быть велик — ок для v1.
- Live AC: stub OCR_CMD уже прописан в .env от FR-013 —
  media/ocr_stub.py выдаёт фиксированный текст.
