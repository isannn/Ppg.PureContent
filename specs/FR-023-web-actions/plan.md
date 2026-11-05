# FR-023: технический план

## Подход

`web/app.py`: POST-роуты поверх существующего FastAPI.
`run` — `subprocess.Popen([sys.executable, "-m", "purecontent",
"run", "--only", stages])` с stdout→logs/web-run.log; занятость —
проверка `RunLock` файлом (`media/.run.lock` существует → 409).

- `POST /run` — stages как comma-строка (все если пусто); 303→/
- `POST /sources` — kind/ref/title → `db.upsert_source`; 303→/sources
- `POST /sources/{id}/retry` — `ops.run_retry(source_id=)`; 303→/sources
- `POST /sources/{id}/toggle` — `db.set_source_enabled(not enabled)`; 303→/sources
- Формы на dashboard (`run` + input stages) и /sources (+add, retry, toggle кнопки).

## Затрагиваемые компоненты

```
purecontent/web/app.py    # +4 POST роутов, +forms на dashboard/sources
purecontent/web/html.py   # +form helpers если нужно
tests/test_web_actions.py # POST endpoints TestClient
```
