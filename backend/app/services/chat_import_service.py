"""Auto-detect and normalize chat-history exports (WeChat / QQ / generic TXT / HTML / CSV / ZIP).

Returns a uniform plain-text body and a structured stats dict, ready to be stored
as a SourceFragment + CharacterSource without further user wrangling.
"""
from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from dataclasses import asdict, dataclass
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

from app.services.qq_parser import parse_qq_text
from app.services.wechat_parser import (
    messages_to_normalized_text,
    parse_wechat_text,
)

QQ_HEAD_RE = re.compile(
    r"^\d{4}-\d{1,2}-\d{1,2}\s+\d{1,2}:\d{2}(?::\d{2})?\s+\S",
    re.MULTILINE,
)
WECHAT_HEAD_RE = re.compile(
    r"^[一-龥A-Za-z0-9_\.\- ]{1,40}\s+\d{1,2}:\d{2}(?::\d{2})?\s*$",
    re.MULTILINE,
)
# Column name fingerprints for the two MemoTrace / WeChatMsg CSV variants.
# Old (PascalCase): Type / IsSender / StrContent / NickName / StrTime
# New (snake_case): type_name / is_sender / msg / talker / CreateTime
MEMOTRACE_CSV_HEADERS = {"localId", "MsgSvrID", "Type", "SubType", "IsSender", "CreateTime", "Status", "StrContent"}
MEMOTRACE_CSV_HEADERS_NEW = {"MsgSvrID", "type_name", "is_sender", "talker", "msg", "CreateTime"}


@dataclass
class ImportResult:
    platform: str  # "wechat" / "qq" / "generic"
    message_count: int
    speakers: list[str]
    normalized_text: str
    notes: list[str]


class _PlainHTMLStripper(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in {"br", "p", "div", "tr", "li"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"p", "div", "tr", "li"}:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def _html_to_text(html: str) -> str:
    parser = _PlainHTMLStripper()
    try:
        parser.feed(html)
    except Exception:
        return html
    text = "".join(parser.parts)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _decode_bytes(data: bytes) -> str:
    for enc in ("utf-8", "utf-8-sig", "gb18030", "gbk", "big5", "latin-1"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = data.decode("utf-8", errors="ignore")
    # Postgres TEXT/VARCHAR columns reject NUL bytes; strip them and other
    # rare C0 controls that occasionally leak in from chat-export tooling.
    if "\x00" in text:
        text = text.replace("\x00", "")
    return text


def _parse_memotrace_csv(text: str) -> list[dict]:
    """MemoTrace / WeChatMsg CSV exports — handles both column schemes:
    - Old PascalCase: Type=1 text, StrContent, IsSender, NickName, StrTime
    - New snake_case: type_name=text, msg, is_sender, talker, CreateTime
    """
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return []
    field_set = set(reader.fieldnames)
    is_new = bool(MEMOTRACE_CSV_HEADERS_NEW & field_set) and "msg" in field_set
    is_old = bool(MEMOTRACE_CSV_HEADERS & field_set) and ("StrContent" in field_set or "Type" in field_set)
    if not (is_new or is_old):
        return []
    out: list[dict] = []
    for row in reader:
        if is_new:
            type_name = (row.get("type_name") or "").strip().lower()
            # Accept text/reply only; the new format spells the type as a word
            if type_name and type_name not in {"text", "reply"}:
                continue
            content = (row.get("msg") or "").strip()
            if not content:
                continue
            is_sender = (row.get("is_sender") or "").strip()
            speaker = "我" if is_sender == "1" else (row.get("talker") or row.get("nickname") or "ta")
            ts = (row.get("CreateTime") or row.get("createTime") or "").strip()
        else:
            # Old format: Type=1 means text; ignore image/voice/etc.
            msg_type = (row.get("Type") or "").strip()
            if msg_type and msg_type != "1":
                continue
            content = (row.get("StrContent") or "").strip()
            if not content:
                continue
            is_sender = (row.get("IsSender") or "").strip()
            speaker = "我" if is_sender == "1" else (row.get("NickName") or row.get("Remark") or "ta")
            ts = (row.get("StrTime") or row.get("CreateTime") or "").strip()
        out.append({"speaker": speaker, "timestamp": ts, "content": content})
    return out


def _detect_platform(text: str) -> str:
    qq_hits = len(QQ_HEAD_RE.findall(text))
    wc_hits = len(WECHAT_HEAD_RE.findall(text))
    if qq_hits >= 2 and qq_hits >= wc_hits:
        return "qq"
    if wc_hits >= 2:
        return "wechat"
    return "generic"


def _import_text(text: str) -> ImportResult:
    notes: list[str] = []
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")

    # If it looks like HTML (e.g. .mht / WechatExporter), strip tags first
    if "<html" in cleaned[:4096].lower() or "<body" in cleaned[:4096].lower():
        cleaned = _html_to_text(cleaned)
        notes.append("strip_html")

    platform = _detect_platform(cleaned)
    if platform == "qq":
        msgs = parse_qq_text(cleaned)
        normalized = messages_to_normalized_text(msgs)
        speakers = sorted({m.speaker for m in msgs if m.speaker})
        return ImportResult("qq", len(msgs), speakers, normalized, notes)
    if platform == "wechat":
        msgs = parse_wechat_text(cleaned)
        normalized = messages_to_normalized_text(msgs)
        speakers = sorted({m.speaker for m in msgs if m.speaker})
        return ImportResult("wechat", len(msgs), speakers, normalized, notes)
    notes.append("no_pattern_matched_kept_raw")
    return ImportResult("generic", 0, [], cleaned.strip(), notes)


# ─────────────── ChatLab format (https://chatlab — v0.0.2) ───────────────

# Drop financial / call / system / recall / unknown — these add noise without
# preserving dialog turns. Everything else (TEXT, IMAGE, VOICE, VIDEO, FILE,
# EMOJI, LINK, LOCATION, SHARE, REPLY, FORWARD) is kept as long as `content`
# is a non-empty string — placeholders like "[图片]" / "[语音]" preserve turn
# structure for the training corpus.
_CHATLAB_SKIP_TYPES = {20, 21, 22, 23, 27, 80, 81, 99}


def _format_unix_ts(ts) -> str:
    if not isinstance(ts, (int, float)) or ts <= 0:
        return ""
    try:
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
    except (OverflowError, OSError, ValueError):
        return ""


def _chatlab_speaker(msg: dict, owner_id: str | None) -> str:
    sender = (msg.get("sender") or "").strip()
    if owner_id and sender == owner_id:
        return "我"
    name = (msg.get("groupNickname") or msg.get("accountName") or sender or "?").strip()
    return name or "?"


def _chatlab_normalize(
    meta: dict,
    members: list,
    messages: list,
    *,
    note: str,
) -> ImportResult:
    owner_id = (meta.get("ownerId") or "").strip() or None

    # Private-chat fallback: if no explicit ownerId, treat the member literally
    # named "我" as self (common when users export their own private chats).
    if not owner_id and meta.get("type") == "private":
        for m in members:
            if isinstance(m, dict) and (m.get("accountName") or "").strip() == "我":
                owner_id = (m.get("platformId") or "").strip() or None
                break

    # Index platformMessageId → speaker so replies can carry "(回复 @xx)" prefix.
    id_to_speaker: dict[str, str] = {}
    for m in messages:
        if not isinstance(m, dict):
            continue
        pid = m.get("platformMessageId")
        if pid:
            id_to_speaker[str(pid)] = _chatlab_speaker(m, owner_id)

    body_lines: list[str] = []
    speaker_set: set[str] = set()
    kept = 0
    for m in messages:
        if not isinstance(m, dict):
            continue
        msg_type = m.get("type")
        if isinstance(msg_type, int) and msg_type in _CHATLAB_SKIP_TYPES:
            continue
        content = m.get("content")
        if not isinstance(content, str):
            continue
        content = content.strip()
        if not content:
            continue
        speaker = _chatlab_speaker(m, owner_id)
        speaker_set.add(speaker)

        reply_to = m.get("replyToMessageId")
        if reply_to is not None:
            target = id_to_speaker.get(str(reply_to))
            if target:
                content = f"(回复 @{target}) {content}"

        ts = _format_unix_ts(m.get("timestamp"))
        header = f"{speaker} {ts}".strip()
        body_lines.append(header)
        body_lines.append(content)
        body_lines.append("")
        kept += 1

    raw_platform = (meta.get("platform") or "").strip().lower()
    platform = raw_platform if raw_platform in {"wechat", "qq"} else "generic"

    return ImportResult(
        platform=platform,
        message_count=kept,
        speakers=sorted(speaker_set),
        normalized_text="\n".join(body_lines).strip(),
        notes=[note],
    )


def _import_chatlab_json(text: str) -> ImportResult | None:
    try:
        obj = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return None
    if not isinstance(obj, dict) or "chatlab" not in obj:
        return None
    meta = obj.get("meta") if isinstance(obj.get("meta"), dict) else {}
    members = obj.get("members") if isinstance(obj.get("members"), list) else []
    messages = obj.get("messages") if isinstance(obj.get("messages"), list) else []
    return _chatlab_normalize(meta, members, messages, note="chatlab_json")


def _import_chatlab_jsonl(text: str) -> ImportResult | None:
    meta: dict = {}
    members: list = []
    messages: list = []
    saw_header = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            row = json.loads(line)
        except (json.JSONDecodeError, ValueError):
            continue
        if not isinstance(row, dict):
            continue
        rt = row.get("_type")
        if rt == "header":
            saw_header = True
            if isinstance(row.get("meta"), dict):
                meta = row["meta"]
        elif rt == "member":
            members.append(row)
        elif rt == "message":
            messages.append(row)
    if not saw_header and not messages:
        return None
    return _chatlab_normalize(meta, members, messages, note="chatlab_jsonl")


def _import_csv(text: str) -> ImportResult | None:
    rows = _parse_memotrace_csv(text)
    if not rows:
        return None
    speakers = sorted({r["speaker"] for r in rows if r.get("speaker")})
    body_lines: list[str] = []
    for r in rows:
        header = f"{r['speaker']} {r['timestamp']}".strip()
        body_lines.append(header)
        body_lines.append(r["content"])
        body_lines.append("")
    return ImportResult(
        platform="wechat",
        message_count=len(rows),
        speakers=speakers,
        normalized_text="\n".join(body_lines).strip(),
        notes=["memotrace_csv"],
    )


def _import_zip(data: bytes) -> ImportResult:
    """Walk a zip and concatenate any TXT/HTML/CSV chat files inside."""
    notes = ["zip"]
    aggregated_text_parts: list[str] = []
    total_messages = 0
    speaker_set: set[str] = set()
    platform_votes: dict[str, int] = {}

    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename
            ext = Path(name).suffix.lower()
            if ext not in {".txt", ".html", ".htm", ".mht", ".csv", ".json", ".jsonl"}:
                continue
            try:
                with zf.open(info) as fp:
                    payload = fp.read()
            except Exception:
                continue
            inner_text = _decode_bytes(payload)
            if ext == ".csv":
                csv_res = _import_csv(inner_text)
                if csv_res:
                    aggregated_text_parts.append(f"### {name}\n\n{csv_res.normalized_text}")
                    total_messages += csv_res.message_count
                    speaker_set.update(csv_res.speakers)
                    platform_votes[csv_res.platform] = platform_votes.get(csv_res.platform, 0) + csv_res.message_count
                    continue
            if ext == ".json":
                cl = _import_chatlab_json(inner_text)
                if cl:
                    aggregated_text_parts.append(f"### {name}\n\n{cl.normalized_text}")
                    total_messages += cl.message_count
                    speaker_set.update(cl.speakers)
                    platform_votes[cl.platform] = platform_votes.get(cl.platform, 0) + cl.message_count
                    continue
            if ext == ".jsonl":
                cl = _import_chatlab_jsonl(inner_text)
                if cl:
                    aggregated_text_parts.append(f"### {name}\n\n{cl.normalized_text}")
                    total_messages += cl.message_count
                    speaker_set.update(cl.speakers)
                    platform_votes[cl.platform] = platform_votes.get(cl.platform, 0) + cl.message_count
                    continue
                continue  # .jsonl shouldn't fall through to text parser — would mangle
            res = _import_text(inner_text)
            if not res.normalized_text.strip():
                continue
            aggregated_text_parts.append(f"### {name}\n\n{res.normalized_text}")
            total_messages += res.message_count
            speaker_set.update(res.speakers)
            platform_votes[res.platform] = platform_votes.get(res.platform, 0) + (res.message_count or 1)

    platform = "generic"
    if platform_votes:
        platform = max(platform_votes.items(), key=lambda x: x[1])[0]
    if not aggregated_text_parts:
        notes.append("zip_empty_or_unsupported")
    return ImportResult(
        platform=platform,
        message_count=total_messages,
        speakers=sorted(speaker_set),
        normalized_text="\n\n".join(aggregated_text_parts).strip(),
        notes=notes,
    )


def import_chat_export(filename: str | None, content_type: str | None, data: bytes) -> ImportResult:
    """Top-level entry point: figure out what we're dealing with and parse it."""
    name = (filename or "").lower()
    ext = Path(name).suffix.lower() if name else ""

    if ext == ".zip" or (content_type and "zip" in content_type):
        return _import_zip(data)

    text = _decode_bytes(data)

    if ext == ".jsonl":
        cl = _import_chatlab_jsonl(text)
        if cl:
            return cl

    if ext == ".json" or (content_type and "json" in content_type and ext != ".jsonl"):
        cl = _import_chatlab_json(text)
        if cl:
            return cl
        # second chance: maybe it's actually JSONL despite the .json name
        cl = _import_chatlab_jsonl(text)
        if cl:
            return cl

    # No extension hint? Sniff the head — accept both inline ChatLab and JSONL.
    if not ext:
        head = text.lstrip()[:512]
        if head.startswith("{") and '"chatlab"' in text[:2048]:
            cl = _import_chatlab_json(text)
            if cl:
                return cl
        if head.startswith('{"_type"'):
            cl = _import_chatlab_jsonl(text)
            if cl:
                return cl

    if ext == ".csv" or (content_type and "csv" in content_type):
        csv_res = _import_csv(text)
        if csv_res:
            return csv_res
        # fall through to text parsing if csv format didn't match

    return _import_text(text)


def to_dict(result: ImportResult) -> dict:
    d = asdict(result)
    # don't serialize the (potentially very large) text into metadata
    d.pop("normalized_text", None)
    return d


# ─────────────── Sticker extraction from chat-export ZIPs ───────────────

_IMG_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
_STICKER_MAX_BYTES = 2 * 1024 * 1024  # exclude full-resolution photos
_STICKER_MIN_BYTES = 1 * 1024  # excludes tiny corrupt thumbs


def extract_sticker_candidates_from_zip(data: bytes) -> list[tuple[str, bytes, str]]:
    """Pull image files out of a chat-export ZIP that are *plausibly stickers*
    (small, common sticker formats). Returns list of (filename, bytes, mime).

    Heuristic-only: the user's character page lets them delete anything that
    isn't actually a sticker (stickers are individually editable / removable)."""
    out: list[tuple[str, bytes, str]] = []
    seen_hash: set[str] = set()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                ext = Path(info.filename).suffix.lower()
                if ext not in _IMG_EXTS:
                    continue
                if info.file_size > _STICKER_MAX_BYTES or info.file_size < _STICKER_MIN_BYTES:
                    continue
                try:
                    with zf.open(info) as fp:
                        payload = fp.read()
                except Exception:
                    continue
                import hashlib

                h = hashlib.sha256(payload).hexdigest()
                if h in seen_hash:
                    continue
                seen_hash.add(h)
                mime = {
                    ".png": "image/png",
                    ".jpg": "image/jpeg",
                    ".jpeg": "image/jpeg",
                    ".webp": "image/webp",
                    ".gif": "image/gif",
                }[ext]
                out.append((Path(info.filename).name, payload, mime))
    except zipfile.BadZipFile:
        return []
    return out
