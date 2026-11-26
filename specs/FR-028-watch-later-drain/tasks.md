# FR-028: Tasks — Watch Later drain

Статус: Done (ветки task-55/56/57 — метки на коммитах фичи,
рабочая практика проекта без MR)

- task-55 **cookies-config**: `config.py` (+2 поля, env),
  `.env.example`, новый `purecontent/ytcookies.py` (cookie_opts,
  browser_spec, load_cookiejar, find_sapisid, sapisid_hash); вайринг
  cookie-опций в `ingest/youtube._extract`, `extract/subtitles`,
  `extract/transcripts.download_audio`; тесты `test_ytcookies.py` +
  апдейт `test_youtube_resolve.py` (cookie-опции проброшены в YoutubeDL).
- task-56 **drain-flag**: `db.set_source_drain`, `db.get_source`,
  `db.items_for_drain` (SQL выборка ФТ-4); `sources set --drain
  on|off` (+`--frames` опционален, минимум один флаг); WL-валидация
  (kind+`list=WL` в ref); тесты SQL-фильтра и set-команды.
- task-57 **drain-core**: `ingest/drain.py` (payload, remove_video,
  is_absent_response, run_drain); CLI `drain` (`--dry/--item/--source/
  --limit`); стейдж в `pipeline.STAGES`; тесты `test_drain.py`
  (мок urlopen: 200/400-absent/500; eligible-выборка; meta-патчи;
  runs stats).
