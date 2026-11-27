# FR-029: Transcriber lang-ID probe — выбор ASR-модели по языку аудио

Статус: Draft

## Описание

Fallback-транскрибер (FR-003, `PC_TRANSCRIBER_CMD`) — одна фиксированная
команда на все видео. Сейчас это TranscribiroNova с `gigaam-v3-e2e-rnnt` —
модель русскоязычная: на англоязычных роликах она выдаёт кириллический
транслит-мусор. В Watch Later бэклоге много англоязычных видео, поэтому
нужен **автоматический выбор ASR-модели по языку аудио**.

Механизм — **lang-ID пробник**: перед полной транскрибацией из аудио
вырезается короткий сэмпл (ffmpeg), на нём запускается быстрая
whisper-модель, определяющая язык (faster-whisper сам сообщает
`info.language` + `info.language_probability`), и по детектированному
коду языка выбирается команда полного транскрибера из env-мапы.

Пробник — тот же внешний CLI (TranscribiroNova), просто с другой моделью;
PureContent остаётся без ASR-зависимостей. Язык читается из шапки
produced .txt: `model: ... | language: en (97%) | ...` — формат
TranscribiroNova FR-005. Изменений в TranscribiroNova не требуется.

## Функциональные требования

- ФТ-1: Новый конфиг (всё опционально, обратная совместимость):
  - `PC_TRANSCRIBE_PROBE_CMD` — шаблон команды пробника с теми же
    плейсхолдерами `{audio}`/`{out}` (пример: TranscribiroNova
    `--model base --no-diarize`). Пусто → старое поведение: сразу
    `PC_TRANSCRIBER_CMD`.
  - `PC_TRANSCRIBER_CMDS` — JSON-мапа `{"<lang>": "<cmd>", "*": "<cmd>"}`.
    Ключ — код языка whisper (`en`, `ru`, `de`, ...); `"*"` — дефолт для
    неизвестных/немапленных языков.
  - `PC_TRANSCRIBE_PROBE_SECONDS` — длина сэмпла, default `90`.
  - `PC_TRANSCRIBE_PROBE_MIN_PROB` — порог уверенности `0..1`,
    default `0.6`.
- ФТ-2: Поток в `_transcriber_path` (только когда probe_cmd задан):
  1. скачать аудио (как сейчас);
  2. ffmpeg вырезает сэмпл: `-t {probe_seconds} -vn -ac 1 -ar 16000`,
     `media/<item_id>/transcriber_out/sample.wav` (переиспользовать
     существующий ffmpeg-хелпер);
  3. прогнать `run_transcriber(probe_cmd, sample, probe_out)`;
  4. распарсить `language:` и `(<prob>%)` из шапки produced .txt;
  5. выбрать cmd: `cmds.get(lang)` при prob ≥ порога → `cmds["*"]` →
     `PC_TRANSCRIBER_CMD` → ошибка «transcriber not configured»;
  6. прогнать выбранную cmd на **полном** аудио, далее как сейчас.
- ФТ-3: Устойчивость пробника:
  - падение probe-команды / непарсибельная шапка → warning + дефолт
    (`cmds["*"]` → `PC_TRANSCRIBER_CMD`), фолбэк не отменяется;
  - prob ниже порога → `cmds["*"]`;
  - аудио короче сэмпла — ffmpeg берёт что есть, не ошибка.
- ФТ-4: Детектированный язык фиксируется: `log.info` + `items.meta`
  `transcript.lang` и `transcript.lang_prob` (для отладки и аналитики).
- ФТ-5: Парсер шапки `language: <code> (<prob>%)`: code — `[a-z]{2,3}`,
  prob может быть `n/a` → считать `None` (gigaam-модели в пробнике
  бессмысленны — у них lang не детектится; документировать в
  `.env.example`, что probe_cmd должен использовать whisper-модель).

## Нефункциональные требования

- Пробник добавляет ≤ ~30 с на видео на локальной GPU (сэмпл ≤ 90 с,
  модель `base`/`turbo`); полная транскрибация идёт один раз — двойной
  работы нет.
- Все новые env опциональны; без `PC_TRANSCRIBE_PROBE_CMD` поведение
  байт-в-байт как сейчас.
- `.env.example` — обновлённые примеры и комментарии.

## Критерии приёмки

- AC-1: unit-тест парсера шапки: `en (97%)` → `('en', 0.97)`; `ru (n/a)` →
  `('ru', None)`; строки без `language:` → ошибка парсинга.
- AC-2: unit-тест выбора cmd по мапе: lang в мапе → его cmd; lang не в
  мапе / prob < порога → `*`; без `*` → `PC_TRANSCRIBER_CMD`.
- AC-3: unit-тест на моке `run_transcriber`: probe отработал → полный
  транскрибер вызван с cmd выбранного языка; probe упал → fallback на
  дефолт.
- AC-4 (live, при снятии 429): en-ролик без сабов из WL → chunks с
  `origin='whisper'`, meta.lang='en', транскрипт латиницей.
