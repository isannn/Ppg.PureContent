# FR-028: Watch Later drain — обработка и вычищение приватного плейлиста

Статус: Approved

## Описание

Сценарий: пользователь кидает ролики в YouTube «Смотреть позже» (playlist
`WL`), PureContent по расписанию подхватывает новые видео, прогоняет их по
стандартному пайплайну (транскрипт → кадры → саммари) и **удаляет
обработанное видео из Watch Later**. Каталог при этом сохраняет полную
информацию об item — факт «обработан и убран из WL» фиксируется в
`items.meta.playlist`, сам item не удаляется.

Две новых вещи:

1. **Авторизованный доступ к YouTube** — WL приватен, resolve/extract
   невозможны без cookies. yt-dlp получает cookies из env-конфига.
2. **Drain-стейдж** — удаление обработанных видео из WL через Innertube
   `browse/edit_playlist` (тот же вызов, что шлёт веб-клиент YouTube) с
   SAPISIDHASH-авторизацией по тем же cookies.

Drain — флаг на источнике (`sources.meta.drain`), валиден только для
плейлиста `list=WL`. Работает и ручным `drain`-вызовом, и стейджем в
`run` после `summarize`.

## Функциональные требования

- ФТ-1: Конфиг авторизации (оба опциональны, приоритет файлу):
  - `PC_YT_COOKIES_FILE` — путь к Netscape cookies.txt;
  - `PC_YT_COOKIES_FROM_BROWSER` — браузер yt-dlp
    (`chrome`/`firefox`/`edge`, с опциональным профилем `browser:profile`).
  Cookie-опции применяются **только где нужна авторизация**: resolve
  источника (`ingest/youtube.py`) и drain-вызовы. Субтитры и скачивание
  аудио/видео остаются анонимными — авторизованной сессии YouTube
  отдаёт SABR-only набор форматов (эксперимент аккаунта,
  yt-dlp#12482), что ломает выбор `bestaudio`/видео-форматов; плюс
  массовые запросы не должны быть привязаны к аккаунту.
- ФТ-2: `sources add https://www.youtube.com/playlist?list=WL` при
  настроенных cookies резолвится как обычный `yt_playlist` —
  `playlist_id='WL'`, items со стандартными метаданными. Попытка без
  cookies → чистый `ResolveError` («playlist is private / login
  required»), run='error'.
- ФТ-3: `sources set <id> --drain on|off` — флаг в `sources.meta.drain`.
  Команда `set` принимает `--frames` и/или `--drain` (минимум один
  флаг обязателен). `--drain on` валиден только для `yt_playlist` с
  `meta.playlist_id='WL'` — иначе отказ с понятным сообщением
  (drain реализован только для Watch Later).
- ФТ-4: Выборка для удаления — items источника(ов) с `meta.drain='true'`:
  - `i.status = 'summarized'` (транскрипт+саммари готовы);
  - `i.meta->'playlist'->>'removed_at' IS NULL` (ещё не убирали);
  - если у источника `meta.frames='true'` — также `i.meta->'frames'`
    присутствует (кадры добыты); иначе кадры не ждём;
  - фильтры `--item`, `--source`, `--limit`.
- ФТ-5: Удаление — POST Innertube `edit_playlist`:
  `playlistId='WL'`, action `ACTION_REMOVE_VIDEO_BY_VIDEO_ID` с
  `removedVideoId=item.ext_id`. Авторизация: `SAPISIDHASH` из cookie
  `SAPISID`/`__Secure-3PAPISID` (берём из cookiejar yt-dlp — единый
  источник cookies). Запрос через `ydl.urlopen` — наследует proxy,
  cookies, socket_timeout; внешний троттлинг — `call_with_retry`
  (FR-015). Cookies обязаны быть настроены — иначе чистый отказ до
  первого запроса.
- ФТ-6: Результат на item:
  - HTTP 200 → `meta.playlist = {removed: true, removed_at, by:'innertube'}`;
  - ответ «видео уже не в плейлисте» (HTTP 400 precondition и т.п.,
    детект по телу/статусу) → тоже помечаем removed (`already_absent:true`)
    — цель достигнута, ретраить не нужно;
  - прочие ошибки → `meta.playlist = {error, failed_at}`, item остаётся
    в выборке — ретрай на следующем прогоне. Ошибка одного item не
    останавливает проход.
- ФТ-7: CLI `drain` (top-level): `--item`, `--source`, `--limit`,
  `--dry` (только показать выборку). Стейдж `drain` в `run`
  регистрируется после `summarize`; без drain-источников стейдж
  no-op со `skipped`-исходом.
- ФТ-8: Аудит: `runs` kind='drain', stats `{removed, already_absent,
  failed, eligible}`; сбой выборки/конфига → run='error'.
- ФТ-9: Item никогда не удаляется из каталога и не меняет status —
  drain пишет только `meta.playlist`. Повторный `sources sync` не
  воскрешает item: удалённые из WL видео просто перестают приходить
  в выдаче (items живут независимо).

## Нефункциональные требования

- НФТ-1: Секреты не светятся: значения cookies/SAPISID не логируются,
  `PC_YT_COOKIES_FILE` в `.env` (не коммитим); в лог/print — только
  факт наличия cookie-конфига.
- НФТ-2: Сетевые вызовы мокируются в тестах (`YoutubeDL`, `urlopen`,
  cookiejar); SAPISIDHASH и разбор ответа — чистые функции, покрыты
  юнит-тестами.
- НФТ-3: Бережливость к YouTube: drain-запросы идут через тот же
  throttle, что и extract (бот-бан IP — известный риск, FR-015);
  дефолтного лимита нет, но `--limit`/`run --limit` режет выборку.
- НФТ-4: DDL не меняется — всё на `sources.meta`/`items.meta` jsonb.

## Критерии приёмки

- [ ] AC-1: `sources add …list=WL` с cookies → source+items; без cookies
  → чистая ошибка, run='error'. *(live — нужны реальные cookies)*
- [ ] AC-2: `sources set <wl-id> --drain on` ставит флаг; на не-WL или
  не-плейлист источнике — отказ. *(live — нужен WL-источник в БД;
  валидация покрыта unit-тестами)*
- [ ] AC-3: `drain --dry` печатает eligible-выборку: только summarized
  items WL-источника без removed_at (+ frames-условие). *(live — на БД)*
- [x] AC-4: Мокнутый urlopen (200) → `meta.playlist.removed`, в `runs`
  корректные stats; повторный прогон — item не в выборке.
- [x] AC-5: Мокнутый urlopen (ошибка) → `meta.playlist.error`, item
  остаётся eligible; 400 «не в плейлисте» → removed+already_absent.
- [x] AC-6: `run` включает стейдж `drain`; без drain-источников — skipped.
- [x] AC-7: `pytest` зелёный без сети (223 теста, 2026-11-26).

## Out of scope

- Удаление из произвольных (не-WL) плейлистов — у них action требует
  setVideoId записи, не videoId; отдельная фича при нужде.
- YouTube Data API v3 / OAuth2-путь (playlistItems.delete).
- Уведомления/TG-отчёты о дрейне.
- Автовключение frames для WL-источника — флаг ставится вручную
  (`sources set --frames on`).
