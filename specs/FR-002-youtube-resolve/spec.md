# FR-002: YouTube source resolve

Статус: Approved

## Описание

Первый реальный ingest: команда `sources add <url>` резолвит YouTube-ссылку
(видео / плейлист / канал) через yt-dlp в режиме flat-playlist — только
метаданные, без скачивания медиа. Результат пишется в каталог: запись в
`sources` + строки в `items` (title, duration, channel, upload_date).
Повторный резолв (re-resolve) подхватывает новые видео источника —
инкрементально, watermark = уже существующий список items.

Дальше по этим items работают FR-003 (транскрипты), FR-004 (кадры),
FR-005 (выжимки). Shorts в каталог не попадают — не интересуют (ФТ-9).

## Функциональные требования

- ФТ-1: CLI `python -m purecontent sources add <url>` — определение типа
  ссылки и резолв через yt-dlp:
  - видео (`watch?v=`, `youtu.be`) → source `yt_video`, 1 item;
  - плейлист (`list=`) → `yt_playlist`, N items;
  - канал (`/@handle`, `/channel/UC…`, `/c/`, `/user/`) → `yt_channel`,
    items из вкладки видео канала;
  - `/shorts/` URL → чистый отказ («shorts не поддерживаются»), exit ≠ 0.
- ФТ-2: На каждый item: `kind='video'`, `ext_id` = YouTube video id,
  `title`, `author` (имя канала), `duration_sec`, `published_at`
  (upload_date), `lang` (если есть), `meta` (webpage_url, channel_id,
  playlist_id для items из плейлиста), `status='new'`, `fetched_at=now()`.
  В `sources`: `ref` = канонический URL источника, `title` = имя канала/
  плейлиста/видео, `meta` (uploader_id и пр.).
- ФТ-3: Идемпотентность. `sources` unique `(kind, ref)` — повторный `add`
  того же источника обновляет `title`/`last_seen_at`, дублей нет.
  `items` unique `(source_id, ext_id)` — существующие пропускаются,
  новые вставляются (метаданные существующих не трогаем — первичный
  снимок эталонный).
- ФТ-4: `sources sync [id]` — повторный резолв: без аргумента — все
  `enabled` источники `yt_*`, с `id` — конкретный. Новые видео → новые
  items (инкремент по факту diff списка ext_id, отдельный watermark
  не нужен). Обновляет `sources.last_seen_at`.
- ФТ-5: `sources list` — таблица источников: id, kind, ref, title,
  enabled, кол-во items, last_seen_at.
- ФТ-6: Прокси `PC_PROXY` (socks5) → yt-dlp `proxy`; пусто — прямое
  соединение.
- ФТ-7: Аудит: каждая операция add/sync → запись в `runs`
  (`kind='resolve'`, `source_id`, `started_at/finished_at`,
  `status` running|ok|error, `stats` {items_total, items_new}, `error`).
- ФТ-8: Ошибки — понятное сообщение без traceback, exit ≠ 0; при падении
  mid-resolve run фиксируется со status='error' и текстом ошибки.
- ФТ-9: Shorts исключаются: вкладка канала `/videos` сама не содержит
  shorts-таба; дополнительно фильтр на уровне entry — URL с `/shorts/`
  и/или `duration <= 60` сек (порог в коде, константа). Кол-во
  отфильтрованных — в лог и `stats.items_skipped_shorts`.

## Нефункциональные требования

- НФТ-1: yt-dlp — зависимость в `requirements.txt` (pinned минимальная
  версия, опубликованная ≥7 дней назад). Только extract метаданных:
  `extract_flat`/`--flat-playlist`, без скачивания и без cookie/oauth.
- НФТ-2: Большие каналы могут резолвиться долго — нормально; прогресс в
  лог (каждые N items). Без прогресс-бара.
- НФТ-3: Сетевая ошибка / приватный плейлист / несуществующий URL →
  чистый выхлоп + run='error'; частично вставленные items не откатываем
  (следующий sync доберёт).
- НФТ-4: Тесты мокают yt-dlp (`yt_dlp.YoutubeDL.extract_info`) — сеть в
  pytest не ходит.

## Критерии приёмки

- [x] AC-1: `sources add <video-url>` → `sources(yt_video)` + 1 item с
  заполненными title/author/duration_sec/published_at.
- [x] AC-2: `sources add <playlist-url>` → `sources(yt_playlist)` + N
  items с корректными ext_id.
- [x] AC-3: `sources add <channel-url>` → `sources(yt_channel)` + items
  (uploads канала).
- [x] AC-4: Повторный `add` того же URL → нет дублей, `last_seen_at`
  обновлён. `sources sync` после нового видео в источнике → добавлены
  только новые items (`stats.items_new` корректен).
- [x] AC-5: `sources list` показывает добавленные источники и счётчики.
- [x] AC-6: В `runs` есть запись о каждом add/sync с корректным status и
  stats; ошибочный URL → run='error' + чистое сообщение, exit ≠ 0.
- [x] AC-7: `pytest` зелёный без сети (yt-dlp замокан).
- [x] AC-8: `/shorts/` URL → отказ; в выдаче канала/плейлиста шорты
  отфильтрованы (нет items с `/shorts/` в meta.webpage_url и
  duration ≤ 60), счётчик `items_skipped_shorts` корректен.

Прогон 2026-10-31: видео `dQw4w9WgXcQ` → 1 item; плейлист ReBrain Docker
→ 9 items; канал `@rebrainme` → 205 items; повторный add через `youtu.be/`
→ 0 дублей; `sync` всех трёх источников → items_new=0; `/shorts/` →
отказ exit 1; `pytest` — 32 зелёных.

## Out of scope

- Скачивание видео/аудио, субтитры и транскрипты (FR-003), кадры
  (FR-004), выжимки (FR-005).
- Shorts не ингестируются совсем (ФТ-9); live/streams вкладки канала
  не разделяем — берём только `/videos`.
- Планировщик (FR-011), web UI (FR-012).
