# FR-024: Дашборд прогресса — coverage + ETA

Статус: Approved

## Описание

Status-страница показывает статусы, но не «картину» — сколько
всего обработано и сколько осталось. Фича: `status --progress`
+ web `/progress` — coverage по стадиям + ETA по последним runs.

## Функциональные требования

- ФТ-1: Coverage-матрица: для каждого `items.kind` —
  total, с chunks, с summaries, с media; % обработанных.
- ФТ-2: ETA: из последних 5 `runs(kind='extract'|'summarize')`
  — средняя скорость items/час → оценка оставшегося времени
  на pending-items того же kind.
- ФТ-3: `status --progress` — текстовый блок; `/progress` —
  таблица в web.
- ФТ-4: Всё из SQL — без новых таблиц.

## Критерии приёмки

- [x] AC-1: `status --progress` — coverage+ETA по kinds.
- [x] AC-2: `/progress` в web — то же таблицей.
- [x] AC-3: `pytest` зелёный.

## Out of scope

- Реалтайм-прогресс внутри одного run.
