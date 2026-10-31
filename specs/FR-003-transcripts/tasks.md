# FR-003: задачи

N — глобальный счётчик задач по проекту (FR-002 закончилась на task-6).
Ветка задачи: `tasks/task-N-<slug>` от `features/FR-003-transcripts`;
закрывается мержем обратно в ветку фичи (GitLab остановлен — мержи локальные).

| # | Ветка | Задача | Статус |
|---|-------|--------|--------|
| task-7 | `tasks/task-7-extract-core` | `extract/subtitles.py` (pick_track, fetch через `ydl.urlopen`, parse_vtt/json3/srv3, dedup_auto), `extract/chunker.py` (Cue, chunk_cues 1200 chars/90 s) — чистые функции; `tests/test_transcripts.py`: парсинг/dedup/чанкер/выбор трека, без сети/БД | DONE (PC-3) |
| task-8 | `tasks/task-8-transcript-pipeline` | `db.py` (+items_for_extract, +get_item, +set_item_extracting, +replace_transcript_chunks, +fail_item); `extract/transcripts.py` (extract_item, run_extract, download_audio, run_transcriber, parse_transcriber_txt); `config.py` (+transcriber_cmd, +transcriber_timeout_sec); `.env.example` | DONE (PC-3) |
| task-9 | `tasks/task-9-extract-cli` | `cli.py`: `extract transcripts --item/--source/--limit/--force` + runs(kind='extract') аудит + чистые ошибки; тесты парсера; живой AC-прогон на `db_purecontent` (+fix: ANY(%s) list-not-tuple, transcriber-check до скачивания) | DONE (PC-3) |
