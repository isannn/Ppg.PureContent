# FR-003: Transcripts — субтитры YouTube и fallback-транскрибация

Статус: Approved

## Описание

Первый extract-шаг: для items `kind='video'` (источники `yt_*`) извлекаем
текст с таймкодами и кладём в `chunks` (`kind='transcript'`, `t_start_ms`,
`t_end_ms`, `text`, `seq`). Основной путь — субтитры через yt-dlp (ручные,
затем автогенерированные; приоритет языков ru → en), без скачивания видео.
Fallback — когда субтитров нет: скачивание аудиодорожки + локальная
транскрибация через TranscribiroNova (GigaAM v3 / faster-whisper) —
внешний CLI, путь настраивается через env.

Результат — вход для FR-005 (выжимки) и база для FR-004 (keyframes
привязываются к chunks по таймкоду).

## Функциональные требования

- ФТ-1: CLI `python -m purecontent extract transcripts` — обработка items
  со `status='new'` источников `yt_*`. Фильтры:
  `--item ID` (один item), `--source ID` (все подходящие items источника),
  `--limit N` (дефолт без лимита), `--force` (переобработать: удалить
  существующие `transcript`-chunks item'а и проставить заново, включая
  `failed`).
- ФТ-2: Выбор субтитров из yt-dlp info (`subtitles` — ручные,
  `automatic_captions` — авто). Порядок: manual ru → manual en →
  auto ru → auto en → нет → fallback (ФТ-5). Локали вида `ru-RU`,
  `en-US` считаются соответствующим языком; служебные треки
  (`live_chat`, `-orig`-пометки) игнорируются. В `items.lang` и
  `items.meta.transcript` пишется выбранный трек
  `{origin: manual|auto|whisper, lang, ext}`.
- ФТ-3: Загрузка только субтитров: yt-dlp `writesubtitles` /
  `writeautomaticsub` + `skip_download`, формат приоритет `vtt` →
  `srv3`/`json3`. Прокси `PC_PROXY` пробрасывается как в FR-002.
- ФТ-4: Парсинг и чанкинг: vtt → cues → cleanup (теги `<c>`, `<b>`,
  HTML entities, rolling-дубли автосубтитров — строки, полностью
  содержащиеся в следующем cue, удаляются) → окна по `~1200` символов
  или `90` сек (что раньше; константы). Каждый chunk: `seq` по порядку,
  `t_start_ms` = старт первого cue окна, `t_end_ms` = конец последнего,
  `text` = склейка через пробел. Пустые окна не пишутся.
- ФТ-5: Fallback: у item нет подходящих субтитров → yt-dlp скачивает
  аудио (`bestaudio`, без видео) в `MEDIA_DIR/items/<item_id>/`, затем
  subprocess `PC_TRANSCRIBER_CMD` (шаблон с `{audio}` `{out}`; дефолт —
  не задан). Выходной `.txt` TranscribiroNova парсится по блокам
  `[hh:mm:ss --> hh:mm:ss] (SPEAKER_XX)` → те же timed chunks.
  `PC_TRANSCRIBER_CMD` пуст → item `status='failed'`,
  error «no subtitles and transcriber not configured».
- ФТ-6: Статусы item: при старте обработки `status='extracting'`;
  успех → `status='extracted'`; ошибка сети/транскрибатора →
  `status='failed'` + текст ошибки в `items.meta.transcript.error`
  (колонки `error` в items нет — в meta). Идемпотентность: повторный
  прогон без `--force` трогает только `new` (и `failed` — retry).
- ФТ-7: Аудит: один `runs` на команду (`kind='extract'`), stats
  `{items_done, items_failed, items_no_subs, chunks_total}`;
  per-item ошибки — в лог и в `items.meta`, run не падает на одиночном
  фейле (exit 0 если хотя бы один item обработан; exit 1 только при
  полном фейле/ошибке конфигурации).
- ФТ-8: Перед записью chunks для item удаляем его прежние
  `kind='transcript'` chunks (replace-семантика — покрывает и `--force`,
  и retry после частичной вставки).

## Нефункциональные требования

- НФТ-1: Видео не скачивается ни при каком пути (субтитры или bestaudio —
  только аудиодорожка, десятки МБ). ffmpeg нужен только для whisper-
  fallback (склейка/конвертация audio) — зависимость документируем,
  не проверяем жёстко: падение subprocess = обычный fail item'а.
- НФТ-2: `PC_TRANSCRIBER_CMD` — шаблон команды; пример значения:
  `D:\projects\hlam\vscode_agentic_experiments\ppg_projects\TranscribiroNova\.venv\Scripts\python.exe
  D:\...\TranscribiroNova\cli.py {audio} -o {out} --no-diarize --model
  gigaam-v3-e2e-rnnt`. Timeout subprocess — константа (default
  `TRANSCRIBER_TIMEOUT_SEC=3600`), убиваем по таймауту.
- НФТ-3: Один item = одна транзакция записи chunks + обновление
  status/meta — между items частичный прогресс сохраняется.
- НФТ-4: Тесты без сети и без БД: vtt-парсер, dedup автосубтитров,
  чанкер, выбор трека — чистые функции; yt-dlp и subprocess замоканы.
  БД-запись — ручной прогон на `db_purecontent`.
- НФТ-5: Прогресс в лог: item start/finish, размер чанков, выбранный
  трек. В stdout — строка на item: `item_id`, outcome, chunks count.

## Критерии приёмки

- [x] AC-1: item с ручными субтитрами → chunks с корректными
  таймкодами и текстом, `status='extracted'`, meta.transcript.origin=
  `manual`, lang выставлен (live: item 1, manual en, 3 chunks).
- [x] AC-2: item только с автосубтитрами → chunks, origin=`auto`;
  rolling-дубли убраны (live: items 2,4,5 auto ru — связный текст
  без повторов).
- [x] AC-3: whisper-путь проверен end-to-end: bestaudio → webm в
  `media/items/<id>/`, TranscribiroNova (gigaam-v3-e2e-ctc) →
  `audio.txt` → 194 timed cues; origin=`whisper`.
- [x] AC-4: `PC_TRANSCRIBER_CMD` пуст → проверка до скачивания аудио,
  `status='failed'` + «no subtitles and transcriber not configured»
  в meta.transcript.error (unit + код-путь).
- [x] AC-5: `--item`/`--source`/`--limit`/`--force` работают
  (live: --item 1, --limit 5, --force --limit 2 по failed);
  повторный прогон без `--force` не дублирует chunks.
- [x] AC-6: `runs` `kind='extract'`: ok с stats (run 11,12), error
  при полном фейле (run 13); per-item фейлы не роняют прогон.
- [x] AC-7: `pytest` — 61 тест зелёный без сети.

## Out of scope

- Keyframes (FR-004), выжимки (FR-005), книги (FR-006/007).
- OCR и live-стримы. Диаризация — опция transcriber'а, парсим оба
  варианта вывода (с/без SPEAKER_XX), отдельно не настраиваем.
- Выбор между несколькими auto-треками одного языка — первый подходящий.
