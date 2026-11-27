# FR-031: CF-worker subtitle proxy

**Статус:** Approved

## Проблема

YouTube банит `timedtext`-эндпоинт на уровне выходного IP прокси
(проверено: куки, браузерные UA, TLS-имперсонация curl_cffi, poToken —
всё 429; Innertube/get_video_info/googlevideo работают). Supadata
закрывает дыру, но имеет квоту (free 100/мес, Basic $5).

Нужен бесплатный self-hosted способ скачивать сабы с чужого IP —
Cloudflare Worker: serverless fetch timedtext-URL с CF edge IP.
Блокировки CF на входном плече РФ не важны — наш запрос идёт через
тот же прокси, что и весь YouTube-трафик.

## Цепочка провайдеров

YouTube → **CF worker** (free, безлимит, нужен URL трека) → Supadata
(платная квота — последний резерв) → whisper (нет сабов).

При активном ban-маркере `media/yt_cdn_ban.json` пропускается только
скачивание трека — `get_video_info`/`pick_track` по-прежнему выполняются
(не забанены): URL выбранного трека кормит worker.

## ФТ

- ФТ-1: env `PC_SUBPROXY_URL` — базовый URL воркера; пусто = провайдер
  выключен.
- ФТ-2: `fetch_subproxy(track, base)` — `GET <base>?u=<urlencode(track.url)>`,
  тело парсится как обычный трек (vtt/srv3/json3), auto-сабы дедупятся.
  Track возвращается с `via="subproxy"` — пишется в
  `meta.transcript.via`.
- ФТ-3: при `SubtitleError` на YouTube-пути порядок фолбэков:
  worker (если есть track и PC_SUBPROXY_URL) → Supadata (если ключ) →
  перевыброс ошибки.
- ФТ-4: при активном ban-маркере `get_video_info`+`pick_track` выполняются,
  `fetch_track_text` — нет; дальше та же цепочка фолбэков; track=None
  → `None` (whisper-путь); провайдеров нет → `SubtitleError("CDN banned")`.

## НФТ

- Worker код — `specs/FR-031-subtitle-proxy/worker.js` (референс для
  деплоя, в репо как документация). Allowlist: только `*.youtube.com`.
- Воркер не требует ключей; auth не нужен (URL трека сам по себе секрет).
- Без PC_SUBPROXY_URL поведение идентично FR-030.

## Критерии приёмки

- AC-1: `fetch_subproxy` парсит vtt в Cue, ставит `via`, дедупит auto.
- AC-2: 429 на YouTube-пути → worker до Supadata (Supadata не тратится).
- AC-3: активный ban + PC_SUBPROXY_URL → сабы через worker без попытки
  скачивания timedtext.
- AC-4: тесты зелёные; поведение без env — как раньше.
