# FR-026: технический план

`purecontent/ingest/langdetect.py`: `detect_lang(text) ->
(lang, conf)` — эвристика: кириллические символы доля → ru,
латиница → en, смешанное — по большей доле (>0.6 порог conf).
`run_lang(conn, config, source_id, limit, force)` — items без
meta.lang_detect, первый chunk → UPDATE items.lang +
meta.lang_detect. `cli.py` `lang` команда.
