# FR-009: задачи

N — глобальный счётчик задач по проекту (FR-010 закончилась на task-24).
Ветка задачи: `tasks/task-N-<slug>` от `features/FR-009-observability`.

| # | Ветка | Задача | Статус |
|---|-------|--------|--------|
| task-25 | `tasks/task-25-ops-core` | `db.py` (+status_matrix, chunk_counts, recent_runs, top_failed_items, retry_items, close_stale_runs, list_runs; run_start hook); `ops.py` (build_status_report, run_retry); `tests/test_ops.py` | TODO (PC-9) |
| task-26 | `tasks/task-26-ops-cli` | `cli.py` status rewrite + `retry` + `runs list/cleanup`; живой AC на db_purecontent | TODO (PC-9) |
