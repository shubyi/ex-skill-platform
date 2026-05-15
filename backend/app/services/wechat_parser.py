from __future__ import annotations

import re
from dataclasses import dataclass

DATE_LINE = re.compile(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}.*$")
SPEAKER_LINE = re.compile(r"^([一-龥A-Za-z0-9_\.\- ]{1,40})\s+\d{1,2}:\d{2}(:\d{2})?$")


@dataclass
class WeChatMessage:
    speaker: str
    timestamp: str | None
    content: str


def messages_to_normalized_text(messages: list) -> str:
    """Render a list of {speaker,timestamp,content} into a uniform plain text.
    Strips the speaker out of the original timestamp line if present, to avoid duplication."""
    lines: list[str] = []
    for m in messages:
        speaker = getattr(m, "speaker", None) or "?"
        ts_raw = getattr(m, "timestamp", None) or ""
        # Some parsers stuff the whole header line ("张三 14:23") into timestamp; strip the leading speaker.
        ts = ts_raw
        if speaker and ts.startswith(speaker):
            ts = ts[len(speaker):].strip()
        content = (getattr(m, "content", "") or "").strip()
        if not content:
            continue
        header = f"{speaker} {ts}".strip()
        lines.append(header)
        lines.append(content)
        lines.append("")
    return "\n".join(lines).strip()


def parse_wechat_text(text: str) -> list[WeChatMessage]:
    """Parse the typical WeChat exported text format:
    昵称 14:23
    内容内容
    内容续行
    """
    lines = [ln.rstrip() for ln in (text or "").splitlines()]
    out: list[WeChatMessage] = []
    current: WeChatMessage | None = None
    for line in lines:
        if DATE_LINE.match(line):
            if current and current.content.strip():
                out.append(current)
                current = None
            continue
        m = SPEAKER_LINE.match(line)
        if m:
            if current and current.content.strip():
                out.append(current)
            current = WeChatMessage(speaker=m.group(1).strip(), timestamp=line, content="")
            continue
        if current is None:
            continue
        current.content = (current.content + "\n" + line).strip()
    if current and current.content.strip():
        out.append(current)
    return out
