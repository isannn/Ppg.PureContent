# FR-028: Plan — Watch Later drain

Статус: Draft

## Подход

Два блока: (1) cookie-конфиг для всех yt-dlp вызовов → приватный WL
резолвится штатным `sources add`; (2) drain-модуль — выборка обработанных
items + удаление из WL через Innertube `edit_playlist` с SAPISIDHASH.
Всё удаление идёт через `ydl.urlopen` — бесплатно получаем proxy,
cookiejar и socket_timeout из уже настроенного yt-dlp.

## Затрагиваемые файлы

| Файл | Что |
|---|---|
| `purecontent/config.py` | +`yt_cookies_file`, `yt_cookies_from_browser`; env `PC_YT_COOKIES_FILE`, `PC_YT_COOKIES_FROM_BROWSER` |
| `.env.example` | документировать новые переменные |
| `purecontent/ytcookies.py` (новый) | `cookie_opts(config)→dict` (cookiefile/cookiesfrombrowser), `browser_spec(str)→tuple` парсер `browser[:profile]`, `load_cookiejar(config)→CookieJar` через `YoutubeDL(cookie_opts)`, `find_sapisid(jar)`, `sapisid_hash(sapisid, origin, ts)` |
| `purecontent/ingest/youtube.py` | `_extract(url, proxy, cookie_opts)` — merge cookie-опций; `resolve_source(url, proxy, cookies=None)` — сигнатура обратно-совместима |
| `purecontent/extract/subtitles.py` | `_ydl_opts` +`cookies` параметр; `get_video_info`/`fetch_subs` пробрасывают `cookie_opts(config)` где config доступен |
| `purecontent/extract/transcripts.py` | `download_audio` — `opts.update(cookie_opts(config))` |
| `purecontent/db.py` | `items_for_drain(conn,item_id,source_id,limit)`, `set_source_drain(conn,source_id,on)`, `get_source(conn,id)` (meta для валидации WL) |
| `purecontent/ingest/drain.py` (новый) | `INNERTUBE_*` константы, `build_edit_payload(vid)`, `remove_video(ydl,vid,sapisid)→'removed'\|'already_absent'`, `is_absent_response(status,body)`, `run_drain(conn,config,...)` |
| `purecontent/pipeline.py` | стейдж `drain` после `summarize`; no drain-sources → `skipped` |
| `purecontent/cli.py` | `sources set`: `--frames`/`--drain` (минимум один); команда `drain` (`--item/--source/--limit/--dry`) |
| `tests/` | `test_ytcookies.py`, `test_drain.py`; правки `test_youtube_resolve.py` под новый аргумент |

## Ключевые детали реализации

- `cookie_opts`: file приоритетнее browser; пусто → `{}` (поведение
  как раньше). `cookiesfrombrowser` — tuple `(browser, profile?)`.
- `remove_video`: POST `youtubei/v1/browse/edit_playlist`, body
  `{context.client{WEB,ver}, playlistId:'WL', actions:[{ACTION_REMOVE_
  VIDEO_BY_VIDEO_ID, removedVideoId}]}`, заголовки `Authorization:
  SAPISIDHASH`, `X-YouTube-Client-*`, `Origin`. Через `call_with_retry`.
- `is_absent_response`: HTTPError 400 с `FAILED_PRECONDITION`/`not in
  playlist` в теле → already_absent.
- `items_for_drain` SQL: `s.kind='yt_playlist' AND s.meta->>'drain'='true'
  AND i.status='summarized' AND i.meta->'playlist'->>'removed_at' IS NULL
  AND (s.meta->>'frames' IS DISTINCT FROM 'true' OR i.meta->'frames'
  IS NOT NULL)`.
- Запись результата — существующий `db.patch_item_meta`:
  `{"playlist": {"removed": true, "removed_at": ..., "already_absent"?}}`
  или `{"playlist": {"error": ..., "failed_at": ...}}`.
- `set --drain on` валидация: `kind='yt_playlist' AND ref LIKE '%list=WL'`.
- Drain-stейдж без источников с drain → `"skipped:no drain sources"`.

## Зависимости

- Внешних зависимостей нет: `requests` не нужен — `yt_dlp.networking.Request`
  + `ydl.urlopen` (PySocks уже в requirements).
- Требует ручного шага у пользователя: экспорт cookies.txt либо
  `PC_YT_COOKIES_FROM_BROWSER` в `.env` — без этого drain недостижим
  (чистая ошибка на старте стейджа).

## Тесты

- `test_ytcookies`: `browser_spec` парсер, `cookie_opts` приоритет/пусто,
  `sapisid_hash` (известный вектор sha1), `find_sapisid` на фиктивном jar.
- `test_drain`: `build_edit_payload`, `is_absent_response` (400+body),
  `remove_video` с мокнутым `ydl.urlopen` (200/absent/500/HTTPError),
  `run_drain` на sqlite-подобном фейке conn? — нет: мок `db.*` как в
  существующих тестах (проверить паттерн: тесты db не ходят в PG —
  фейк-conn/fetchall).
- `test_youtube_resolve`: `resolve_source(url, proxy, cookies={...})`
  пробрасывает cookie-опции в `YoutubeDL`.

## Риски

- yt-dlp `cookiesfrombrowser` на Win/Chrome может требовать закрытый
  браузер (App-Bound Encryption) → документируем cookies.txt как
  рекомендуемый путь.
- Innertube endpoint/параметры могут протухнуть → `DrainError` с телом
  ответа в лог, item ретраится; клиентская версия — константа в коде.
