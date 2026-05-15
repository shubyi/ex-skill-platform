"""Common types + helpers for the chunking package."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


# Per-chunk char budgets — tuned per source type. Override via runtime
# settings later if a corpus needs different sizing.
CHAT_SESSION_MAX_CHARS = 1500
CHAT_SESSION_MAX_TURNS = 10
CHAT_SESSION_TIME_GAP_MIN = 30  # minutes — start a new session beyond this gap

DOC_CHUNK_MAX_CHARS = 1200
RECURSIVE_CHUNK_MAX_CHARS = 900
RECURSIVE_OVERLAP_SENTENCES = 1


@dataclass
class Chunk:
    """A single chunk of text plus structural metadata.

    `meta` is forwarded onto MemoryChunk.meta JSONB on persist, so any field
    here becomes filterable/queryable downstream (e.g. retrieve filtered by
    speaker or time_range).

    Always-present keys:
      source_kind: 'chat_session' | 'doc_section' | 'prose_paragraph' | 'raw'
    Optional keys:
      speakers: list[str] (chat only)
      time_range: [iso_start, iso_end] (chat only)
      turn_count: int (chat only)
      heading_path: list[str] (document only)
      chunk_strategy: 'chat_session' | 'document' | 'recursive'
    """

    content: str
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def length(self) -> int:
        return len(self.content)
