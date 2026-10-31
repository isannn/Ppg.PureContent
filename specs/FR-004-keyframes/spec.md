# FR-004: Keyframes — кадры экрана из видео

Статус: Approved

## Описание

Extract-шаг: для items `kind='video'` извлекаем ключевые кадры —
моменты, когда на экране код/слайды (InterviewGrocker использует их
как визуальный контекст к вопросам и ответам). Кадры пишутся в
`MEDIA_DIR/items/<item_id>/frames/` и регистрируются в таблице `media`
(`kind='frame'`, `t_ms`, `path`, `size_bytes`) — связь с `chunks`
по таймкоду: потребитель джойнит `t_ms` к `[t_start_ms, t_end_ms]`.

Видео приходится скачивать (субтитры в FR-003 не требовали медиа):
берём минимальный видеопоток — кадры для чтения экрана, не кино.
Два детектора: scene-detect ffmpeg (смена слайда/экрана) + равномерный
sampling каждые N секунд (длинные статичные слайды без сцен-смен).

Opt-in на источник: массовый прогон идёт только по источникам с
`sources.meta.frames = true` (кадры — дорогая операция, не всем
источникам нужна).

## Функциональные требования

- ФТ-1: CLI `python -m purecontent extract frames` с фильтрами как у
  transcripts: `--item ID`, `--source ID`, `--limit N`, `--force`
  (переизвлечь: удалить файлы кадров item'а и строки в `media`).
- ФТ-2: Выбор items без явных фильтров — `kind='video'`,
  `status='extracted'` (транскрипт есть — кадры имеет смысл
  джойнить) источников `yt_*` с `meta.frames=true`. Явный
  `--item`/`--source` обходит opt-in.
- ФТ-3: Opt-in источника: `sources set <id> --frames on|off` —
  пишет `sources.meta = meta || {"frames": true|false}`.
- ФТ-4: Скачивание видео: yt-dlp `format='worstvideo'` (минимальный
  поток; если нет — `worst`) в `MEDIA_DIR/items/<id>/video.*`.
  Уже скачанный файл переиспользуется (skip, если файл на месте).
- ФТ-5: Детекция кадров (ffmpeg на PATH, `FFMPEG_BIN` env для
  переопределения):
  - scene-detect: `select='gt(scene,TH)'`, `TH=0.3` (константа
    `SCENE_THRESHOLD`) → таймкоды смен сцен;
  - interval sampling: каждые `FRAME_INTERVAL_SEC=300` сек —
    страховка для статичного контента без сцен-смен;
  - дедуп между детекторами: кадры ближе `MIN_GAP_SEC=5` сливаются
    (берём более ранний).
- ФТ-6: Извлечение: по каждому таймкоду `ffmpeg -ss <t> -i video
  -frames:v 1 -vf scale='min(1280,iw)':-2 -q:v 4 frames/f%05d_t<ms>.jpg`;
  строка в `media`: `kind='frame'`, `t_ms`, `path` (относительно
  MEDIA_DIR), `size_bytes`. Replace-семантика как у transcripts:
  сначала чистим старые `kind='frame'` строки item'а.
- ФТ-7: Статусы: item.status не трогаем (это transcript-линейка);
  результат в `items.meta.frames = {frames: N, detector: 'scene+interval',
  video: '<path>'}`. Фейл скачивания/детекции → `status='failed'` +
  `meta.frames.error` (но transcript-данные не затираем — failed
  здесь именно по кадрам; retry через `--force`).
- ФТ-8: Аудит: один `runs(kind='extract')` на команду, stats
  `{items_done, items_failed, frames_total}`; exit-коды как в
  FR-003 (0 при частичном успехе, 1 при полном фейле).

## Нефункциональные требования

- НФТ-1: Только ffmpeg+yt-dlp, новых pip-зависимостей нет; ffmpeg —
  бинарь с PATH/`FFMPEG_BIN`, его отсутствие = чистый item fail.
- НФТ-2: Диск: worst-качество видео (обычно ≤200МБ на 2ч) остаётся
  в `MEDIA_DIR/items/<id>/` — переиспользуется при retry; политика
  удаления — out of scope.
- НФТ-3: Одна транзакция на item: удалить старые `media`-строки
  (kind='frame') + вставить новые + обновить `items.meta`.
- НФТ-4: Тесты без сети/БД/ffmpeg: merge таймкодов двух детекторов,
  парсинг showinfo-вывода ffmpeg, ffmpeg/yt-dlp замоканы.

## Критерии приёмки

- [x] AC-1: `sources set <id> --frames on` → `meta.frames=true`
  (live: sources 1,2); массовый прогон без фильтров берёт только
  flagged источники и не-framed items.
- [x] AC-2: item 1 → video.mp4 (worst), 62 scene + 1 interval →
  23 кадра; item 2 → 76 scene + 25 interval → 74 кадра; `media`
  заполнена (t_ms, path, size), jpg читаются (слайд виден).
- [x] AC-3: `--item` обходит opt-in; `--force` чистит старые кадры/
  строки и перезаписывает (item 1 re-run → 23 fresh rows, статус
  restored в `extracted`).
- [x] AC-4: `FFMPEG_BIN=nonexistent` → item `status='failed'` +
  `meta.frames.error`, runs stats; остальные items не тронуты.
- [x] AC-5: `runs(kind='extract')` со stats; `pytest` — 79 зелёных
  без сети/ffmpeg (замокан).

## Out of scope

- OCR/распознавание содержимого кадров (код, текст слайдов) —
  отдельная тема (Vision-LLM в FR-005+).
- Удаление видео-файлов после извлечения, политика хранения.
- Кадры для книг/tg-постов — только видео-источники.
