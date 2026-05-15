"""Format-aware chunking — verifies each strategy on representative inputs
and confirms the router picks the right one by source_type."""
from __future__ import annotations

from app.services.chunking import split_fragment
from app.services.chunking.chat_session_chunker import (
    _parse_messages,
    _parse_timestamp,
    split_chat_text,
)
from app.services.chunking.document_chunker import split_document_text
from app.services.chunking.recursive_splitter import split_text as recursive_split


# ────────── recursive splitter ──────────


def test_recursive_splitter_empty_returns_empty():
    assert recursive_split("") == []
    assert recursive_split("   \n\n  ") == []


def test_recursive_splitter_packs_paragraphs_under_budget():
    text = "段落一。这是第一段。\n\n段落二。这是第二段。\n\n段落三。"
    chunks = recursive_split(text, max_chars=200)
    assert len(chunks) == 1  # all under 200 chars
    assert "段落一" in chunks[0].content
    assert "段落三" in chunks[0].content


def test_recursive_splitter_overflow_creates_multiple_chunks():
    para = "句子。" * 100  # 300 chars of repeating sentences
    chunks = recursive_split(para, max_chars=80)
    assert len(chunks) > 1
    # All chunks should respect the budget (modulo a small overlap allowance).
    for c in chunks:
        assert c.length <= 200  # max_chars + overlap room


def test_recursive_splitter_adds_sentence_overlap():
    para = "甲。乙。\n\n丙。丁。\n\n戊。己。"
    chunks = recursive_split(para, max_chars=10)  # forces splits
    if len(chunks) > 1:
        # Second chunk should start with a sentence from the previous chunk's tail.
        # The overlap implementation prepends the previous chunk's last sentence.
        joined_first = chunks[0].content
        # At least one sentence from chunk 0 should appear in chunk 1.
        last_sentence_of_0 = joined_first.split("。")[-2] + "。"
        assert last_sentence_of_0.strip() in chunks[1].content


def test_recursive_splitter_meta_marks_strategy():
    chunks = recursive_split("一段文本。")
    assert chunks[0].meta["chunk_strategy"] == "recursive"
    assert chunks[0].meta["source_kind"] == "prose_paragraph"


# ────────── chat session chunker ──────────


def test_parse_iso_timestamp_works():
    ts = _parse_timestamp("2025-05-03T03:03:23.000Z")
    assert ts is not None
    assert ts.year == 2025 and ts.month == 5 and ts.day == 3


def test_parse_hhmm_timestamp_returns_none():
    """HH:MM has no anchoring date, can't be absolutized safely."""
    assert _parse_timestamp("14:23") is None
    assert _parse_timestamp("9:05:30") is None


def test_parse_messages_handles_iso_format():
    text = """🍇 2025-05-03T03:03:23.000Z
笑啥呢

我 2025-05-03T03:03:57.000Z
衡阳的"""
    messages = _parse_messages(text)
    assert len(messages) == 2
    assert messages[0].speaker == "🍇"
    assert messages[0].content == "笑啥呢"
    assert messages[1].speaker == "我"
    assert messages[1].content == "衡阳的"


def test_chat_session_splits_on_time_gap():
    # Two clusters: 03:03 (3 messages within 30s) → 30 min gap → 04:00 (2 messages)
    text = """A 2025-05-03T03:03:00.000Z
hi

B 2025-05-03T03:03:10.000Z
hey

A 2025-05-03T03:03:20.000Z
how are you

A 2025-05-03T04:00:00.000Z
back from lunch

B 2025-05-03T04:00:30.000Z
welcome"""
    chunks = split_chat_text(text, time_gap_min=30)
    assert len(chunks) == 2
    assert chunks[0].meta["turn_count"] == 3
    assert chunks[1].meta["turn_count"] == 2
    assert chunks[0].meta["source_kind"] == "chat_session"


def test_chat_session_records_speakers_and_time_range():
    text = """A 2025-05-03T03:03:00.000Z
hi

B 2025-05-03T03:03:10.000Z
hey"""
    chunks = split_chat_text(text)
    assert chunks[0].meta["speakers"] == ["A", "B"]
    assert chunks[0].meta["time_range"][0].startswith("2025-05-03T03:03:00")
    assert chunks[0].meta["time_range"][1].startswith("2025-05-03T03:03:10")


def test_chat_session_splits_on_max_turns():
    # 12 messages in 30 seconds — well under time-gap, but exceeds max_turns.
    lines = []
    for i in range(12):
        lines.append(f"A 2025-05-03T03:03:{i:02d}.000Z")
        lines.append(f"msg {i}")
        lines.append("")
    chunks = split_chat_text("\n".join(lines), max_turns=10, max_chars=10000)
    # Expect 2 chunks: 10 turns + 2 turns
    assert len(chunks) == 2
    assert chunks[0].meta["turn_count"] == 10
    assert chunks[1].meta["turn_count"] == 2


def test_chat_session_falls_back_to_raw_when_no_messages_parse():
    """A non-chat blob fed to the chat chunker shouldn't crash — falls back
    to a single raw chunk that the caller can re-route."""
    chunks = split_chat_text("just some prose with no message headers at all")
    assert len(chunks) == 1
    assert chunks[0].meta["source_kind"] == "raw"


# ────────── document chunker ──────────


def test_document_chunker_splits_on_headings():
    md = """# 主标题
正文段落一。

## 第一节
小节段落。

## 第二节
另一段。"""
    chunks = split_document_text(md, max_chars=1000)
    # Each section produces at least 1 chunk, with heading_path bread-crumbs.
    paths = [c.meta["heading_path"] for c in chunks]
    assert ["主标题"] in paths
    assert ["主标题", "第一节"] in paths
    assert ["主标题", "第二节"] in paths


def test_document_chunker_no_headings_falls_through():
    text = "这只是一段没有标题的文字。还有第二句。"
    chunks = split_document_text(text)
    assert len(chunks) == 1
    assert chunks[0].meta["heading_path"] == []
    assert chunks[0].meta["chunk_strategy"] == "document"


# ────────── router ──────────


def test_router_routes_chat_types_to_chat_chunker():
    text = """A 2025-05-03T03:03:00.000Z
hello"""
    for source_type in ("chat_wechat", "chat_qq", "chat_generic", "chat_chatlab"):
        chunks = split_fragment(text, source_type=source_type)
        assert chunks[0].meta["chunk_strategy"] == "chat_session"
        assert chunks[0].meta["source_type"] == source_type


def test_router_routes_documents_to_doc_chunker():
    md = "# Title\nbody"
    chunks = split_fragment(md, source_type="document")
    assert chunks[0].meta["chunk_strategy"] == "document"


def test_router_falls_back_to_recursive_for_unknown_types():
    chunks = split_fragment("一段普通文本。", source_type=None)
    assert chunks[0].meta["chunk_strategy"] == "recursive"
    chunks = split_fragment("一段普通文本。", source_type="unknown_type")
    assert chunks[0].meta["chunk_strategy"] == "recursive"


def test_router_routes_pasted_memory_to_recursive():
    chunks = split_fragment("回忆段落一。\n\n回忆段落二。", source_type="pasted_memory")
    assert chunks[0].meta["chunk_strategy"] == "recursive"


def test_router_empty_input_returns_empty():
    assert split_fragment("", source_type="chat_wechat") == []
    assert split_fragment(None, source_type="chat_wechat") == []  # type: ignore[arg-type]
