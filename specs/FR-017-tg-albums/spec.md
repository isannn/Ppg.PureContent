# FR-017: Альбомы tg — grouped_id → один item

Статус: Approved

## Описание

В Telegram фото/доки одного сообщения-альбома шарят `grouped_id`,
но при импорте каждый кусок стал отдельным `post`-item — альбомы
разбиты на 2-7 items и дублируют контент в выборках. Фича собирает
`album`-items по (source, grouped_id) — по паттерну `digest`.

## Функциональные требования

- ФТ-1: `album [--source ID] [--force]` — команда: находит группы
  постов с `meta.grouped_id` не-null (≥2 постов в группе) и создаёт
  `items(kind='album', ext_id='album-<src>-<grouped_id>')`.
- ФТ-2: Текст альбома — один `post_text`-chunk: конкатенация
  текстов членов по published_at, разделитель `\n\n---\n\n`,
  заголовок `# album <ref> <grouped_id>`; члены без текста не
  включаются.
- ФТ-3: `meta` альбома: `{album: true, grouped_id, member_ids:
  [<item id>…], post_count}`; дата — min(published_at) членов.
- ФТ-4: Члены альбома получают `meta.album_of = <album_item_id>`
  — трассировка в обе стороны.
- ФТ-5: Инкрементальность: существующий ext_id пропускается;
  `--force` пересоздаёт; новые члены группы на повторном импорте
  отражаются при `--force`.
- ФТ-6: `runs(kind='album')` со stats {albums_created,
  members_linked}; альбомы обрабатываются `summarize --kind
  album` автоматически (chunk-kind map).

## Нефункциональные требования

- НФТ-1: Без новых зависимостей; группировка одним SQL.
- НФТ-2: Члены остаются `kind='post'` — сырые данные не теряются;
  потребители могут фильтровать `NOT meta ? 'album_of'` чтобы
  видеть только не-альбомные посты + альбомы.
- НФТ-3: Тесты: сборка текста/filters — чистые функции.

## Критерии приёмки

- [x] AC-1: `album` → **2111 album-items** (26642..28752) с
  chunk + `meta.member_ids`; **7833 членов** с `meta.album_of`.
- [x] AC-2: повторный `album` → `albums_created=0` — инкремент;
  `album` в `_CHUNK_KIND_FOR` → `summarize --kind album` готов.
- [x] AC-3: `runs(kind='album')` ok со stats; `pytest` — 169
  зелёных.

## Out of scope

- Скачивание/слияние медиа альбомов (FR-018 отдельная фича).
- Удаление дублирующих post-items (оставляем членов).
