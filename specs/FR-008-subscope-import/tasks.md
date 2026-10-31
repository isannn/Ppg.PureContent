# FR-008: задачи

N — глобальный счётчик задач по проекту (FR-007 закончилась на task-20).
Ветка задачи: `tasks/task-N-<slug>` от `features/FR-008-subscope-import`.

| # | Ветка | Задача | Статус |
|---|-------|--------|--------|
| task-21 | `tasks/task-21-subscope-pipeline` | `ingest/subscope.py` (fetch_sources/posts, map_source/map_post, run_import); `db.py` (+insert_post_items, +insert_post_chunks, +item_ids_map); `tests/test_subscope.py` | DONE (PC-8) |
| task-22 | `tasks/task-22-subscope-cli` | `cli.py` `import subscope [id]` (2 коннекции); `config.py` `subscope_conn`; `.env.example`; живой AC на db_subscope | DONE (PC-8) |
