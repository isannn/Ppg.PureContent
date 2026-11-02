# FR-015: технический план

## Подход

Новый модуль `purecontent/extract/throttle.py` — единая точка
rate-limit + backoff для всех YouTube-запросов в `extract/`
(subs, video/audio download). Плюс политика авто-retry
failed-итемов в db-выборках и `failed_at` в meta при фейлах.

### extract/throttle.py

- `Throttle` — класс-счётчик интервала: `wait()` спит
  `max(0, min_interval - (now - last_req))` перед запросом;
  глобальный синглтон на прогон (`_THROTTLE`), конфиг из
  `config.yt_min_interval`.
- `backoff_delays(max_retries, base) -> Iterator[float]` —
  чистая функция: `base * 2**i + random.uniform(0, base)` —
  тестируется без sleep (yield значений).
- `call_with_retry(fn, config, what='request')` — обёртка:
  throttle.wait() → fn() → на HTTPError 429 → sleep(backoff)
  → retry до max_retries; прочее — re-raise. Лог INFO на каждый
  retry с задержкой.
- `is_429(exc) -> bool` — распознаём HTTPError code=429 и его
  вложенность в yt_dlp.utils.DownloadError (cause).

### Интеграция

- `subtitles.py`: загрузка субтитров (`ydl.urlopen`) — через
  `call_with_retry`.
- `transcripts.py` / `frames.py`: `YoutubeDL.download` для
  audio/video — внутри `call_with_retry` (DownloadError с
  cause=HTTPError 429 тоже распознаётся).
- `db.py items_for_extract` / `items_for_frames` — подхват
  failed-items: `OR (status='failed' AND meta.<stage>.error
  ILIKE '%429%' AND meta.<stage>.failed_at < now() -
  retry_after)`. Возраст задаётся параметром из config —
  helper принимает `retry_after_hours`.
- `fail_item` / `fail_item_frames` / `fail_item_extract` —
  дописывают `failed_at = now().isoformat()` рядом с error
  в meta.<key>.

### config.py / .env.example

- `yt_min_interval` (PC_YT_MIN_INTERVAL, default 2.0),
  `yt_max_retries` (PC_YT_MAX_RETRIES, default 3),
  `yt_backoff_sec` (PC_YT_BACKOFF_SEC, default 30.0),
  `yt_retry_after_hours` (PC_YT_RETRY_AFTER_SEC→hours, default 1).

## Затрагиваемые компоненты

```
purecontent/
├── extract/throttle.py  # Throttle, backoff_delays,
│                        #  call_with_retry, is_429
├── extract/subtitles.py # urlopen через call_with_retry
├── extract/transcripts.py# audio download через call_with_retry
├── extract/frames.py    # video download через call_with_retry
├── db.py                # items_for_extract/frames: failed+429+
│                        #  retry-after подхват; fail_*: +failed_at
├── config.py            # +4 env-поля
├── .env.example         # +PC_YT_*
tests/
└── test_throttle.py     # backoff_delays, is_429, call_with_retry
                        #  с подменой sleep; failed_at в meta
```

## Зависимости / риски

- Новых зависимостей нет.
- backoff-задержки до ~base*8+jitter (default ~4 мин на item в
  худшем) — приемлемо для пакетного прогона.
- retry-подхват по ILIKE '%429%' — иллюзорно широкий (совпадёт и
  с «error 4290»); сужаем до `meta.<stage>.error ~ 'HTTP.*429|
  429'` — регэксп в SQL с разумной точностью.
