# FR-035 plan

## Подход

Triage — новое поле `items.triage`, ортогональное `status`. Обработка
триаженных items идёт через новый item-scoped CLI `process`, который
веб-морда спавнит субпроцессом (тот же паттерн, что control panel
FR-034: `cmd /c` цепочка + ручной `.run.lock`). Автообработка в
pipeline `run` при `PC_AUTO_PROCESS=0` (default) берёт только
`triage='queued'`; при `=1` — старое поведение, но `skipped`
не обрабатывается никогда (уточнение спеки: «старое поведение» не может
дословно пересиливать гарантию ФТ-3 «Skip — никогда не обрабатывается»).

**Предварительный шаг**: ветка `features/FR-035-inbox-hub` отстала от
`dev` на FR-034 (Jinja/HTMX) — сначала merge `dev` в ветку фичи,
инбокс строим на новом стеке шаблонов.

## Миграция БД (ФТ-1, AC-1)

- `db/schema.sql`: `ALTER TABLE items ADD COLUMN IF NOT EXISTS triage
  TEXT NOT NULL DEFAULT 'inbox'` + `CREATE INDEX IF NOT EXISTS
  items_triage_idx ON items (triage, id DESC)`.
- Backfill в `init-db` (идемпотентный):
  `UPDATE items SET triage='done' WHERE triage='inbox'
   AND status IN ('extracted','summarized')`.
  Известное ограничение: если в будущем появится «вернуть в inbox»
  для обработанного item — init-db его перезапишет; в v1 такого
  действия нет, принимаем.

## Конфиг

- `purecontent/config.py`: `auto_process: bool` из env `PC_AUTO_PROCESS`
  (`1/true/yes` → True; default False). `.env.example` — строчка
  с плейсхолдером.

## Слой БД (`purecontent/db.py`)

- `set_triage(conn, item_ids: list[int], triage: str)` — bulk update.
- `inbox_page(conn, kind, source_id, page, size)` — items с
  `triage='inbox'`, сортировка `id DESC` (новые сверху), join source_ref.
- `items_page(...)` — новый необязательный фильтр `triage` (ФТ-4).
- Выборки обработки `items_for_extract` / `items_for_frames` /
  `items_for_summarize` — параметр `auto_process: bool`:
  - `auto_process=False` → только `triage='queued'`;
  - `auto_process=True` → `triage != 'skipped'` (старое поведение
    для inbox/queued).
  Для single-item выборок (`--item`) фильтр triage НЕ применяется —
  явный ручной запуск важнее флага.
- `drain` не трогаем: он работает по уже обработанным items, triage
  на него не влияет.

## CLI `process` (`purecontent/cli.py` + `purecontent/ops.py`)

Новая команда `python -m purecontent process --item <id> [--item <id>...]`:

1. Для каждого item: проверить `triage='queued'` (не queued → skip,
   идемпотентность AC-3/НФТ).
2. Прогнать item-scoped цепочку по kind и флагам источника, как в
   `run`: video → transcripts → frames → summarize; book → chapters
   → summarize; post → summarize (post-text extraction уже часть
   subscope import — уточнить при реализации по коду).
   Переиспользуются существующие `run_*` хелперы с `item_id=`.
3. Успех (status reached summarized/extracted без error) →
   `triage='done'`; исключение/failed → triage остаётся `queued`,
   status=`failed` — виден в каталоге, retry существующей кнопкой.
4. Запись в `runs` (kind='process') — видимость на dashboard.

## Pipeline (`purecontent/pipeline.py`)

- Стадии sync/scan/subscope — без изменений (только дискавери).
- Стадии transcripts/frames/chapters/summarize получают
  `config.auto_process` внутрь выборок (см. слой БД). При
  `auto_process=False` и пустой очереди queued — естественный no-op,
  дополнительных guard'ов не нужно.

## Web UI (`purecontent/web/`)

- `templates/inbox.html` + `templates/partials/inbox_table.html`:
  таблица по паттерну items (HTMX-фильтры kind/source), колонки:
  чекбокс, id, kind, title, source, published_at/fetched_at, actions.
  Навигация — ссылка в `base.html` + бейдж счётчика inbox в dashboard.
- Роуты в `app.py`:
  - `GET /inbox` + `GET /partials/inbox` — лента с фильтрами.
  - `POST /inbox/process` — form `ids` (multi): валидация, отброс
    уже queued/done/skipped (идемпотентность), `set_triage(queued)`,
    спавн `process --item …` цепочкой под `.run.lock` (паттерн
    `_build_run_cmd` per-source). 303 обратно в `/inbox`.
  - `POST /inbox/skip` — `set_triage(skipped)`, 303.
  - Per-item кнопки в строке — те же POST с одним id.
- `templates/items.html` + `_items_ctx`: фильтр triage (select),
  колонка/бейдж triage (ФТ-4).
- Конфликт с глобальным `run`: тот же `.run.lock`, что и control
  panel — процесс либо захватывает лок, либо 409 как сейчас.

## Файлы

- db/schema.sql, purecontent/config.py, purecontent/db.py
- purecontent/cli.py, purecontent/ops.py, purecontent/pipeline.py
- purecontent/web/app.py, templates/{inbox,items,base}.html,
  templates/partials/inbox_table.html
- .env.example
- tests/test_triage.py (новый), tests/test_web_ui.py (расширить),
  правки существующих тестов выборок под сигнатуру auto_process

## Тесты

- test_triage.py: backfill-миграция идемпотентна; set_triage bulk;
  inbox_page фильтры/пейджинг; выборки extract/summarize уважают
  auto_process и skipped; process-команда: queued→done при успехе,
  не-queued → no-op.
- test_web_ui.py: GET /inbox 200, partials, POST process/skip
  меняют triage, повторный POST идемпотентен.
- Прогон полного pytest (AC-6).

## Зависимости / риски

- Новых pip-зависимостей нет.
- Merge dev→feature до старта (FR-034 Jinja/HTMX) — обязательно,
  иначе инбокс придётся писать дважды.
- Субпроцессная модель Windows-only уже принята в FR-034 (cmd /c) —
  следуем ей же, новых рисков нет.
