# FR-035 tasks

- [x] task-68: merge dev → features/FR-035-inbox-hub (подтянуть FR-034 Jinja/HTMX)
- [x] task-69: schema + migration — triage column, index, backfill в init-db,
      config.auto_process (PC_AUTO_PROCESS), .env.example
- [x] task-70: db layer — set_triage, inbox_page, triage-фильтр в items_page,
      auto_process/skipped в выборках extract/frames/summarize
- [x] task-71: CLI `process` — item-scoped цепочка, queued→done, runs-запись
- [x] task-72: pipeline — прокидывание auto_process в стадии обработки
- [x] task-73: web /inbox — inbox.html + partials, POST process/skip,
      навигация, triage-фильтр и бейдж в /items
- [x] task-74: tests — test_triage.py, расширение test_web_ui.py, полный pytest
- [x] task-75: live verify — init-db на продовой базе, ingest → inbox,
      process → done (AC-1..AC-5)
