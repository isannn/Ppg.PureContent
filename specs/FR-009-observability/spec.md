# FR-009: Observability — статусы, ошибки, resume

Статус: Approved

## Описание

Сборка операционной видимости пайплайна: агрегированный `status`,
плоские ошибки items, `retry` для failed-итемов, закрытие
«застрявших» running-run'ов. Статусы items и runs-аудит уже есть —
фича добавляет слой отчётности и восстановления поверх них.

## Функциональные требования

- ФТ-1: `status` — расширенный отчёт (существующая команда):
  таблица счётчиков items `kind × status`, кол-во chunk'ов по
  kind, последние N run'ов (kind, status, stats-summary, error),
  top-5 последних failed-items (id, kind, title, stage, error).
- ФТ-2: `retry [--kind video|book|post] [--source ID] [--item ID]
  [--stage transcript|frames|extract|summary]` — сброс
  `status='failed'` (и опционально `needs_ocr`) → `new`, очистка
  `meta.<stage>.error` для стадий без сохранённых результатов.
  Dry-run `--dry` печатает, сколько было бы сброшено.
- ФТ-3: Stale runs: при `run_start` открытые `status='running'`
  run'ы старше 2 часов помечаются `status='error'` +
  `error='stale run auto-closed'`; дополнительно `runs cleanup`
  делает это по требованию. `runs` — новая команда с `list`
  (последние N, фильтр `--kind/--status`) и `cleanup`.
- ФТ-4: После сброса items возвращаются в обычную очередь —
  существующие `extract transcripts/chapters`, `summarize`
  подхватывают `new` без изменений их логики.
- ФТ-5: `status`/`retry`/`runs` — read-only-команды по смыслу
  (кроме retry/cleanup UPDATE'ов), runs-аудит не ведётся.

## Нефункциональные требования

- НФТ-1: Новых зависимостей нет; вся логика — SQL-агрегации в
  `db.py` + простые команды в `cli.py`.
- НФТ-2: Идемпотентность: повторный `retry` без failed — no-op.
- НФТ-3: Ошибки сохраняют человекочитаемый формат — те же сообщения,
  что пишутся в `meta.*.error`.
- НФТ-4: Тесты: SQL-функции на тестовой БД не нужны — покрываем
  сборку отчёта и аргумент-парсинг; логика в SQL проверяется live.

## Критерии приёмки

- [x] AC-1: `status` — матрица `kind × status`, chunk-каунты,
  последние runs, top failed items — на живой БД.
- [x] AC-2: `retry --kind video --dry` → 2 items; `retry` →
  сброшены в `new` (items 3,6 снова в очереди).
- [x] AC-3: `runs list` фильтры ок; `runs cleanup` закрыл stale
  run; hook в `run_start` авто-закрывает running старше 2ч.
- [x] AC-4: `pytest` — 136 зелёных.

## Out of scope

- Backoff/throttle-логика на ретраях (YouTube 429) — отдельная
  тема (scheduler FR-011 или релизная).
- Уведомления/алерты, метрики-Prometheus — web UI FR-012.
