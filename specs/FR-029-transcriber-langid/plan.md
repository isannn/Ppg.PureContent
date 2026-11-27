# FR-029: План — transcriber lang-ID probe

## Подход

Расширяем `_transcriber_path` в `extract/transcripts.py`: между скачиванием
аудио и запуском полного транскрибера вставляется опциональный probe-шаг —
ffmpeg-сэмпл → внешний CLI с whisper-моделью → парс `language:` из шапки
produced .txt → выбор cmd из `PC_TRANSCRIBER_CMDS`.

Новых зависимостей нет: пробник — тот же внешний CLI (TranscribiroNova),
ffmpeg уже используется для сэмпла (паттерн из `extract/frames.py`).

## Затрагиваемые файлы

- `purecontent/config.py` — 4 новых поля: `transcribe_probe_cmd`,
  `transcriber_cmds` (`dict[str,str]` из JSON), `transcribe_probe_seconds`,
  `transcribe_probe_min_prob`. Парсинг JSON в `load_config` с понятной
  ошибкой на битом JSON.
- `purecontent/extract/transcripts.py` —
  `parse_probe_language(txt_header) -> (lang, prob|None)`; сэмпл через
  ffmpeg (`subprocess`, как в frames); `_transcriber_path` — probe →
  `select_transcriber_cmd(lang, prob, config)`; запись
  `meta.transcript.lang`/`lang_prob`.
- `.env.example` — примеры probe_cmd/cmds, комментарий про whisper-модель.
- `tests/test_transcriber_probe.py` — unit-тесты парсера, выбора cmd,
  probe-fallback.

## Декомпозиция

- **task-58** — конфиг + парсер шапки + выбор cmd (чистые функции + тесты).
- **task-59** — интеграция в `_transcriber_path` (ffmpeg-сэмпл, probe-вызов,
  meta.lang) + тесты на моках.

## Риски

- Сэмпл без речи (длинное интро/музыка) → whisper вернёт lang с низким
  prob → `*`-мапа. Порог 0.6 настраивается env'ом.
- Битый JSON в `PC_TRANSCRIBER_CMDS` → ошибка при старте команды с
  понятным сообщением (как остальная валидация Config).
