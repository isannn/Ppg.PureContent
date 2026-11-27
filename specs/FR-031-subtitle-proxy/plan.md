# FR-031 plan

## Подход

1. `specs/FR-031-subtitle-proxy/worker.js` — референс-код Cloudflare
   воркера: `GET /?u=<timedtext>` → fetch с CF edge → VTT обратно,
   allowlist `*.youtube.com`.
2. `config.py`: поле `subproxy_url`, env `PC_SUBPROXY_URL`.
3. `subtitles.py`:
   - `Track` + поле `via: str | None = None`.
   - `fetch_subproxy(track, base)` — urllib GET `<base>?u=`,
     parse_track_payload, dedup_auto для auto, `replace(track, via=...)`.
   - `_alt_providers(video_url, track, config)` — общий хелпер:
     worker → supadata.
   - `fetch_subs`: ban-путь больше не скипает метаданные — pick_track
     всегда, скипается только `fetch_track_text`.
4. `transcripts.py`: `meta.transcript.via` из `track.via`.
5. `.env.example`, `tests/test_subproxy.py`, правка тестов бана
   (новая семантика: метаданные ходят даже при бане).

## Деплой воркера (ручной шаг пользователя)

dash.cloudflare.com → Workers → Create Worker → вставить worker.js →
Deploy → URL `https://<name>.<account>.workers.dev` → `PC_SUBPROXY_URL`
в `.env`. Бесплатный аккаунт, карта не нужна.
