"""Slot-based system-prompt assembly for the multi-source retrieval flow.

Where the legacy build_messages stuffed a single `runtime_prompt` markdown
blob plus a flat list of memory chunks into the system prompt, this module
renders one section per LTM source so the model can attend to each
independently:

  [Persona / Relationship Memory]   ← stable, character-level
  [Working Memory]                  ← Redis hash, very recent state
  [Conversation Summary]            ← rolling JSON summary
  [Related Events]                  ← top-K MemoryEvent rows by similarity
  [Related Preferences]             ← UserPreference rows by similarity
  [Related Entities]                ← Entity rows + 1-hop graph neighbors
  [Relevant Memories]               ← MemoryChunk rerank top-N
  [Recent Conversation]             ← last N raw turns

Each renderer enforces a per-section char budget so a flood of one source
type can't crowd out the others. Empty inputs collapse to nothing instead
of a bare header.
"""
from __future__ import annotations

# Per-slot char budgets — sum stays well under typical 32k context windows.
# Tweak via runtime_settings if needed.
DEFAULT_BUDGETS = {
    "events": 1500,
    "preferences": 600,
    "entities": 600,
    "related": 400,
    "working_memory": 400,
    "summary": 1500,
    "evidence": 5000,
    "recent": 3000,
}


def render_events_block(events: list[dict], budget: int = DEFAULT_BUDGETS["events"]) -> str:
    if not events:
        return ""
    lines = ["[Related Events]"]
    used = 0
    for ev in events:
        title = (ev.get("title") or "").strip()
        summary = (ev.get("summary") or "").strip()
        sig = (ev.get("significance") or "").strip()
        if not title and not summary:
            continue
        line = f"- **{title}**：{summary}"
        if sig:
            line += f"（{sig}）"
        if used + len(line) > budget:
            break
        lines.append(line)
        used += len(line)
    return "\n".join(lines) if len(lines) > 1 else ""


def render_preferences_block(prefs: list[dict], budget: int = DEFAULT_BUDGETS["preferences"]) -> str:
    if not prefs:
        return ""
    lines = ["[Related Preferences]"]
    used = 0
    for p in prefs:
        subj = p.get("subject") or "user"
        pol = p.get("polarity") or "like"
        target = (p.get("target") or "").strip()
        if not target:
            continue
        actor = "用户" if subj == "user" else "角色"
        line = f"- {actor} {pol} {target}"
        if used + len(line) > budget:
            break
        lines.append(line)
        used += len(line)
    return "\n".join(lines) if len(lines) > 1 else ""


def render_entities_block(entities: list[dict], budget: int = DEFAULT_BUDGETS["entities"]) -> str:
    if not entities:
        return ""
    lines = ["[Related Entities]"]
    used = 0
    for e in entities:
        name = (e.get("canonical_name") or e.get("name") or "").strip()
        if not name:
            continue
        summary = (e.get("summary") or "").strip()
        line = f"- **{name}**" + (f"：{summary}" if summary else "")
        if used + len(line) > budget:
            break
        lines.append(line)
        used += len(line)
    return "\n".join(lines) if len(lines) > 1 else ""


def render_related_block(related: list[dict], budget: int = DEFAULT_BUDGETS["related"]) -> str:
    """Graph 1-hop expansion — abbreviated since we mostly want signal that
    these neighbors exist, not their full payload."""
    if not related:
        return ""
    lines = ["[Graph Neighbors]"]
    used = 0
    for r in related:
        name = (
            r.get("canonical_name")
            or r.get("title")
            or r.get("name")
            or r.get("_key")
            or ""
        )
        kind = r.get("_type") or r.get("entity_type") or ""
        if not name:
            continue
        line = f"- ({kind}) {name}"
        if used + len(line) > budget:
            break
        lines.append(line)
        used += len(line)
    return "\n".join(lines) if len(lines) > 1 else ""


def render_working_memory_block(wm: dict | None, budget: int = DEFAULT_BUDGETS["working_memory"]) -> str:
    if not wm:
        return ""
    parts: list[str] = []
    topic = (wm.get("active_topic") or "").strip()
    if topic:
        parts.append(f"- 当前话题：{topic}")
    entities = wm.get("active_entities") or []
    if isinstance(entities, list) and entities:
        parts.append(f"- 当前提到：{', '.join(str(e) for e in entities[:6])}")
    pending = wm.get("pending_questions") or []
    if isinstance(pending, list) and pending:
        parts.append("- 未解决的问题：" + "; ".join(str(q) for q in pending[:3]))
    if not parts:
        return ""
    body = "\n".join(parts)
    if len(body) > budget:
        body = body[: budget - 1] + "…"
    return "[Working Memory]\n" + body


def render_summary_block(summary_struct: dict | None, free_text: str, budget: int = DEFAULT_BUDGETS["summary"]) -> str:
    """Prefer structured summary fields when present; fall back to the legacy
    free-text summary for back-compat with conversations that haven't been
    re-summarized since the structured upgrade."""
    if summary_struct:
        body_parts: list[str] = []
        s = (summary_struct.get("summary") or "").strip()
        if s:
            body_parts.append(s)
        topic = (summary_struct.get("current_topic") or "").strip()
        if topic:
            body_parts.append(f"当前话题：{topic}")
        intents = summary_struct.get("unresolved_intents") or []
        if isinstance(intents, list) and intents:
            body_parts.append("未解决：" + "；".join(str(i) for i in intents[:3]))
        emotions = summary_struct.get("emotions") or []
        if isinstance(emotions, list) and emotions:
            body_parts.append("情绪：" + "、".join(str(e) for e in emotions[:3]))
        body = "\n".join(body_parts).strip()
        if body:
            if len(body) > budget:
                body = body[: budget - 1] + "…"
            return "[Conversation Summary so far]\n" + body
    body = (free_text or "").strip()
    if not body:
        return ""
    if len(body) > budget:
        body = body[: budget - 1] + "…"
    return "[Conversation Summary so far]\n" + body


def render_evidence_block(evidence: list[dict], chunk_cap: int, total_cap: int) -> str:
    if not evidence:
        return ""
    lines: list[str] = []
    used = 0
    for item in evidence:
        content = (item.get("content") or "").strip()
        if not content:
            continue
        snippet = content[:chunk_cap]
        if used + len(snippet) > total_cap:
            break
        lines.append(f"- {snippet}")
        used += len(snippet)
    return "\n".join(lines)
