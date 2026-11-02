# FR-015: YouTube resilience — 429 backoff + retry queue

Статус: Approved

## Описание

YouTube timedtext/subs сейчас массово 429-тит при прогонах —
items падают в `failed` и лежат, пока их руками не `retry`.
Фича добавляет приличный rate-limit поведение: меж-запросная
задержка на скачивание субтитров/видео, экспоненциальный backoff
с jitter на HTTP 429, и отложенный авто-retry failed-итемов
при последующих прогонах вместо мгновенного повтора.

## Функциональные требования

- ФТ-1: Rate limit на YouTube-запросы: `PC_YT_MIN_INTERVAL`
  (сек, default 2) — минимальный интервал между запросами к
  youtube/timedtext внутри одного прогона (sleep перед каждым
  следующим запросом). Единая точка — обёртка над
  `ydl.urlopen`/`YoutubeDL.extract_info` в `extract/`.
- ФТ-2: Backoff на 429: при HTTP 429 повторяем запрос до
  `PC_YT_MAX_RETRIES` раз (default 3) с задержкой
  `base * 2^attempt + jitter(0..base)`; base =
  `PC_YT_BACKOFF_SEC` (default 30). Не 429 — сразу фейл.
- ФТ-3: Исчерпание ретраев → item `failed` как сейчас, но в
  `meta.transcript.error` пишется `429` код + счётчик retries —
  видно в status-отчёте.
- ФТ-4: Авто-retry-политика: `extract transcripts/frames`
  подхватывает `failed`-items, у которых `meta.<stage>.error`
  содержит «429» и возраст ошибки > `PC_YT_RETRY_AFTER_SEC`
  (default 3600) — БЕЗ `--force`. Записываем `meta.<stage>.
  failed_at` (ISO) при фейле для отсечки по возрасту.
- ФТ-5: Тот же backoff на скачивание видео/аудио (frames/
  fallback-transcriber) — общая обёртка.
- ФТ-6: Новые env в `.env.example`; дефолты консервативны.

## Нефункциональные требования

- НФТ-1: Только stdlib: `time.sleep`, `random.uniform`; никаких
  новых зависимостей.
- НФТ-2: Диагностика: ретраи логируются на INFO («retry 2/3
  after 429, sleep 62s»).
- НФТ-3: Тесты: backoff-логика/политика retry-by-age — чистые
  функции с подменённым sleep/now; реальных сетевых запросов нет.
- НФТ-4: Политика обратно-совместима: без env — дефолты
  работают; `--force` остаётся «немедленный retry вручную».

## Критерии приёмки

- [ ] AC-1: При 429 запрос ретраится с растущими задержками
  (видно в логе); успех на N-й попытке → item ok.
- [ ] AC-2: Исчерпание → `failed` с `429` в meta +
  `failed_at`; через `PC_YT_RETRY_AFTER_SEC` старше —
  авто-подхват при следующем `extract` без `--force`.
- [ ] AC-3: `pytest` зелёный; live: повторный прогон по
  failed-видео после окна retry — часть проходит.

## Out of scope

- Распределённый лимит между параллельными процессами
  (один прогон = один счётчик времени).
- Смена стратегии источников (cookies/инвидиус/другой прокси).
