# FR-003: технический план

## Подход

Новые модули в `purecontent/extract/`: `subtitles.py` (выбор трека,
загрузка vtt через yt-dlp API, парсинг+dedup), `chunker.py` (окна
cues→chunks), `transcripts.py` (оркестрация item: subs-путь →
fallback whisper → запись). БД-helpers в `db.py`, команда
`extract transcripts` в `cli.py`, env — в `config.py`.

### Субтитровый путь

`get_video_info(url, proxy)` — `extract_info` (не flat, только метаданные;
opts как в FR-002 без `extract_flat`). `pick_track(info)` сканирует
`subtitles` (manual) и `automatic_captions` (auto): порядок
manual ru → manual en → auto ru → auto en; ключ-локаль матчится по
префиксу (`ru` ловит `ru-RU`); пропуск ключей с `live_chat`/`-orig`.
Внутри трека — формат `vtt` → `srv3` → `json3`. Результат
`Track(origin, lang, url, ext)` — чистая функция над dict, тестируется
без сети.

Загрузка текста: `ydl.urlopen(track.url).read()` — opener yt-dlp сам
уважает `proxy` в opts; файлов на диск не пишем, requests не нужен.
`json3`/`srv3` при отсутствии vtt парсим минимально (json3 — список
events с tStartMs/utf8; srv3 — xml `start`/`dur`).

### Парсинг vtt + dedup + чанкинг

`parse_vtt(text) -> list[Cue(start_ms, end_ms, text)]` — свой маленький
парсер: таймкоды `mm:ss.mmm`/`hh:mm:ss.mmm`, strip тегов `<c*>`,
`</c>`, `<b>`, entities (`&amp;` и пр. через `html.unescape`).

`dedup_auto(cues)` — rolling-дубли YouTube автосабов: cue, чей текст
является расширением/повтором предыдущего, склеиваем — берём новый
хвост (longest suffix-prefix overlap по словам).

`chunk_cues(cues, max_chars=1200, max_sec=90) -> list[ChunkRow]` —
накопление окна: seq, t_start_ms первого cue, t_end_ms последнего,
text через пробел. Чистая функция.

### Fallback whisper

Если `pick_track` → None:
1. `download_audio(item, proxy, media_dir)` — yt-dlp
   `format='bestaudio'`, `outtmpl = media/items/<item_id>/audio.%(ext)s`,
   `download()` → путь к файлу.
2. `run_transcriber(cmd_tmpl, audio, out_dir, timeout)` — `shlex`-
   подстановка `{audio}`/`{out}`, `subprocess.run(timeout=...)`,
   timeout/exit≠0 → ExtractError.
3. `parse_transcriber_txt(path) -> list[Cue]` — блоки
   `[hh:mm:ss --> hh:mm:ss]` + опциональный `SPEAKER_XX`; тот же
   chunker.

### Запись в БД (db.py)

- `items_for_extract(conn, item_id, source_id, limit, force)` — items
  `kind='video'` yt_*-источников, status в (`new`,`failed`) при
  `--force`, иначе только `new`.
- `get_item(conn, item_id)` → dict (id, ext_id, meta, status…);
  video URL = `meta->>'webpage_url'` else `watch?v=<ext_id>`.
- `set_item_extracting(conn, item_id)` — status='extracting'.
- `replace_transcript_chunks(conn, item_id, chunks, lang, meta_patch)` —
  одна транзакция: `DELETE chunks WHERE item_id AND kind='transcript'`
  → batch INSERT → `UPDATE items SET status='extracted', lang,
  meta = meta || patch`.
- `fail_item(conn, item_id, error)` — status='failed',
  `meta = meta || {"transcript": {"error": …}}`.

### Оркестрация (transcripts.py)

`extract_item(conn, item, config, force)`:
`set_item_extracting` → subs-путь → fallback → `replace_transcript_chunks`;
исключение → `fail_item` + raise (ловит CLI).
`run_extract(conn, filters, config)` — цикл по items: per-item
try/except, счётчики done/failed/no_subs, прогресс в лог.

### CLI / config

`cli.py`: `extract` subparser → `transcripts` с
`--item/--source/--limit/--force`; run_start('extract') вокруг цикла,
run_finish(ok|error, stats). Один run на команду (не на item).
`config.py`: `transcriber_cmd` (PC_TRANSCRIBER_CMD),
`transcriber_timeout_sec` (PC_TRANSCRIBER_TIMEOUT, default 3600).
`.env.example` — комментарий с примером команды TranscribiroNova.

## Затрагиваемые компоненты

```
purecontent/
├── extract/
│   ├── __init__.py             # docstring
│   ├── subtitles.py            # pick_track, fetch subs, parse_vtt,
│   │                           #  dedup_auto, parse json3/srv3
│   ├── chunker.py              # Cue, chunk_cues
│   └── transcripts.py          # extract_item, run_extract,
│                               #  download_audio, run_transcriber,
│                               #  parse_transcriber_txt
├── db.py                       # +items_for_extract, +get_item,
│                               #  +set_item_extracting,
│                               #  +replace_transcript_chunks, +fail_item
├── cli.py                      # +extract transcripts
├── config.py                   # +transcriber_cmd, +transcriber_timeout_sec
├── .env.example                # +PC_TRANSCRIBER_CMD пример
tests/
└── test_transcripts.py         # pick_track, parse_vtt, dedup,
                                #  chunker, transcriber txt,
                                #  CLI парсер; сеть/субпроцесс замоканы
```

## Зависимости

- Новых pip-зависимостей нет (yt-dlp уже есть; vtt/json3/srv3 парсим
  своим кодом; subprocess для transcriber'а).
- ffmpeg — только в fallback-пути (yt-dlp bestaudio без склейки обычно
  не нуждается в нём; TranscribiroNova использует свой). Проверки
  наличия не делаем — фейл = обычный item fail.
- Живой прогон AC: PC_PROXY для YouTube + установленный
  TranscribiroNova для AC-3.

## Риски / открытые вопросы

- YouTube периодически меняет выдачу subs (429 на auto-captions при
  частых запросах) — retries не делаем, failed-item retry решает.
- `ydl.urlopen` на signed sub-URL — если глючит, запасной вариант:
  `writesubtitles`+`skip_download` в MEDIA_DIR/tmp (спека позволяет).
- Размер bestaudio на длинных видео — сотни МБ; файл оставляем в
  `MEDIA_DIR/items/<id>/` (пригодится для FR-004 переснятия кадров —
  удаление не делаем, политика хранения — отдельная тема).
