# FR-012: Web UI — каталог PureContent в браузере

Статус: Approved

## Описание

Минимальная веб-морда поверх каталога: просмотр sources/items,
статус-дашборд, детали item (chunks/summaries/media), runs-лог,
кнопка retry для failed-итемов. FastAPI + server-rendered HTML —
без JS-фреймворка, без авторизации (localhost-only, как у
SubScope).

## Функциональные требования

- ФТ-1: `python -m purecontent web [--host 127.0.0.1] [--port 8765]`
  — запускает uvicorn-приложение; default localhost.
- ФТ-2: `/` — dashboard: `kind × status` матрица, последние runs,
  top failed items (данные `ops.build_status_report` → таблицы).
- ФТ-3: `/sources` — список источников (kind, ref, title, enabled,
  items count); `/items?kind=&status=&source_id=&q=&page=` —
  браузер items с фильтрами и пагинацией по 50.
- ФТ-4: `/items/{id}` — детали: метаданные, summaries (секции +
  итог), chunks (первые N + полнотекст по клику через
  `?full=1`), media-кадры (отдача файлов из MEDIA_DIR).
- ФТ-5: `POST /items/{id}/retry` — `ops.run_retry(item_id=id)` →
  redirect назад; `GET /runs` — последние runs.
- ФТ-6: `/media/{id}` — отдача файла кадра (FileResponse с
  проверкой, что путь внутри MEDIA_DIR).

## Нефункциональные требования

- НФТ-1: Зависимости: `fastapi` + `uvicorn` (+`python-multipart`
  не нужен — один POST без тела); шаблоны — Jinja2-строки или
  f-string HTML без отдельного шаблонизатора... jinja2 ставится
  вместе с fastapi-экосистемой — но минимальнее: свои HTML-
  функции, ноль шаблонных файлов.
- НФТ-2: Read-mostly UI: единственная мутация — retry (та же
  функция, что у CLI).
- НФТ-3: Без авторизации и TLS — бинд на localhost по умолчанию;
  `--host 0.0.0.0` на страх пользователя.
- НФТ-4: Тесты: TestClient на FastAPI-приложение, реальная БД не
  нужна — db-слой замокан.

## Критерии приёмки

- [ ] AC-1: `web` поднимается, `/` показывает матрицу и runs на
  живой БД.
- [ ] AC-2: `/sources`, `/items` с фильтрами и пагинацией —
  живой просмотр.
- [ ] AC-3: `/items/{id}` — summaries+chunks+media видны; кадры
  отдаются как картинки.
- [ ] AC-4: POST retry на failed-item → status=new; `pytest`
  зелёный.

## Out of scope

- Авторизация, роли, публичный доступ.
- Редактирование sources/items, запуск пайплайна из UI (кроме
  retry) — читалка + кнопка retry.
- Поиск по тексту chunks (полнотекстовый) — потом, если надо.
