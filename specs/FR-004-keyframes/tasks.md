# FR-004: задачи

N — глобальный счётчик задач по проекту (FR-003 закончилась на task-9).
Ветка задачи: `tasks/task-N-<slug>` от `features/FR-004-keyframes`;
закрывается мержем обратно в ветку фичи (GitLab остановлен — мержи локальные).

| # | Ветка | Задача | Статус |
|---|-------|--------|--------|
| task-10 | `tasks/task-10-frames-core` | `extract/frames.py`: `download_video` (worstvideo, reuse файла), `scene_timestamps` (ffmpeg showinfo→pts_time), `interval_timestamps` (duration_sec/probe), `merge_times` (dedup <5с), `extract_frames` (jpeg 1280px) — примитивы; `tests/test_frames.py` с замоканными ffmpeg/yt-dlp | DONE (PC-4) |
| task-11 | `tasks/task-11-frames-pipeline` | `db.py` (+items_for_frames, +set_source_frames, +replace_media_frames, +fail_item_frames); `frames.py` оркестрация (`extract_item_frames`, `run_frames`, stats); `config.py` `ffmpeg_bin`; `.env.example` (+fix: restore 'extracted' after frames retry) | DONE (PC-4) |
| task-12 | `tasks/task-12-frames-cli` | `cli.py`: `extract frames --item/--source/--limit/--force` + `sources set <id> --frames on|off` + runs(kind='extract'); тесты парсера; живой AC-прогон | DONE (PC-4) |
