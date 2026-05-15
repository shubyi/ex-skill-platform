"""Slot renderers should fail gracefully on empty input and respect their
char budgets so a flood of one source type can't crowd out the others."""
from __future__ import annotations

from app.services import prompt_builder


def test_empty_inputs_render_to_empty_string():
    assert prompt_builder.render_events_block([]) == ""
    assert prompt_builder.render_preferences_block([]) == ""
    assert prompt_builder.render_entities_block([]) == ""
    assert prompt_builder.render_related_block([]) == ""
    assert prompt_builder.render_working_memory_block(None) == ""
    assert prompt_builder.render_summary_block(None, "") == ""


def test_events_block_includes_title_summary_and_significance():
    events = [
        {"title": "山顶看日出", "summary": "周末和朋友去爬山", "significance": "第一次结伴出行"},
        {"title": "生日聚餐", "summary": "在小酒馆过的", "significance": ""},
    ]
    out = prompt_builder.render_events_block(events)
    assert out.startswith("[Related Events]")
    assert "山顶看日出" in out
    assert "周末和朋友去爬山" in out
    assert "第一次结伴出行" in out  # significance appears in parens
    assert "生日聚餐" in out


def test_events_block_respects_budget():
    events = [{"title": "a" * 100, "summary": "b" * 200, "significance": "c" * 50} for _ in range(20)]
    out = prompt_builder.render_events_block(events, budget=400)
    # Budget is 400 chars; with 20 large events the renderer must stop early.
    assert len(out) <= 600  # header + a few items


def test_preferences_block_renders_subject_and_polarity():
    prefs = [
        {"subject": "user", "polarity": "like", "target": "辣的"},
        {"subject": "character", "polarity": "dislike", "target": "下雨天"},
    ]
    out = prompt_builder.render_preferences_block(prefs)
    assert "用户 like 辣的" in out
    assert "角色 dislike 下雨天" in out


def test_summary_block_prefers_struct_when_present():
    struct = {
        "summary": "用户在追问项目进度",
        "current_topic": "上线时间",
        "unresolved_intents": ["确认部署日期"],
        "emotions": ["焦虑"],
    }
    out = prompt_builder.render_summary_block(struct, free_text="这是旧的纯文本摘要")
    assert "用户在追问项目进度" in out
    assert "当前话题：上线时间" in out
    assert "确认部署日期" in out
    assert "焦虑" in out
    # Free-text shouldn't leak in when struct is present.
    assert "这是旧的纯文本摘要" not in out


def test_summary_block_falls_back_to_free_text():
    out = prompt_builder.render_summary_block(None, free_text="legacy summary")
    assert out.startswith("[Conversation Summary so far]")
    assert "legacy summary" in out


def test_working_memory_block_renders_topic_and_entities():
    wm = {
        "active_topic": "迁移数据库",
        "active_entities": ["User表", "PostgreSQL"],
        "pending_questions": ["是否要保留旧索引？"],
    }
    out = prompt_builder.render_working_memory_block(wm)
    assert "迁移数据库" in out
    assert "User表" in out
    assert "是否要保留旧索引？" in out


def test_evidence_block_truncates_per_chunk_and_total():
    items = [{"content": "x" * 1000} for _ in range(20)]
    out = prompt_builder.render_evidence_block(items, chunk_cap=200, total_cap=600)
    # Three 200-char chunks fit under 600 cap (including bullet markers/newlines).
    assert out.count("- ") <= 4
