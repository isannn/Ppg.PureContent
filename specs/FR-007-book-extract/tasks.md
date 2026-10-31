# FR-007: задачи

N — глобальный счётчик задач по проекту (FR-006 закончилась на task-18).
Ветка задачи: `tasks/task-N-<slug>` от `features/FR-007-book-extract`;
закрывается мержем обратно в ветку фичи (GitLab остановлен — мержи локальные).

| # | Ветка | Задача | Статус |
|---|-------|--------|--------|
| task-19 | `tasks/task-19-chapters-core` | `extract/chapters.py` парсеры: `chapters_pdf` (outline→главы, needs_ocr-порог), `chapters_epub` (spine+xhtml), `chapters_fb2` (section/title), `clean_page_text`; `tests/test_chapters.py` с фикстурами | TODO (PC-7) |
| task-20 | `tasks/task-20-chapters-pipeline` | `db.py` (+items_for_chapters, +replace_chapter_chunks, +fail_item_extract); `chapters.py` оркестрация (`extract_item_chapters`, `run_chapters`); `cli.py` `extract chapters`; живой AC | TODO (PC-7) |
