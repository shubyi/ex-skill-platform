"""Verify the summary JSON parser tolerates the LLM's typical formatting
quirks (markdown fences, leading prose, trailing whitespace, etc.)."""
from __future__ import annotations

from app.services.chat_service import _parse_summary_json


def test_plain_json_parses():
    raw = '{"summary": "ok", "current_topic": "x"}'
    parsed = _parse_summary_json(raw)
    assert parsed == {"summary": "ok", "current_topic": "x"}


def test_markdown_fenced_json_parses():
    raw = "```json\n{\"summary\": \"ok\"}\n```"
    parsed = _parse_summary_json(raw)
    assert parsed == {"summary": "ok"}


def test_json_embedded_in_prose_extracts():
    raw = '抱歉，我先输出 JSON： {"summary": "ok", "emotions": ["happy"]}'
    parsed = _parse_summary_json(raw)
    assert parsed is not None
    assert parsed["summary"] == "ok"


def test_invalid_json_returns_none():
    assert _parse_summary_json("this is not json") is None
    assert _parse_summary_json("") is None
    assert _parse_summary_json(None) is None  # type: ignore[arg-type]


def test_non_object_returns_none():
    # The parser only accepts top-level JSON objects.
    assert _parse_summary_json("[1, 2, 3]") is None
    assert _parse_summary_json('"a string"') is None
