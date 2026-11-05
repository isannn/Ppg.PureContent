# FR-025: технический план

`purecontent/ops.py` (или ingest/dedup.py): `dup_groups(conn)` —
SQL union: sha256-группы (items.sha256 NOT NULL группировка) +
text-группы (md5(normalize(chunks[0].text)) по item, kind in
post/book/video). `run_dedup(conn, source_id, dry)` — пометка
min-id группы как canonical, остальным `meta.duplicate_of`.
