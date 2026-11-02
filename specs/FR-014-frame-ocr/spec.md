# FR-014: OCR ключевых кадров — текст со слайдов

Статус: Approved

## Описание

Извлекаем текст с ключевых кадров видео (слайды/код/экран) через
внешний OCR-движок (тот же `OCR_CMD` из FR-013) — результат
записывается на сам media-ряд (`media.meta.ocr_text`). Даёт
потребителям (InterviewGrocker) текстовый доступ к содержимому
экрана с привязкой по таймкоду.

## Функциональные требования

- ФТ-1: CLI `extract frameocr [--item ID] [--source ID]
  [--limit N] [--force]` — проходит media `kind='frame'` и OCR'ит
  кадры. Требует `OCR_CMD`; пусто — чистый skip.
- ФТ-2: Модель данных: текст на `media.meta.ocr_text`
  (+`media.meta.ocr_lang` из движка опционально); на item —
  `meta.frame_ocr = {frames_done, frames_error}`.
- ФТ-3: Элиджибельность: items с ≥1 frame без `meta.ocr_text`
  (все при `--force`); item.status не меняется — стадия
  побочная, как у frames: результат/ошибки в meta.
- ФТ-4: Per-frame: `run_ocr_cmd` из `extract/ocr.py`; фейл
  кадра → `media.meta.ocr_error` + продолжаем; кадры без
  распознанного текста (пустой ответ) → `ocr_text` не ставится,
  `meta.ocr_error='empty'`.
- ФТ-5: Идемпотентность: кадры с `ocr_text` пропускаются;
  `--force` перезаписывает.
- ФТ-6: `runs(kind='extract')` со stats {items_done,
  frames_done, frames_error}.

## Нефункциональные требования

- НФТ-1: Новых зависимостей нет — reuse `OCR_CMD`/timeout и
  `run_ocr_cmd` из FR-013.
- НФТ-2: Десятки кадров на item — лог каждые 10 кадров.
- НФТ-3: Отсутствующие файлы кадров → `ocr_error='missing file'`,
  не крах.
- НФТ-4: Тесты: `run_ocr_cmd` замокан; выборка кадров и запись
  meta — на фейковом conn.

## Критерии приёмки

- [x] AC-1: items 1,2 → 97 кадров с `media.meta.ocr_text`,
  `meta.frame_ocr={frames_done,frames_error}`; повтор —
  «no items eligible». Потребовалась миграция `media.meta`
  (idempotent ALTER в schema.sql).
- [x] AC-2: пустой OCR_CMD → `skipped` (unit); missing file →
  `ocr_error='missing file'`, прогон не падает (unit).
- [x] AC-3: `runs(kind='extract')` со stats (items_done,
  frames_done/error); `pytest` — 159 зелёных.

## Out of scope

- Привязка frame-текста к transcript-chunks (потребители джойнят
  по t_ms сами).
- OCR скан-книг (FR-013) и pdf-страниц — другое.
