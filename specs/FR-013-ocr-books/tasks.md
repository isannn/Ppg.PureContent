# FR-013: задачи

N — глобальный счётчик задач по проекту (FR-012 закончилась на task-30).
Ветка задачи: `tasks/task-N-<slug>` от `features/FR-013-ocr-books`.

| # | Ветка | Задача | Статус |
|---|-------|--------|--------|
| task-31 | `tasks/task-31-ocr-core` | `extract/ocr.py` (render_pages, run_ocr_cmd, extract_item_ocr, run_ocr); `db.py` (+items_for_ocr); `config.py` (+ocr_cmd, ocr_timeout_sec); `tests/test_ocr.py`; `requirements.txt` +pymupdf | TODO (PC-13) |
| task-32 | `tasks/task-32-ocr-cli` | `cli.py` `extract ocr`; `.env.example`; живой AC на заглушке (+tesseract если есть) | TODO (PC-13) |
