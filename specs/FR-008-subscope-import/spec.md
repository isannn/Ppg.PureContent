# FR-008: SubScope import — посты телеграм-каналов

Статус: Approved

## Описание

Ingest-шаг: читаем `db_subscope` (SubScope собирает посты tg-каналов)
и переливаем посты enabled-источников в каталог PureContent:
`sources(kind='tg_channel')` + `items(kind='post')` +
`chunks(kind='post_text')`. Целевой потребитель — InterviewGrocker
(каналы с вопросами/тестами).

Подключение read-only по отдельному DSN `SUBSCOPE_CONN` (роль
purecontent_ro на стороне SubScope — её создание вне этой фичи;
коннектимся тем, что есть в env).

## Функциональные требования

- ФТ-1: `SUBSCOPE_CONN` env — DSN `db_subscope`; пусто → чистый
  отказ команды. Только SELECT.
- ФТ-2: CLI `python -m purecontent import subscope [source_id]` —
  без аргумента все enabled-источники в db_subscope (type
  channel/group), с id — один tg source id.
- ФТ-3: На каждый tg-источник: upsert `sources(kind='tg_channel',
  ref=<tg id или @username>)`, title/meta (type, username,
  participants). Посты → `items(kind='post', ext_id=str(msg_id),
  title=первая строка/дата, author=title канала, published_at=date,
  meta={msg_id, grouped_id, views, reply_to_msg_id, media[]})`.
  Текст поста → один `chunks(kind='post_text', seq=0, text)`.
  Посты без текста (только медиа) → item есть, chunk пропускается.
- ФТ-4: Идемпотентность/incremental: `items` unique
  (source_id, ext_id) — существующие пропускаются; новые посты
  подхватываются повторными прогонами (SubScope инкрементально
  дозаливает — watermark не нужен, diff по ext_id).
- ФТ-5: Аудит: `runs(kind='import')` на команду, stats
  `{sources_seen, items_new, chunks_total, posts_skipped_empty}`;
  ошибка коннекта/источника → чистое сообщение, exit≠0 при полном
  фейле.

## Нефункциональные требования

- НФТ-1: Новых зависимостей нет — psycopg уже есть; две коннекции
  (db_subscope read + db_purecontent write).
- НФТ-2: Большие каналы: fetch постов батчами по 1000
  (server-side cursor), insert батчами по 500.
- НФТ-3: media-файлы постов не скачиваем — только ссылки из
  `posts.media` jsonb в item.meta.
- НФТ-4: Тесты без реальной db_subscope: маппинг post→item/chunk —
  чистые функции; SQL-выборка замокана.

## Критерии приёмки

- [x] AC-1: `import subscope` на живой db_subscope (роль
  subscope_ro) → 5 tg_channel sources, 18986 post items,
  13653 post_text chunks; повтор → items_new=0.
- [x] AC-2: посты без текста → items без chunk (empty=5333);
  с текстом → chunk seq=0 полным текстом.
- [x] AC-3: runs kind='import' со stats (ok); `pytest` — 128
  зелёных.

## Out of scope

- Медиа-файлы постов (картинки/доки) — только метаданные.
- Группировка альбомов grouped_id в один пост (v1 — каждый msg_id
  отдельный item).
- Создание read-only роли на db_subscope (документируем SQL в
  plan, исполнение — отдельно).
