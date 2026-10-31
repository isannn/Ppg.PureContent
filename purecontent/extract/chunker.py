"""Timed-text cues and their grouping into catalog chunks (FR-003, FT-4)."""

from __future__ import annotations

from dataclasses import dataclass

MAX_CHUNK_CHARS = 1200  # close a chunk window past this many chars
MAX_CHUNK_SEC = 90      # ... or this many seconds, whichever comes first


@dataclass(frozen=True)
class Cue:
    """One timed subtitle/transcript line."""

    start_ms: int
    end_ms: int
    text: str


@dataclass(frozen=True)
class ChunkRow:
    """One row payload for the chunks table (kind='transcript')."""

    seq: int
    t_start_ms: int
    t_end_ms: int
    text: str


def chunk_cues(
    cues: list[Cue],
    max_chars: int = MAX_CHUNK_CHARS,
    max_sec: int = MAX_CHUNK_SEC,
) -> list[ChunkRow]:
    """Group consecutive cues into time/char windows (FT-4).

    A window closes when adding the next cue would push it past
    ``max_chars`` characters or ``max_sec`` seconds — a single oversized
    cue still becomes its own chunk. Empty/whitespace cues are dropped.
    """
    chunks: list[ChunkRow] = []
    texts: list[str] = []
    win_start = 0
    win_end = 0
    chars = 0

    def flush() -> None:
        nonlocal texts, chars
        if not texts:
            return
        chunks.append(
            ChunkRow(
                seq=len(chunks),
                t_start_ms=win_start,
                t_end_ms=win_end,
                text=" ".join(texts),
            )
        )
        texts = []
        chars = 0

    for cue in cues:
        text = cue.text.strip()
        if not text:
            continue
        would_chars = chars + len(text) + (1 if texts else 0)
        would_sec = (cue.end_ms - win_start) / 1000 if texts else 0
        if texts and (would_chars > max_chars or would_sec > max_sec):
            flush()
        if not texts:
            win_start = cue.start_ms
        texts.append(text)
        chars += len(text) + (1 if len(texts) > 1 else 0)
        win_end = cue.end_ms
    flush()
    return chunks
