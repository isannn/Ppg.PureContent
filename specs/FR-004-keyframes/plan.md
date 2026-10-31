# FR-004: технический план

## Подход

Новый модуль `purecontent/extract/frames.py` — скачивание видео,
scene-detect и interval-dedup, извлечение кадров ffmpeg'ом. БД-helpers
в `db.py`, команды `extract frames` + `sources set` в `cli.py`,
`ffmpeg_bin` в `config.py`. Паттерны — как в FR-003 (ItemResult,
run_extract-цикл, replace-семантика, lazy import в cli).

### Детекция и извлечение (frames.py)

- Константы: `SCENE_THRESHOLD=0.3`, `FRAME_INTERVAL_SEC=300`,
  `MIN_GAP_SEC=5`, `JPEG_Q=4`, `MAX_WIDTH=1280`.
- `download_video(item_id, url, proxy, media_dir) -> Path` — reuse
  `media/items/<id>/video.*` если есть; иначе yt-dlp
  `format='worstvideo/worst'`, `outtmpl=video.%(ext)s`.
- `scene_timestamps(video, ffmpeg) -> list[int]` —
  `ffmpeg -hide_banner -i v -vf "select='gt(scene,0.3)',showinfo" -f null -`,
  парсим stderr `pts_time:([\d.]+)` → ms.
- `interval_timestamps(duration_sec, step) -> list[int]` — duration из
  `items.duration_sec`; None → probe `ffmpeg -i` → парсим
  `Duration: HH:MM:SS.ms` из stderr.
- `merge_times(scene, interval, min_gap_ms) -> list[int]` — отсортированное
  слияние, drop времени ближе min_gap к уже принятому (ранний wins).
  Чистая функция.
- `extract_frames(video, times_ms, frames_dir, ffmpeg) -> list[dict]` —
  per ts: `ffmpeg -y -ss <sec> -i v -frames:v 1 -vf scale='min(1280,iw)':-2
  -q:v 4 f%05d_t<ms>.jpg`; собираем {t_ms, rel_path, size_bytes};
  rel path относительно media_dir (`items/<id>/frames/...`).
- `extract_item_frames(conn, item, config) -> ItemResult` — reuse-паттерн
  FR-003: download_video → scene+interval → merge → extract →
  `db.replace_media_frames` + meta_patch `{"frames": {frames, detector,
  video, error:null}}`; исключение → `db.fail_item_frames`.
- `run_frames(conn, config, item_id, source_id, limit, force)` — цикл,
  stats {items_done, items_failed, frames_total}, stdout-строка на item.

### БД (db.py)

- `items_for_frames(conn, item_id, source_id, limit)` —
  `i.kind='video' AND i.status='extracted'` + `s.meta->>'frames'='true'`
  — только когда фильтры не заданы; `--item`/`--source` снимают
  opt-in/другие фильтры источника (item — вообще без фильтра статуса,
  даёт retry после failed).
- `set_source_frames(conn, source_id, enabled)` —
  `meta = meta || {"frames": bool}`, возврат строки.
- `replace_media_frames(conn, item_id, rows, meta_patch)` — одна tx:
  `DELETE media WHERE item_id AND kind='frame'` → batch INSERT
  (item_id, kind='frame', t_ms, path, size_bytes) →
  `UPDATE items SET meta = meta || patch`.
- `fail_item_frames(conn, item_id, error)` — status='failed',
  `meta || {"frames":{"error":…}}` (top-level merge — meta.transcript
  не затирается).

### CLI / config

- `cli.py`: `extract frames --item/--source/--limit/--force`
  (зеркало transcripts); `sources set <id> --frames on|off`.
  run_start('extract') вокруг цикла; exit 1 при полном фейле.
- `config.py`: `ffmpeg_bin` (env `FFMPEG_BIN`, default `"ffmpeg"`).
- `.env.example`: `# FFMPEG_BIN=ffmpeg`.

## Затрагиваемые компоненты

```
purecontent/
├── extract/frames.py       # download_video, scene/interval/merge,
│                           #  extract_frames, extract_item_frames, run_frames
├── db.py                   # +items_for_frames, +set_source_frames,
│                           #  +replace_media_frames, +fail_item_frames
├── cli.py                  # +extract frames, +sources set
├── config.py               # +ffmpeg_bin
├── .env.example            # +FFMPEG_BIN
tests/
└── test_frames.py          # merge_times, pts_time/Duration парсинг,
                            #  interval gen, ffmpeg/ydl замоканы, CLI парсер
```

## Зависимости

- Новых pip-зависимостей нет: ffmpeg/ffprobe-бинарь с PATH
  (проверено: ffmpeg 7.1.1 установлен), yt-dlp уже в requirements.
- Живой AC-прогон: PC_PROXY для скачивания worstvideo; диск ~200МБ
  на 2ч-видео.

## Риски / открытые вопросы

- `worstvideo` иногда без аудио — нормально, кадры аудио не нужны.
- Длинные видео: scene-detect идёт сквозным проходом ffmpeg — минуты
  на час видео; прогресс в лог на каждый item, per-item fail не роняет.
- 429 timedtext к видео-стримам отношения не имеет, но общий throttling
  возможен — retry через --force/--item.
- Кадры с черными/служебными экранами (pre-roll) не фильтруем —
  интервал-sampling покрывает, чистка — задача потребителя.
