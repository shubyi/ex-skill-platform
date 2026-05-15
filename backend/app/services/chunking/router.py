"""Pick a chunker based on the source's known structure.

Wired into character_build_service.build_memory_chunks — the build loop
fetches each SourceFragment along with its parent CharacterSource's
source_type and hands both to split_fragment().

Adding a new source type = add one line to _DISPATCH and (if needed) a
new chunker module. Unknown / NULL source_type falls back to recursive.
"""
from __future__ import annotations

from typing import Any, Callable

from app.services.chunking.base import Chunk
from app.services.chunking.chat_session_chunker import split_chat_text
from app.services.chunking.document_chunker import split_document_text
from app.services.chunking.recursive_splitter import split_text as split_recursive


def _split_chat(text: str) -> list[Chunk]:
    return split_chat_text(text)


def _split_document(text: str) -> list[Chunk]:
    return split_document_text(text)


def _split_prose(text: str) -> list[Chunk]:
    chunks = split_recursive(text)
    for c in chunks:
        c.meta.setdefault("source_kind", "prose_paragraph")
    return chunks


# source_type prefix → chunker. Match by prefix so chat_wechat / chat_qq /
# chat_generic / chat_chatlab / chat_anything_new all flow into the chat
# chunker without listing every variant.
_PREFIX_DISPATCH: list[tuple[str, Callable[[str], list[Chunk]]]] = [
    ("chat_", _split_chat),
    ("document", _split_document),
    ("mineru", _split_document),
    ("doc_", _split_document),
    ("note", _split_prose),
    ("pasted_memory", _split_prose),
    ("paste", _split_prose),
]


def split_fragment(
    text: str,
    source_type: str | None,
    source_meta: dict[str, Any] | None = None,
) -> list[Chunk]:
    """Public entrypoint. Routes by source_type prefix; falls back to
    recursive splitter when the type is unknown / missing.

    `source_meta` is reserved for future per-source overrides (e.g. an
    admin-set chunk size on a specific upload). Unused for now.
    """
    if not (text or "").strip():
        return []
    st = (source_type or "").strip().lower()
    chunker = _split_prose
    for prefix, fn in _PREFIX_DISPATCH:
        if st.startswith(prefix):
            chunker = fn
            break
    chunks = chunker(text)
    # Stamp the resolved source_type onto chunk meta for downstream filters.
    for c in chunks:
        c.meta.setdefault("source_type", st or None)
    return chunks
