"""Recursive character-aware splitter — the fallback chunker.

Hierarchy: try splitting on `\n\n+` first (paragraphs), then `\n`
(lines), then sentence terminators `。！？!?`, then raw chars. Greedy
pack into chunks ≤ RECURSIVE_CHUNK_MAX_CHARS with 1-sentence overlap to
the next chunk so retrieval doesn't miss context across boundaries.

Used directly for unstructured prose (pasted_memory / note) and as the
inner-body splitter for the document chunker.
"""
from __future__ import annotations

import re

from app.services.chunking.base import (
    Chunk,
    RECURSIVE_CHUNK_MAX_CHARS,
    RECURSIVE_OVERLAP_SENTENCES,
)

_PARA_RE = re.compile(r"\n\s*\n+")
_LINE_RE = re.compile(r"\n+")
_SENTENCE_END_RE = re.compile(r"(?<=[。！？!?])\s+")


def _split_into_sentences(text: str) -> list[str]:
    """Sentence-level segmentation. Used for overlap and for splitting
    paragraphs that exceed the chunk budget on their own."""
    parts = _SENTENCE_END_RE.split(text.strip())
    return [p.strip() for p in parts if p.strip()]


def _split_long_paragraph(paragraph: str, max_chars: int) -> list[str]:
    """Split a paragraph that's too big to fit in one chunk on its own.
    Falls all the way down to char-level if even single sentences exceed
    the budget (e.g. one giant non-punctuated wall of text)."""
    if len(paragraph) <= max_chars:
        return [paragraph]
    parts: list[str] = []
    for sentence in _split_into_sentences(paragraph):
        if len(sentence) <= max_chars:
            parts.append(sentence)
        else:
            # Last resort: char-level slicing.
            for i in range(0, len(sentence), max_chars):
                parts.append(sentence[i : i + max_chars])
    return parts


def split_text(text: str, max_chars: int = RECURSIVE_CHUNK_MAX_CHARS) -> list[Chunk]:
    """Pack text into chunks ≤ max_chars; preserve paragraph boundaries
    where possible; add 1-sentence overlap between chunks."""
    text = (text or "").strip()
    if not text:
        return []

    paragraphs = [p.strip() for p in _PARA_RE.split(text) if p.strip()]
    units: list[str] = []
    for para in paragraphs:
        units.extend(_split_long_paragraph(para, max_chars))

    chunks: list[str] = []
    buf = ""
    for unit in units:
        candidate = f"{buf}\n\n{unit}".strip() if buf else unit
        if len(candidate) <= max_chars:
            buf = candidate
            continue
        if buf:
            chunks.append(buf)
        buf = unit
    if buf:
        chunks.append(buf)

    # Add tail-overlap: prepend the last N sentences of chunk[i-1] to chunk[i].
    # Keeps the budget loose by not re-counting overlap into max_chars — RAG
    # benefits from continuity more than from strict size uniformity.
    if RECURSIVE_OVERLAP_SENTENCES > 0 and len(chunks) > 1:
        with_overlap: list[str] = [chunks[0]]
        for prev, cur in zip(chunks, chunks[1:]):
            tail = _split_into_sentences(prev)[-RECURSIVE_OVERLAP_SENTENCES:]
            tail_text = " ".join(tail).strip()
            if tail_text and tail_text not in cur:
                with_overlap.append(f"{tail_text}\n\n{cur}")
            else:
                with_overlap.append(cur)
        chunks = with_overlap

    return [
        Chunk(
            content=c,
            meta={"source_kind": "prose_paragraph", "chunk_strategy": "recursive"},
        )
        for c in chunks
    ]
