# FR-010: Export — данные каталога для потребителей

Статус: Approved

## Описание

Отдача каталога наружу: `export` — JSON-дамп items (+ chunks,
summaries, media) для InterviewGrocker и CurriculumNova, плюс
документация схемы и read-only роль `purecontent_ro` на
`db_purecontent` для потребителей, читающих напрямую из БД.

## Функциональные требования

- ФТ-1: CLI `python -m purecontent export [--item ID] [--source ID]
  [--kind video|book|post] [--status extracted|summarized] [-o FILE]`
  → JSON (stdout или файл). Структура:
  `{exported_at, items: [{id, kind, ext_id, title, author, lang,
  status, published_at, source: {id, kind, ref}, meta, chunks: [...],
  summaries: [...], media: [...]}]}`.
- ФТ-2: Фильтры комбинируются: --item/--source/--kind/--status;
  без фильтров — весь каталог. `--no-chunks/--no-summaries/--no-media`
  для облегчённого дампа.
- ФТ-3: Read-only роль: `db/readonly_role.sql` — `purecontent_ro`
  LOGIN + CONNECT/USAGE/SELECT на все таблицы public + ALTER
  DEFAULT PRIVILEGES (как subscope_ro). Применение — вручную
  (документированная команда docker exec), не миграцией.
- ФТ-4: Документация схемы: `docs/schema.md` — таблицы, поля,
  статусы items, kind-значения sources/chunks/media/summaries,
  типичные запросы для потребителей.
- ФТ-5: Дамп детерминирован: ORDER BY items.id; json ensure_ascii=
  False, indent=2, datetime → ISO-строки.

## Нефункциональные требования

- НФТ-1: Новых зависимостей нет — json stdlib, psycopg есть.
- НФТ-2: Большой каталог: items с дочерними таблицами выбираются
  батчами (IN-запросы по 500 ids), не N+1.
- НФТ-3: Секреты в дамп не попадают — только данные каталога.
- НФТ-4: Тесты без БД: сборка item-dict'а/JSON-сериализация —
  чистые функции над dict'ами.

## Критерии приёмки

- [x] AC-1: `export --kind post --limit 2` → валидный JSON с
  items+chunks; фильтры и `--no-*`/` -o` работают.
- [x] AC-2: `db/readonly_role.sql` применён (pgadmin) →
  `purecontent_ro` SELECT'ит (19206 items), запись блокирована.
- [x] AC-3: `docs/schema.md` — все 6 таблиц, enum-значения,
  примеры запросов, формат дампа.
- [x] AC-4: `pytest` — 132 зелёных.

## Out of scope

- Инкрементальный/потоковый экспорт, подписчики, webhooks.
- Применение роли на проде — ручной шаг админа.
