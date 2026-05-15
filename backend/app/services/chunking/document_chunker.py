"""Heading-aware splitter for parsed documents (Mineru output, markdown
notes, etc.).

Walks the text, treating `#`, `##`, `###` lines as section boundaries.
Each chunk carries `heading_path` (the bread-crumb of headings under
which its body lives) so downstream retrieval can filter / re-rank by
section. Body within a section gets recursively split if it exceeds
DOC_CHUNK_MAX_CHARS — the recursive splitter is reused unchanged.
"""
from __future__ import annotations

import re

from app.services.chunking.base import Chunk, DOC_CHUNK_MAX_CHARS
from app.services.chunking.recursive_splitter import split_text as recursive_split

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)


def split_document_text(text: str, max_chars: int = DOC_CHUNK_MAX_CHARS) -> list[Chunk]:
    text = (text or "").strip()
    if not text:
        return []

    # If no markdown headings, fall through to plain recursive splitting —
    # but mark the strategy as 'document' so we can tell apart in audits.
    if not _HEADING_RE.search(text):
        chunks = recursive_split(text, max_chars=max_chars)
        for c in chunks:
            c.meta["source_kind"] = "doc_section"
            c.meta["chunk_strategy"] = "document"
            c.meta["heading_path"] = []
        return chunks

    sections: list[tuple[list[str], str]] = []
    heading_stack: list[tuple[int, str]] = []  # (level, title)
    body_buf: list[str] = []

    def flush():
        if body_buf:
            body = "\n".join(body_buf).strip()
            if body:
                path = [title for _, title in heading_stack]
                sections.append((list(path), body))
        body_buf.clear()

    for line in text.splitlines():
        m = _HEADING_RE.match(line)
        if not m:
            body_buf.append(line)
            continue
        flush()
        level = len(m.group(1))
        title = m.group(2).strip()
        # Pop stack to the same/lower level before pushing this heading.
        while heading_stack and heading_stack[-1][0] >= level:
            heading_stack.pop()
        heading_stack.append((level, title))
    flush()

    chunks: list[Chunk] = []
    for path, body in sections:
        for sub in recursive_split(body, max_chars=max_chars):
            sub.meta = {
                "source_kind": "doc_section",
                "chunk_strategy": "document",
                "heading_path": path,
            }
            chunks.append(sub)
    return chunks
