"""Format-aware chunking pipeline.

Replaces the legacy `character_build_service._split_text` regex splitter
with chunkers that exploit the source's known structure:

- chat_wechat / chat_qq / chat_generic / chat_chatlab → chat_session_chunker
  splits on time gaps + speaker continuity, producing semantically coherent
  conversational sessions.
- document / mineru exports → document_chunker (heading-aware).
- pasted_memory / note / unknown → recursive_splitter (paragraphs → sentences,
  with 1-sentence overlap).

Public surface: `split_fragment(text, source_type, source_meta)` → list[Chunk].
"""
from __future__ import annotations

from app.services.chunking.base import Chunk
from app.services.chunking.router import split_fragment

__all__ = ["Chunk", "split_fragment"]
