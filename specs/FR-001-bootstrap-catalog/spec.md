# FR-001: Repo bootstrap + catalog schema

Статус: Approved

## Описание

Первый рабочий каркас PureContent: python-пакет с CLI и единый каталог-БД
`db_purecontent` на центральном Postgres (`postgres-central-srv`, :5433).
Каталог — сердце системы: все последующие фичи (YouTube FR-002..005, книги
FR-006/007, SubScope FR-008) пишут источники, элементы и чанки контента в эту
схему; потребители (InterviewGrocker, CurriculumNova) читают её через
read-only доступ (FR-010).

Модель данных (по мотивам SubScope — source → items → chunks, аудит `runs`):

```
sources ──< items ──< chunks
               │────< media     (кадры, FR-004 — таблица сразу)
               └────< summaries (выжимки, FR-005 — таблица сразу)
runs (аудит прогонов, FR-009 — таблица сразу)
```

## Функциональные требования

- ФТ-1: Структура репо: пакет `purecontent/` (`__main__.py`, `cli.py`,
  `config.py`, `db.py`, `log.py`; пустые пакеты `ingest/`, `extract/`,
  `summarize/` — точки роста), `db/schema.sql`, `tests/`, `requirements.txt`,
  `.env.example`, `.gitignore`, `README.md`, `AGENTS.md`.
- ФТ-2: Конфиг только через env/`.env` (python-dotenv), без хардкода и
  секретов в репо: `PG_CONN`, `PC_PROXY` (socks5 для YouTube, пусто = прямое
  соединение), `MEDIA_DIR`, `OLLAMA_URL`, `LLM_MODEL`, `LOG_LEVEL`.
- ФТ-3: `db/schema.sql` — таблицы:
  - `sources` — источник контента: `id`, `kind` (`yt_video`/`yt_playlist`/
    `yt_channel`/`book_dir`/`tg_channel`), `ref` (url/path/tg id),
    `title`, `enabled`, `meta jsonb`, `created_at`, `last_seen_at`;
    unique `(kind, ref)`.
  - `items` — единица контента (видео, книга, пост): `id`, `source_id→sources`,
    `kind` (`video`/`book`/`post`), `ext_id` (yt id / path / msg_id), `title`,
    `author`, `lang`, `duration_sec`, `pages`, `published_at`, `path`,
    `size_bytes`, `sha256`, `status` (`new`/`extracting`/`extracted`/
    `summarized`/`failed`/`needs_ocr`), `meta jsonb`, `fetched_at`;
    unique `(source_id, ext_id)`.
  - `chunks` — фрагмент контента: `id`, `item_id→items`, `seq`, `kind`
    (`transcript`/`chapter`/`post_text`), `t_start_ms`, `t_end_ms`,
    `heading` (глава), `text`, `meta jsonb`; unique `(item_id, seq)`.
  - `media` — файлы-артефакты (кадры и пр.): `id`, `item_id→items`, `kind`,
    `t_ms`, `path`, `size_bytes`; unique `(item_id, kind, t_ms, path)` —
    уточнить в plan.
  - `summaries` — выжимки: `id`, `item_id→items`, `level` (`section`/`item`),
    `seq`, `model`, `prompt`, `text`, `created_at`;
    unique `(item_id, level, seq)`.
  - `runs` — аудит: `id`, `kind`, `source_id→sources NULL`, `item_id NULL`,
    `started_at`, `finished_at`, `status`, `stats jsonb`, `error`.
  - индексы: `items(source_id)`, `items(status)`, `chunks(item_id)`,
    `media(item_id)`, `summaries(item_id)`, `runs(started_at)`.
- ФТ-4: CLI `python -m purecontent <command>` (argparse): `init-db`
  (применить schema.sql, идемпотентно), `status` (коннект к PG, наличие
  таблиц, счётчики), `--help`. Код возврата 0/ненулевой при ошибке.
- ФТ-5: Логирование `logging`: консоль + `logs/purecontent.log` (rotating
  file), уровень из `LOG_LEVEL`.
- ФТ-6: `AGENTS.md` из шаблона TeleCoder, заполненный под PureContent (стек,
  SDD-процесс, git-flow, дефолтные НФТ, команды запуска).
- ФТ-7: Git bootstrap: `git init`, ветки `main`/`dev`, `.gitignore`
  (`.env`, `venv`, `media/`, `logs/`, `__pycache__`), начальный коммит.

## Нефункциональные требования

- НФТ-1: Python 3.11+; зависимости зафиксированы в `requirements.txt`
  (минимум: psycopg[binary] v3, python-dotenv; yt-dlp/прочее — в своих фичах).
- НФТ-2: `init-db` идемпотентен (`CREATE TABLE IF NOT EXISTS`), повторный
  запуск — no-op без ошибок.
- НФТ-3: Подключение к БД ленивое — команды, которым БД не нужна (`--help`),
  работают без PG; ошибки коннекта — понятное сообщение, не traceback.
- НФТ-4: Саму БД `db_purecontent` и роль создаёт админ центрального PG
  (инструкция в README); `init-db` применяет схему к БД из `PG_CONN`.
- НФТ-5: `.env` и секреты не коммитятся; `.env.example` — с плейсхолдерами.

## Критерии приёмки

- [ ] AC-1: `python -m purecontent init-db` на пустой `db_purecontent`
  создаёт все таблицы; повтор — без ошибок, ничего не ломает.
- [ ] AC-2: `python -m purecontent status` печатает: коннект ОК, список
  таблиц, количество строк в каждой.
- [ ] AC-3: `python -m purecontent --help` перечисляет команды; неизвестная
  команда → понятная ошибка, exit code ≠ 0.
- [ ] AC-4: Без `PG_CONN`/`postgres` `status` завершается осмысленной
  ошибкой, не трейсбеком.
- [ ] AC-5: `pytest` зелёный (smoke: импорт пакета, конфиг, парсинг CLI).
- [ ] AC-6: `git log` — начальный коммит; ветки `main`, `dev`;
  `git status` чист; `.env` в игноре.

## Out of scope

- Любой реальный ingest: YouTube/книги/SubScope — FR-002 и далее.
- Миграционный фреймворк (alembic) — пока один schema.sql; при росте
  вернёмся.
- Планировщик, web UI, OCR.
- Jira/GitLab-карточки — двигает TeleCoder.
