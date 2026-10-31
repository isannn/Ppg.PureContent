# FR-002: задачи

N — глобальный счётчик задач по проекту (FR-001 закончилась на task-3).
Ветка задачи: `tasks/task-N-<slug>` от `features/FR-002-youtube-resolve`;
закрывается мержем обратно в ветку фичи (GitLab остановлен — мержи локальные).

| # | Ветка | Задача | Статус |
|---|-------|--------|--------|
| task-4 | `tasks/task-4-youtube-resolve-core` | `purecontent/ingest/youtube.py`: classify_url, yt-dlp flat-playlist resolve, каноникализация ref, маппинг entry→item, shorts-фильтр (`SHORTS_MAX_SEC=60`), `filter_new`; `yt-dlp>=2026.8.19` + `PySocks` в requirements; `tests/test_youtube_resolve.py` (yt_dlp замокан, без сети/БД) | DONE (PC-2) |
| task-5 | `tasks/task-5-catalog-repo` | `db.py` helpers: `upsert_source` (ON CONFLICT (kind,ref) + last_seen_at), `existing_ext_ids`, `insert_items` (батчи по 500, коммит на батч), `run_start`/`run_finish`, `list_sources` | DONE (PC-2) |
| task-6 | `tasks/task-6-sources-cli` | `cli.py`: subparser `sources` + `add <url>`/`list`/`sync [id]`; сквозной runs-аудит (resolve, stats items_total/items_new/items_skipped_shorts); чистые ошибки, exit≠0; тесты парсера | DONE (PC-2) |
