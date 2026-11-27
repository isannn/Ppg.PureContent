# FR-030: Supadata subtitle fallback — сторонний caption API при 429

Статус: Approved (подход и порядок провайдеров утверждены в чате)

## Описание

YouTube CDN (timedtext/медиа) банит выходной IP прокси на ~сутки после
~4 обработанных видео подряд — субтитры не скачиваются, extract-пайплайн
встаёт. API-эндпоинты (player, Innertube) при этом работают.

Фолбэк: **Supadata** (`api.supadata.ai/v1/transcript`) — сторонний
caption API, отдаёт сегменты `{text, offset, duration, lang}` с
миллисекундными таймкодами; достижим напрямую (без прокси). 1 транскрипт
= 1 кредит, free-тариф 100/мес покрывает реальный темп дрейна (~4/день).

Порядок провайдеров: **YouTube первым** (качество/приоритеты треков
неизменны), Supadata — только при ошибке YouTube-пути. Детектируемый
формат ответа — JSON сегментов; `mode=native` — без AI-генерации.

Не закрывает: аудио для whisper-фолбэка и видео для frames — они идут
через YouTube CDN и ждут снятия бана в ретрае.

## Функциональные требования

- ФТ-1: Конфиг (опционально):
  - `PC_SUPADATA_KEY` — API-ключ; пусто → фолбэк неактивен, поведение
    как сейчас;
  - `PC_SUPADATA_URL` — endpoint, default
    `https://api.supadata.ai/v1/transcript`.
- ФТ-2: `fetch_supadata(video_url, key, api_url)`: GET
  `?url=<encoded>&mode=native`, заголовок `x-api-key`, прямое
  соединение (без прокси — api.supadata.ai не за YouTube-CDN), таймаут
  30с. Ответ 200 с непустым `content` → `(cues, track)`:
  `offset`/`duration` мс → `Cue(start, end, text)`; track
  `origin='supadata'`, `lang` из ответа.
  Пустой `content` / 202 / 4xx-5xx → `None` (не бросать).
- ФТ-3: В `fetch_subs`: ошибка `SubtitleError` на любом шаге YouTube-пути
  (metadata/pick/fetch/parse) + `supadata_key` задан → попытка Supadata;
  успех → вернуть её результат; `None` → перевыбросить исходную ошибку
  (item уходит в failed и авто-ретраится — FR-015).
  «Нет треков» (fetch_subs → None) Supadata не вызывает — у неё тоже
  не будет native-капшена, идём в whisper-фолбэк сразу.
- ФТ-4: `Track.origin` расширяется значением `'supadata'` — пробрасывается
  в `items.meta.transcript.origin` без изменений схемы БД.
- ФТ-5: `.env.example` — пример `PC_SUPADATA_KEY`.
- ФТ-6: Short-circuit бана: timedtext 429 пишет маркер
  `media/yt_cdn_ban.json` (`until = now + yt_retry_after_hours`). Пока
  маркер активен — YouTube-путь пропускается целиком, сразу Supadata
  (без ключа — быстрый фейл). Истёк → YouTube пробуется снова;
  повторный 429 продлевает маркер.

## Нефункциональные требования

- Ноль новых зависимостей: HTTP — `urllib.request` (stdlib).
- Без ключа — нулевые изменения поведения.
- Каждый вызов Supadata — 1 кредит: один запрос на видео, без
  перебора языков (язык берём из ответа).

## Критерии приёмки

- AC-1: unit-тест парсера: ответ `{lang, content:[{text,offset,duration}]}`
  → корректные `Cue` и `Track(origin='supadata')`.
- AC-2: unit-тест фолбэка: YouTube-этап бросает → Supadata возвращает
  транскрипт → `fetch_subs` отдаёт её; Supadata `None` → исходная ошибка.
- AC-3: без `PC_SUPADATA_KEY` поведение идентично текущему.
- AC-4 (live): с реальным ключом item из WL при 429 на YouTube получает
  сабы через Supadata (origin='supadata' в meta).
