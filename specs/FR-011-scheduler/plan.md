# FR-011: технический план

## Подход

Новый модуль `purecontent/pipeline.py` — реестр стадий +
оркестратор с lock-файлом. Каждая стадия — обёртка над
существующими `run_*`/`scan`-функциями. `run` — команда в `cli.py`.

### pipeline.py

- `STAGES: OrderedDict[str, Stage]` — имя → `Stage(fn, needs_subscope)`:
  - `sync` — для каждого enabled yt-source (`db.sources_for_sync`)
    → `youtube.sync_source`
  - `scan` — `books.run_scan(conn, config)`
  - `subscope` — `subscope.run_import(cconn, sconn)`; пропускается
    если `config.subscope_conn` пуст → outcome `skipped`
  - `transcripts` — `transcripts.run_extract(conn, config, limit)`
  - `frames` — `frames.run_frames(conn, config, limit)`
  - `chapters` — `chapters.run_chapters(conn, config, limit)`
  - `summarize` — `summarize.run_summarize(conn, config, limit)`
- `select_stages(only, skip) -> list[str]` — валидация имён
  (ValueError на неизвестных), порядок STAGES.
- `RunLock` — контекстный менеджер: создаёт
  `MEDIA_DIR/.run.lock` (O_EXCL); при занятом — `LockBusy`;
  снимает в `__exit__` + `Path.unlink`; `--force` пропускает
  проверку. Timestamp+pid внутрь файла.
- `run_pipeline(config, only, skip, limit, force, dry) ->
  dict[str, outcome]` — lock → loop по стадиям: try/except на
  stage-функции → outcome `ok`/`error: msg`/`skipped` +
  `time.monotonic` длительность; финальная таблица в stdout;
  raises `PipelineFailed` если хотя бы один error (→ exit 1 в CLI).
- Под-БД: общий `conn` для каталога + `sconn` лениво только для
  subscope-стадии.

### CLI

`cli.py`: `run` subparser — `--only`, `--skip`, `--limit`,
`--force`, `--dry`; `_cmd_run` → `pipeline.run_pipeline`.

### Пример планировщика ОС (в plan для документации)

Task Scheduler (Windows):
```
schtasks /create /tn "PureContent run" /sc hourly /tr
  "D:\projects\ppg\Ppg.PureContent\.venv\Scripts\python.exe
   -m purecontent run"
```
(рабочая директория — корень репо; `.env` подхватится
load_dotenv из config).

## Затрагиваемые компоненты

```
purecontent/
├── pipeline.py          # STAGES, select_stages, RunLock, run_pipeline
├── cli.py               # +run command
tests/
└── test_pipeline.py     # select_stages, RunLock, run_pipeline с моками
docs/
└── scheduler.md         # примеры Task Scheduler / cron
```

## Зависимости / риски

- Новых pip-зависимостей нет.
- `db.sources_for_sync` — проверить точное имя существующего
  helper'а для enabled yt-источников (иначе добавить маленький
  запрос).
- Lock-файл при убитом процессе остаётся — `--force` как обход;
  в lock пишется pid+time для диагностики.
- subscope-stage без DSN → `skipped`, не error.
