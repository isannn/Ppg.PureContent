# FR-015: задачи

N — глобальный счётчик задач по проекту (FR-014 закончилась на task-34).
Ветка задачи: `tasks/task-N-<slug>` от `features/FR-015-yt-resilience`.
Jira-ключи: FR-015 = PC-18.

| # | Ветка | Задача | Статус |
|---|-------|--------|--------|
| task-35 | `tasks/task-35-throttle` | `extract/throttle.py` (Throttle, backoff_delays, call_with_retry, is_429); wiring в subtitles/transcripts/frames; `fail_*` + `failed_at`; `config.py` +4 поля; `tests/test_throttle.py` | DONE (PC-33) |
| task-36 | `tasks/task-36-autoretry` | `db.py` items_for_extract/frames — подхват failed+429+retry-after; `.env.example`; живой AC | DONE (PC-34) |
