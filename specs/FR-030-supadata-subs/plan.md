# FR-030: План — Supadata subtitle fallback

## Подход

Минимальная вставка в `extract/subtitles.py`: `fetch_subs` оборачивается
в try/except SubtitleError → при заданном `supadata_key` вызывается
`fetch_supadata` (urllib, прямое соединение, mode=native) → сегменты
мапятся в `Cue`, `Track(origin='supadata')`. Ошибка/промах Supadata →
перевыброс исходной ошибки (item → failed → авто-ретрай FR-015).

## Затрагиваемые файлы

- `purecontent/config.py` — `supadata_key`, `supadata_url` (env).
- `purecontent/extract/subtitles.py` — `fetch_supadata`, fallback-обвязка.
- `.env.example`, `tests/test_supadata.py`.

## Декомпозиция

- task-60 — весь объём (одна функция + обвязка + тесты).
