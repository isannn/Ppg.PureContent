# FR-034 plan

## Подход

Jinja2 + vendored htmx + собственный app.css (тёмная тема ppg-hub).
Роуты те же; обработчики возвращают TemplateResponse. Управление —
существующий субпроцесс `python -m purecontent run` + `.run.lock`.

## Файлы

- requirements.txt: +jinja2
- purecontent/web/static/htmx.min.js (vendored), app.css
- purecontent/web/templates/: base, dashboard, items, item, sources,
  runs, search, partials/{run_status, log_tail, items_table}.html
- purecontent/web/app.py: Jinja2Templates, StaticFiles, обработчики на
  шаблоны, POST /control/{stage}, GET /partials/*
- tests/test_web_ui.py: TestClient smoke-роуты + partials + 409 на локе

## Зависимости

Старый html.py остаётся для мелких хелперов (esc/badge внутри Jinja как
filters/globals). Миграция поэкранно; api.py не трогаем.
