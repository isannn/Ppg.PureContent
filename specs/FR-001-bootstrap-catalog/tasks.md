# FR-001: задачи

N — глобальный счётчик задач по проекту. Ветка задачи: `tasks/task-N-<slug>`
от `features/FR-001-bootstrap-catalog`; закрывается MR обратно в ветку фичи.
(GitLab сейчас остановлен — мержи локальные, MR-комментарии появятся когда
gitlab-srv поднимется.)

| # | Ветка | Задача | Статус |
|---|-------|--------|--------|
| task-1 | `tasks/task-1-repo-skeleton` | Git bootstrap (init, `main`/`dev`, ветка фичи), `.gitignore`, `AGENTS.md`, `README.md`, `requirements.txt`, каркас пакета (`purecontent/` + `main.py` + пустые `ingest/extract/summarize`), `.env.example` | DONE (PC-13) |
| task-2 | `tasks/task-2-catalog-schema` | `db/schema.sql` (sources/items/chunks/media/summaries/runs + индексы), `db.py` (conn, init_db, db_status), команды `init-db`/`status`; проверка на `db_purecontent` | DONE (PC-14) |
| task-3 | `tasks/task-3-cli-config-log` | `config.py` (dotenv+dataclass), `log.py` (console+rotating file), `cli.py` (argparse сабкоманды, exit codes), `tests/test_smoke.py`, `pytest` зелёный | DONE (PC-15) |
