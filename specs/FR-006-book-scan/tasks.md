# FR-006: задачи

N — глобальный счётчик задач по проекту (FR-005 закончилась на task-15).
Ветка задачи: `tasks/task-N-<slug>` от `features/FR-006-book-scan`;
закрывается мержем обратно в ветку фичи (GitLab остановлен — мержи локальные).

| # | Ветка | Задача | Статус |
|---|-------|--------|--------|
| task-16 | `tasks/task-16-books-core` | `ingest/books.py` примитивы: `canonical_root`, `scan_files`, `sha256_of`, `meta_{filename,epub,fb2,pdf}`, `isbn_of`, `build_item`; `tests/test_books.py` с фикстурами в tmp | DONE (PC-6) |
| task-17 | `tasks/task-17-books-pipeline` | `db.py` (+set_source_enabled, +insert_book_items, +mark_duplicates); `books.py` оркестрация (`scan_root`, `run_scan`, runs audit); `requirements.txt` +pypdf | DONE (PC-6) |
| task-18 | `tasks/task-18-roots-cli` | `cli.py`: `roots add/remove/list` + `scan [root_id]`; тесты парсера; живой AC-прогон на testlib | DONE (PC-6) |
