# FR-023: Web UI actions — кнопки управления

Статус: Approved

## Описание

Web-сейчас читалка + один retry-кнопка на item. Добавляем
кнопки управления: запуск пайплайна, добавление источника,
retry по источнику — чтобы оператор мог гонять пайплайн из браузера.

## Функциональные требования

- ФТ-1: `POST /run` — запускает `purecontent run` с `--only
  <stages>` (чекбоксы) как фоновой subprocess; статус запуска —
  на дашборде (`meta.last_run` в БД или файл `.run_status`).
  Один прогон за раз — занятый → 409.
- ФТ-2: `POST /sources` — добавляет источник (kind=yt_video|
  yt_playlist|yt_channel|tg_channel, ref, title) через
  `db.upsert_source`.
- ФТ-3: `POST /sources/{id}/retry` — `ops.run_retry(source_id=)`
  → редирект на /sources.
- ФТ-4: `POST /sources/{id}/toggle` — `enabled` flip
  (db.set_source_enabled).
- ФТ-5: Кнопки на страницах: дашборд — `[run]` + форма stages;
  /sources — `+add`, `[retry]`, `[on/off]` у каждого.
- ФТ-6: Мутации только POST; CSRF out of scope (localhost).

## Нефункциональные требования

- НФТ-1: `run` — subprocess.Popen (`sys.executable -m purecontent
  run`), не блокирует запрос; stdout → log-файл в logs/.
- НФТ-2: Состояние прогона — `media/.run.lock` (уже есть) +
  показ последнего run из `runs`-таблицы.
- НФТ-3: Формы — строки html (без JS), как остальной UI.
- НФТ-4: Тесты: POST endpoints через TestClient (redirect 303,
  source add, retry).

## Критерии приёмки

- [ ] AC-1: POST /sources создаёт источник видимый в списке;
  toggle меняет enabled; retry → 303.
- [ ] AC-2: POST /run запускает фоновой `run` (виден в
  `runs` как running); повторный → 409.
- [ ] AC-3: `pytest` зелёный.

## Out of scope

- Аутентификация/роли.
- Live-лог запущенного прогона (смотреть в files/logs).
