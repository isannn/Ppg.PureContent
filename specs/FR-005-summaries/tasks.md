# FR-005: задачи

N — глобальный счётчик задач по проекту (FR-004 закончилась на task-12).
Ветка задачи: `tasks/task-N-<slug>` от `features/FR-005-summaries`;
закрывается мержем обратно в ветку фичи (GitLab остановлен — мержи локальные).

| # | Ветка | Задача | Статус |
|---|-------|--------|--------|
| task-13 | `tasks/task-13-summarize-core` | `summarize/llm.py` (`chat_complete` urllib + retry + SummarizeError), `summarize/summarize.py` чистые части (`clean_text`, `section_chunks`, `missing_seqs`, промпты); `tests/test_summarize.py` без сети | DONE (PC-5) |
| task-14 | `tasks/task-14-summarize-pipeline` | `db.py` (+items_for_summarize, +get_transcript_chunks, +existing_section_seqs, +insert_summary upsert, +delete_item_summaries, +mark_item_summarized, +patch_item_meta); `summarize.py` оркестрация (`summarize_item`, `run_summarize`, resume); `config.py` (+llm_base_url, +llm_api_key); `.env.example` | DONE (PC-5) |
| task-15 | `tasks/task-15-summarize-cli` | `cli.py`: `summarize --item/--source/--limit/--force` + runs(kind='summarize'); тесты парсера; живой AC-прогон с Ollama (fix: --item eligibility) | DONE (PC-5) |
