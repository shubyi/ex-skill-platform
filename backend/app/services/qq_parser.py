from __future__ import annotations

import re
from dataclasses import dataclass

# QQ exported chat format example:
# 2024-03-12 14:23:11 张三(123456)
# 内容
HEAD_LINE = re.compile(
    r"^\d{4}-\d{1,2}-\d{1,2}\s+\d{1,2}:\d{2}(?::\d{2})?\s+(.+?)(?:\(\d+\)|<.+?>)?$"
)


@dataclass
class QQMessage:
    speaker: str
    timestamp: str
    content: str


def parse_qq_text(text: str) -> list[QQMessage]:
    out: list[QQMessage] = []
    current: QQMessage | None = None
    for raw in (text or "").splitlines():
        line = raw.rstrip()
        m = HEAD_LINE.match(line)
        if m:
            if current and current.content.strip():
                out.append(current)
            current = QQMessage(speaker=m.group(1).strip(), timestamp=line, content="")
            continue
        if current is None:
            continue
        current.content = (current.content + "\n" + line).strip()
    if current and current.content.strip():
        out.append(current)
    return out
