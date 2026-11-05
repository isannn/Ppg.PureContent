"""Chunk language detection: fill items.lang + meta.lang_detect (FR-026).

Heuristic, no external deps: cyrillic-vs-latin character share
plus a small stop-word check. ru/en only.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from psycopg.types.json import Jsonb

from ..config import Config

log = logging.getLogger(__name__)

_RU_STOP = {"и", "в", "на", "не", "что", "это", "с", "для", "как", "по"}
_EN_STOP = {"the", "and", "to", "of", "a", "in", "is", "that", "for"}


def detect_lang(text: str) -> tuple[str, float]:
    """(lang, confidence) from character share + stop-words."""
    if not text or len(text.strip()) < 10:
        return "other", 0.0
    letters = re.sub(r"[^a-zA-Zа-яёА-ЯЁ]", " ", text)
    words = re.findall(r"[a-zA-Zа-яёА-ЯЁ]+", text.lower())[:200]
    cyr = len(re.findall(r"[а-яёА-ЯЁ]", text))
    lat = len(re.findall(r"[a-zA-Z]", text))
    total = cyr + lat or 1
    share_ru = cyr / total
    share_en = lat / total
    wset = set(words)
    ru_sw = len(wset & _RU_STOP)
    en_sw = len(wset & _EN_STOP)
    ru_score = share_ru + ru_sw * 0.02
    en_score = share_en + en_sw * 0.02
    if ru_score >= en_score and share_ru > 0.4:
        return "ru", round(min(share_ru + 0.1, 1.0), 2)
    if en_score > ru_score and share_en > 0.4:
        return "en", round(min(share_en + 0.1, 1.0), 2)
    return ("ru" if share_ru > 0.5 else "en", 0.5)


def run_lang(
    conn,
    config: Config,
    source_id: int | None = None,
    limit: int | None = None,
    force: bool = False,
) -> dict[str, int]:
    """Detect lang for items missing meta.lang_detect (FT-1/4)."""
    stats = {"detected": 0, "ru": 0, "en": 0, "other": 0}
    sql = """
        SELECT i.id, i.lang, c.text
        FROM items i JOIN chunks c ON c.item_id = i.id AND c.seq = 0
        WHERE i.kind = ANY(%s)
    """
    params: list[Any] = [["video", "book", "post", "album", "digest"]]
    if not force:
        sql += " AND i.meta->>'lang_detect' IS NULL"
    if source_id is not None:
        sql += " AND i.source_id = %s"
        params.append(source_id)
    sql += " ORDER BY i.id"
    if limit is not None:
        sql += " LIMIT %s"
        params.append(limit)
    rows = conn.execute(sql, params).fetchall()
    for item_id, lang, text in rows:
        dl, conf = detect_lang(text or "")
        meta = Jsonb({"lang_detect": {"lang": dl, "confidence": conf}})
        if lang in (None, "ru", "") or force:
            conn.execute(
                "UPDATE items SET lang = %s, meta = meta || %s::jsonb WHERE id = %s",
                (dl, meta, item_id),
            )
        else:
            conn.execute(
                "UPDATE items SET meta = meta || %s::jsonb WHERE id = %s",
                (meta, item_id),
            )
        stats["detected"] += 1
        stats[dl] = stats.get(dl, 0) + 1
    conn.commit()
    return stats
