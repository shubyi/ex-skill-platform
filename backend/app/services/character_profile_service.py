from __future__ import annotations

import json
import re
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Character, CharacterMemory, CharacterPersona, CharacterVersion, MemoryChunk
from app.core.config import get_settings
from app.services.entity_extraction_service import EntityExtractionService
from app.services.extractor_llm import extractor_chat
from app.services.graph_build_service import GraphBuildService
from app.services.runtime_settings import effective_settings
from app.services.siliconflow_client import SiliconFlowClient


class CharacterProfileService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.settings = get_settings()
        self.siliconflow = SiliconFlowClient()
        self._overrides_loaded = False

    async def _ensure_overrides(self) -> None:
        if self._overrides_loaded:
            return
        try:
            self.settings = await effective_settings(self.db)
        except Exception:
            pass
        self._overrides_loaded = True

    async def generate_profile(self, character_id: str) -> dict:
        await self._ensure_overrides()
        character = await self.db.get(Character, UUID(character_id))
        if not character:
            raise ValueError("character not found")

        try:
            await EntityExtractionService(self.db).extract(character_id)
        except Exception:
            pass

        # Take the top-N most salient memories and order them chronologically
        # so timeline-style sections (key_events / sweet_moments) come out in
        # natural order. Cap raw evidence to 24k chars — combined with the
        # structured-evidence block we add below, total prompt stays under
        # ~50k chars (~75k tokens for CN text), comfortably inside GLM-4.7's
        # context. Earlier 48k cap + structured block pushed past the budget
        # and the LLM hung silently / returned partial JSON.
        sample_target = 200
        chunks_result = await self.db.execute(
            select(MemoryChunk)
            .where(MemoryChunk.character_id == UUID(character_id))
            .order_by(MemoryChunk.salience_score.desc().nullslast(), MemoryChunk.created_at.asc())
            .limit(sample_target)
        )
        top_chunks = list(chunks_result.scalars().all())
        chunks = sorted(top_chunks, key=lambda c: c.created_at or 0)
        evidence_lines = []
        for chunk in chunks:
            snippet = (chunk.summary or "").strip() or (chunk.content or "")[:140].strip()
            if snippet:
                evidence_lines.append(f"- {snippet}")
        evidence = "\n".join(evidence_lines)[:24000]

        # Also feed the LLM the top curated MemoryEvents / UserPreferences /
        # Relationships we've already built — without this the profile LLM
        # only sees raw chunk snippets and stays conservative, producing 4
        # key_events even when 350+ events are available.
        structured_evidence = await self._collect_structured_evidence(character_id)

        version = await self._next_version(character_id)
        structured = await self._generate_structured(character, evidence, structured_evidence)
        persona_data = structured.get("persona", {}) or {}
        memory_data = structured.get("memory", {}) or {}

        # Always have a hard-rule baseline; merge LLM-supplied rules into the
        # mandatory ones so we never lose safety floors.
        baseline_rules = [
            "不声称自己是真实人物本人",
            "不鼓励骚扰、跟踪或现实联系真实人物",
            "不编造没有证据的复合、表白、道歉",
        ]
        llm_rules = _string_list(persona_data.get("layer0_hard_rules"))
        layer0 = list(dict.fromkeys(baseline_rules + llm_rules))

        identity = _to_dict(persona_data.get("identity")) or {
            "display_name": character.display_name,
            "relationship_type": character.relationship_type,
        }
        identity.setdefault("display_name", character.display_name)
        if character.relationship_type:
            identity.setdefault("relationship_type", character.relationship_type)

        speaking_style = _to_dict(persona_data.get("speaking_style"))
        emotional_patterns = _to_dict(persona_data.get("emotional_patterns"))
        relationship_behavior = _to_dict(persona_data.get("relationship_behavior"))
        forbidden = _string_list(persona_data.get("forbidden"))

        persona_md = _render_persona_markdown(
            layer0_hard_rules=layer0,
            identity=identity,
            speaking_style=speaking_style,
            emotional_patterns=emotional_patterns,
            relationship_behavior=relationship_behavior,
            forbidden=forbidden,
        )

        persona = CharacterPersona(
            character_id=UUID(character_id),
            version=version,
            layer0_hard_rules=layer0,
            identity=identity,
            speaking_style=speaking_style,
            emotional_patterns=emotional_patterns,
            relationship_behavior=relationship_behavior,
            markdown_content=persona_md,
            evidence_refs=[{"memory_chunk_id": str(chunk.id)} for chunk in chunks[:80]],
        )
        self.db.add(persona)
        await self.db.flush()

        timeline = _list_of_dicts(memory_data.get("timeline"))
        key_events = _list_of_dicts(memory_data.get("key_events"))
        common_experiences = _list_of_dicts(memory_data.get("common_experiences"))
        places = _list_of_dicts(memory_data.get("places"))
        inside_jokes = _list_of_dicts(memory_data.get("inside_jokes"))
        conflict_patterns = _list_of_dicts(memory_data.get("conflict_patterns"))
        sweet_moments = _list_of_dicts(memory_data.get("sweet_moments"))
        missing_evidence = _string_list(memory_data.get("missing_evidence"))

        memory_md = _render_memory_markdown(
            timeline=timeline,
            key_events=key_events,
            common_experiences=common_experiences,
            places=places,
            inside_jokes=inside_jokes,
            conflict_patterns=conflict_patterns,
            sweet_moments=sweet_moments,
            missing_evidence=missing_evidence,
        )

        memory = CharacterMemory(
            character_id=UUID(character_id),
            version=version,
            timeline=timeline,
            key_events=key_events,
            places=places,
            inside_jokes=inside_jokes,
            conflict_patterns=conflict_patterns,
            sweet_moments=sweet_moments,
            markdown_content=memory_md,
            evidence_refs=[{"memory_chunk_id": str(chunk.id)} for chunk in chunks[:80]],
        )
        self.db.add(memory)
        await self.db.flush()

        runtime_prompt = self._build_runtime_prompt(persona_md, memory_md)
        version_row = CharacterVersion(
            character_id=UUID(character_id),
            version=version,
            persona_id=persona.id,
            memory_id=memory.id,
            runtime_prompt=runtime_prompt,
            change_summary="Generated structured persona and relationship memory.",
        )
        self.db.add(version_row)
        await self.db.flush()
        character.current_version_id = version_row.id
        character.status = "ready"
        await self.db.commit()

        try:
            await GraphBuildService(self.db).build_from_postgres(character_id)
        except Exception:
            pass

        return {
            "version": version,
            "persona_id": str(persona.id),
            "memory_id": str(memory.id),
            "version_id": str(version_row.id),
            "persona_markdown": persona_md,
            "memory_markdown": memory_md,
            "structured_ok": structured.get("_ok", False),
        }

    async def get_current_profile(self, character_id: str) -> dict:
        persona_result = await self.db.execute(
            select(CharacterPersona)
            .where(CharacterPersona.character_id == UUID(character_id))
            .order_by(CharacterPersona.version.desc())
            .limit(1)
        )
        memory_result = await self.db.execute(
            select(CharacterMemory)
            .where(CharacterMemory.character_id == UUID(character_id))
            .order_by(CharacterMemory.version.desc())
            .limit(1)
        )
        persona = persona_result.scalar_one_or_none()
        memory = memory_result.scalar_one_or_none()
        return {
            "persona": persona.markdown_content if persona else "",
            "memory": memory.markdown_content if memory else "",
            "version": persona.version if persona else None,
        }

    async def _next_version(self, character_id: str) -> int:
        result = await self.db.execute(
            select(func.max(CharacterVersion.version)).where(CharacterVersion.character_id == UUID(character_id))
        )
        current = result.scalar_one_or_none() or 0
        return int(current) + 1

    async def _collect_structured_evidence(self, character_id: str) -> str:
        """Pull the top curated LTM rows into a compact text block the
        profile LLM can use as ground-truth candidates. Without this, the
        profile prompt sees only raw 160-char chunk snippets and tends to
        return 3-5 generic key_events even when 100+ MemoryEvents exist.
        """
        from app.models import MemoryEvent, Relationship, UserPreference, Entity

        # Top events by salience — these are already LLM-summarised ≥80
        # importance clusters and the highest-quality candidate set for
        # the profile's `key_events` section.
        ev_rows = (await self.db.execute(
            select(MemoryEvent)
            .where(
                MemoryEvent.character_id == UUID(character_id),
                MemoryEvent.status == "active",
            )
            .order_by(MemoryEvent.salience_score.desc().nullslast())
            .limit(40)
        )).scalars().all()

        pref_rows = (await self.db.execute(
            select(UserPreference)
            .where(
                UserPreference.character_id == UUID(character_id),
                UserPreference.status == "active",
            )
            .order_by(UserPreference.strength.desc().nullslast())
            .limit(30)
        )).scalars().all()

        rel_rows = (await self.db.execute(
            select(Relationship)
            .where(
                Relationship.character_id == UUID(character_id),
                Relationship.status == "active",
            )
            .order_by(Relationship.strength.desc().nullslast())
            .limit(30)
        )).scalars().all()

        # Person/place/event entity names so the LLM has the canonical
        # vocabulary to draw from instead of inventing names.
        ent_rows = (await self.db.execute(
            select(Entity)
            .where(
                Entity.character_id == UUID(character_id),
                Entity.entity_type.in_(["person", "place", "event"]),
            )
            .order_by(Entity.confidence.desc().nullslast())
            .limit(60)
        )).scalars().all()

        # Resolve entity-id → canonical name for relationship readability.
        ent_by_id = {str(e.id): e.canonical_name for e in ent_rows}
        # Pull any extra entities referenced by relationships that didn't
        # make the top-60 cut.
        missing_ids = {
            str(r.from_entity_id) for r in rel_rows if str(r.from_entity_id) not in ent_by_id
        } | {
            str(r.to_entity_id) for r in rel_rows if str(r.to_entity_id) not in ent_by_id
        }
        if missing_ids:
            extra = (await self.db.execute(
                select(Entity).where(Entity.id.in_([UUID(i) for i in missing_ids]))
            )).scalars().all()
            ent_by_id.update({str(e.id): e.canonical_name for e in extra})

        parts: list[str] = []
        if ev_rows:
            parts.append("【已抽取关键事件候选 (按 salience 排序)】")
            for e in ev_rows:
                bullet = f"- {e.title}"
                if e.summary:
                    bullet += f": {e.summary[:200]}"
                if e.significance:
                    bullet += f" [意义: {e.significance[:120]}]"
                parts.append(bullet)
        if pref_rows:
            parts.append("\n【已抽取偏好】")
            for p in pref_rows:
                parts.append(
                    f"- [{p.subject}/{p.polarity} strength={p.strength}] {p.target}"
                )
        if rel_rows:
            parts.append("\n【已抽取人物关系 (按 strength 排序)】")
            for r in rel_rows:
                a = ent_by_id.get(str(r.from_entity_id), "?")
                b = ent_by_id.get(str(r.to_entity_id), "?")
                parts.append(
                    f"- {a} —[{r.relation_type} strength={r.strength}]→ {b}"
                )
        if ent_rows:
            by_type: dict[str, list[str]] = {}
            for e in ent_rows:
                by_type.setdefault(e.entity_type or "?", []).append(e.canonical_name)
            parts.append("\n【已识别实体】")
            for t, names in by_type.items():
                parts.append(f"- {t}: {', '.join(names[:30])}")

        return "\n".join(parts)

    async def _generate_structured(
        self,
        character: Character,
        evidence: str,
        structured_evidence: str = "",
    ) -> dict:
        schema_hint = """
{
  "persona": {
    "layer0_hard_rules": ["不可违反的行为底线，3-6 条"],
    "identity": {
      "display_name": "显示名",
      "race_or_role": "种族或角色定位（如 机凯种 / 朋友 / 母亲）",
      "appearance": "外貌特征一句话",
      "background": "重要背景一句话"
    },
    "speaking_style": {
      "tone": "整体语气",
      "habits": ["说话习惯/口头禅 3-6 条"],
      "examples": ["典型台词举例 1-3 条"]
    },
    "emotional_patterns": {
      "default_mood": "默认情绪",
      "triggers": ["触发情绪波动的话题或场景"],
      "expression": "情绪在语言/行为上的表现"
    },
    "relationship_behavior": {
      "with_user": "与对方（用户视角）的互动模式",
      "with_others": [{"name": "其他重要关系人", "behavior": "互动方式"}]
    },
    "forbidden": ["明确不该编造或越过的内容"]
  },
  "memory": {
    "timeline": [{"time": "时间或阶段", "title": "事件标题", "summary": "1-2 句概述"}],
    "key_events": [{"title": "关键事件", "summary": "概述", "significance": "为什么重要"}],
    "common_experiences": [{"title": "共同经历", "summary": "概述"}],
    "places": [{"name": "地点名", "significance": "意义"}],
    "inside_jokes": [{"phrase": "梗或暗号", "context": "出处或含义"}],
    "conflict_patterns": [{"trigger": "诱因", "pattern": "通常如何冲突或化解"}],
    "sweet_moments": [{"title": "甜蜜片段", "summary": "概述"}],
    "missing_evidence": ["素材没覆盖到、不该编造的内容"]
  }
}
""".strip()

        prompt = f"""
你是一个角色画像与关系记忆生成器。基于素材生成 **严格 JSON**（不要 markdown、不要解释、不要 ``` 包裹），结构如下：

{schema_hint}

要求：
- 只输出一个合法的 JSON 对象，不要任何其他文字。
- 数组里没有内容就给空数组 []，不要省略字段。
- 凡是素材里没明确提到的，放进 memory.missing_evidence，不要编造。
- 字符串值用简体中文，简洁但不丢关键信息。
- **memory.timeline 至少 8-15 条**，按时间排序，覆盖关系发展的不同阶段。
- **memory.key_events 至少 8-15 条**，从【已抽取关键事件候选】里挑选最有代表性的（不是全部照搬，要合并重复主题）。每条 significance 字段必填。
- 优先使用【已识别实体】里的人名/地名作为 canonical 写法，不要为同一个人编造多种称呼。
- 如果【已抽取人物关系】里有 romantic/parent/sibling 等明确关系，写进 relationship_behavior.with_others。

角色基础信息：
- 显示名：{character.display_name}
- 关系类型：{character.relationship_type or '未设'}
- 描述：{character.description or '暂无'}

{structured_evidence}

【原始素材片段】
{evidence or '（暂无素材）'}
""".strip()

        # Profile generation uses its own provider — emotional couple-chat
        # evidence trips mimo's safety filter ("rejected as high risk"),
        # producing a 60-char refusal string instead of structured JSON.
        # Default profile_provider=siliconflow (GLM-4.7) handles the same
        # content without rejection.
        profile_provider = (
            getattr(self.settings, "profile_provider", "") or None
        )
        profile_model = (
            getattr(self.settings, "profile_model", "") or None
        )

        try:
            response = await extractor_chat(
                self.settings,
                self.siliconflow,
                messages=[
                    {"role": "system", "content": "你擅长从聊天记录和回忆中抽取严谨的结构化角色档案。只输出 JSON。"},
                    {"role": "user", "content": prompt},
                ],
                provider=profile_provider,
                model_override=profile_model,
                temperature=0.2,
                top_p=0.7,
                stream=False,
                enable_thinking=False,
                response_format={"type": "json_object"},
            )
            content = response["choices"][0]["message"]["content"]
        except Exception as exc:
            return {"_ok": False, "_error": str(exc)}

        parsed = _safe_json(content)
        if not isinstance(parsed, dict):
            return {"_ok": False, "_raw": str(parsed)[:1000] if parsed is not None else content[:1000]}
        parsed["_ok"] = True
        return parsed

    def _build_runtime_prompt(self, persona_md: str, memory_md: str) -> str:
        return f"""
你正在模拟一个基于用户记忆和材料生成的角色。
不要讨好用户，要根据 Persona 和 Relationship Memory 生成这个角色更可能说出的话。

{persona_md}

{memory_md}

硬规则：
- 不声称自己是真实人物本人。
- 不主动建议用户联系、骚扰、跟踪真实人物。
- 不编造没有证据的重大关系变化。
""".strip()


# ---------- helpers ----------

_JSON_BLOCK_RE = re.compile(r"\{[\s\S]*\}")


def _safe_json(content: str):
    if not content:
        return None
    text = content.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    m = _JSON_BLOCK_RE.search(text)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def _to_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _string_list(value) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if item is not None and str(item).strip()]
    return []


def _list_of_dicts(value) -> list[dict]:
    if not isinstance(value, list):
        return []
    out: list[dict] = []
    for item in value:
        if isinstance(item, dict):
            out.append(item)
        elif item is not None:
            out.append({"summary": str(item)})
    return out


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {item}" for item in items if item)


def _render_persona_markdown(
    layer0_hard_rules: list[str],
    identity: dict,
    speaking_style: dict,
    emotional_patterns: dict,
    relationship_behavior: dict,
    forbidden: list[str],
) -> str:
    parts = ["# Persona", ""]

    parts.append("## Layer 0 硬规则")
    parts.append(_bullets(layer0_hard_rules) or "- （未提供）")
    parts.append("")

    parts.append("## 身份")
    if identity:
        for k, v in identity.items():
            parts.append(f"- **{_label(k)}**：{_inline(v)}")
    else:
        parts.append("- 证据不足")
    parts.append("")

    parts.append("## 说话风格")
    parts.append(_render_kv_block(speaking_style))
    parts.append("")

    parts.append("## 情绪模式")
    parts.append(_render_kv_block(emotional_patterns))
    parts.append("")

    parts.append("## 关系行为")
    parts.append(_render_relationship_block(relationship_behavior))
    parts.append("")

    if forbidden:
        parts.append("## 禁止编造")
        parts.append(_bullets(forbidden))
        parts.append("")

    return "\n".join(parts).strip()


def _render_kv_block(data: dict) -> str:
    if not data:
        return "- 证据不足"
    lines: list[str] = []
    for k, v in data.items():
        label = _label(k)
        if isinstance(v, list):
            sub = "\n".join(f"  - {_inline(x)}" for x in v if x is not None and str(x).strip())
            if sub:
                lines.append(f"- **{label}**：")
                lines.append(sub)
            else:
                lines.append(f"- **{label}**：（无）")
        else:
            lines.append(f"- **{label}**：{_inline(v)}")
    return "\n".join(lines) or "- 证据不足"


def _render_relationship_block(data: dict) -> str:
    if not data:
        return "- 证据不足"
    lines: list[str] = []
    with_user = data.get("with_user")
    if with_user:
        lines.append(f"- **与你**：{_inline(with_user)}")
    others = data.get("with_others")
    if isinstance(others, list):
        for entry in others:
            if isinstance(entry, dict):
                name = entry.get("name") or entry.get("who") or "其他人"
                behavior = entry.get("behavior") or entry.get("summary") or ""
                lines.append(f"- **{name}**：{_inline(behavior)}")
    for k, v in data.items():
        if k in {"with_user", "with_others"}:
            continue
        lines.append(f"- **{_label(k)}**：{_inline(v)}")
    return "\n".join(lines) or "- 证据不足"


def _render_memory_markdown(
    timeline: list[dict],
    key_events: list[dict],
    common_experiences: list[dict],
    places: list[dict],
    inside_jokes: list[dict],
    conflict_patterns: list[dict],
    sweet_moments: list[dict],
    missing_evidence: list[str],
) -> str:
    parts = ["# Relationship Memory", ""]

    parts.append("## 时间线")
    if timeline:
        for i, ev in enumerate(timeline, 1):
            t = ev.get("time") or ""
            title = ev.get("title") or ev.get("name") or ""
            summary = ev.get("summary") or ev.get("description") or ""
            head = f"{i}. **{title}**" if title else f"{i}."
            if t:
                head += f"（{t}）"
            parts.append(head)
            if summary:
                parts.append(f"   {summary}")
    else:
        parts.append("- 证据不足")
    parts.append("")

    parts.append("## 关键事件")
    parts.append(_render_event_list(key_events))
    parts.append("")

    parts.append("## 共同经历")
    parts.append(_render_event_list(common_experiences))
    parts.append("")

    parts.append("## 地点")
    if places:
        for p in places:
            name = p.get("name") or "—"
            sig = p.get("significance") or p.get("summary") or ""
            parts.append(f"- **{name}**：{sig}" if sig else f"- **{name}**")
    else:
        parts.append("- 证据不足")
    parts.append("")

    parts.append("## Inside Jokes")
    if inside_jokes:
        for j in inside_jokes:
            phrase = j.get("phrase") or j.get("title") or "—"
            ctx = j.get("context") or j.get("summary") or ""
            parts.append(f"- **{phrase}**：{ctx}" if ctx else f"- **{phrase}**")
    else:
        parts.append("- 证据不足")
    parts.append("")

    parts.append("## 争吵模式")
    if conflict_patterns:
        for c in conflict_patterns:
            trig = c.get("trigger") or "—"
            pat = c.get("pattern") or c.get("summary") or ""
            parts.append(f"- **{trig}** → {pat}" if pat else f"- **{trig}**")
    else:
        parts.append("- 证据不足")
    parts.append("")

    parts.append("## 甜蜜瞬间")
    parts.append(_render_event_list(sweet_moments))
    parts.append("")

    if missing_evidence:
        parts.append("## 证据不足")
        parts.append(_bullets(missing_evidence))
        parts.append("")

    return "\n".join(parts).strip()


def _render_event_list(items: list[dict]) -> str:
    if not items:
        return "- 证据不足"
    lines: list[str] = []
    for it in items:
        title = it.get("title") or it.get("name") or "—"
        summary = it.get("summary") or it.get("description") or ""
        sig = it.get("significance")
        line = f"- **{title}**"
        if summary:
            line += f"：{summary}"
        if sig:
            line += f"（{sig}）"
        lines.append(line)
    return "\n".join(lines)


_LABELS = {
    "display_name": "显示名",
    "race_or_role": "种族 / 角色",
    "appearance": "外貌",
    "background": "背景",
    "relationship_type": "关系",
    "tone": "语气",
    "habits": "习惯",
    "examples": "示例台词",
    "default_mood": "默认情绪",
    "triggers": "触发点",
    "expression": "表现方式",
    "with_user": "与你",
    "with_others": "与他人",
}


def _label(key: str) -> str:
    return _LABELS.get(key, key)


def _inline(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (str, int, float)):
        return str(value)
    if isinstance(value, list):
        return "、".join(_inline(v) for v in value if v is not None and str(v).strip())
    if isinstance(value, dict):
        return "；".join(f"{_label(k)}：{_inline(v)}" for k, v in value.items())
    return str(value)
