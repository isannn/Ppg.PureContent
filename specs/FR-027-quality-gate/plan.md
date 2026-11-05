# FR-027: технический план

`purecontent/ingest/subscope.py`: `is_noisy(post) -> str|None` —
rules: text startswith '[service]' → 'service'; len(text)<20 and
not media → 'short'; text is url-only (regex ^https?://\S+$) →
'url-only'. В `run_import` — фильтр перед insert_post_items,
stats.drop_reasons.
