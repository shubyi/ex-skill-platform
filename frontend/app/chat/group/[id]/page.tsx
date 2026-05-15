"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { AuthGuard } from "@/components/auth-guard";
import { TopBar } from "@/components/topbar";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { apiFetch, ASSET_BASE, resolveAssetUrl } from "@/lib/api";
import {
  ChatSticker,
  GroupParticipant,
  streamGroupChat,
  useConversationMessages,
  useGroupParticipants,
} from "@/lib/queries";

const STICKER_TAG_RE = /\[贴[:：]\s*([^\]]{1,32}?)\s*\]/g;

interface Bubble {
  text: string;
  stickers?: ChatSticker[];
}

interface SpeakerSegment {
  // Each contiguous group of bubbles spoken by the same character. The
  // user's own messages are also represented as a SpeakerSegment with role="user".
  role: "user" | "assistant";
  character_id?: string;
  display_name?: string;
  avatar_url?: string | null;
  message_id?: string;
  // Full content received so far (becomes split into bubbles by \n\n+).
  raw: string;
  stickers?: ChatSticker[];
  streaming?: boolean;
  revealedBubbles?: number;
}

function MessageBubble({ text, stickers }: { text: string; stickers?: ChatSticker[] }) {
  const map = new Map<string, ChatSticker>();
  for (const s of stickers || []) map.set(s.short_name, s);
  type Seg = { kind: "text"; value: string } | { kind: "sticker"; sticker: ChatSticker };
  const segments: Seg[] = [];
  if (map.size === 0) {
    segments.push({ kind: "text", value: text });
  } else {
    let last = 0;
    for (const m of text.matchAll(STICKER_TAG_RE)) {
      const idx = m.index ?? 0;
      const name = m[1].trim();
      const sticker = map.get(name);
      if (!sticker) continue;
      if (idx > last) segments.push({ kind: "text", value: text.slice(last, idx) });
      segments.push({ kind: "sticker", sticker });
      last = idx + m[0].length;
    }
    if (last < text.length) segments.push({ kind: "text", value: text.slice(last) });
    if (segments.length === 0) segments.push({ kind: "text", value: text });
  }
  return (
    <div className="space-y-1.5">
      {segments.map((seg, i) => {
        if (seg.kind === "sticker") {
          const url = seg.sticker.url.startsWith("http")
            ? seg.sticker.url
            : `${ASSET_BASE || ""}${seg.sticker.url}`;
          return (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              key={i}
              src={url}
              alt={seg.sticker.short_name}
              title={seg.sticker.caption || seg.sticker.short_name}
              className="block max-h-32 max-w-[140px] rounded-lg border border-border/40 bg-white object-contain shadow-sm"
            />
          );
        }
        const t = seg.value.replace(/^\n+|\n+$/g, "");
        if (!t) return null;
        return (
          <p key={i} className="whitespace-pre-wrap">
            {t}
          </p>
        );
      })}
    </div>
  );
}

function Avatar({
  url,
  fallback,
}: {
  url?: string | null;
  fallback?: string;
}) {
  const resolved = url ? resolveAssetUrl(url) || url : null;
  return (
    <span className="flex h-9 w-9 shrink-0 items-center justify-center overflow-hidden rounded-2xl bg-gradient-to-br from-rose-300 to-amber-300 text-sm font-semibold text-white ring-2 ring-rose-200">
      {resolved ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={resolved} alt={fallback || ""} className="h-full w-full object-cover" />
      ) : (
        (fallback || "?").slice(0, 1)
      )}
    </span>
  );
}

export default function GroupChatPage({ params }: { params: { id: string } }) {
  const conversationId = params.id;
  const router = useRouter();
  const qc = useQueryClient();
  const participants = useGroupParticipants(conversationId);
  const history = useConversationMessages(conversationId);

  const [segments, setSegments] = useState<SpeakerSegment[]>([]);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  // Hydrate from server history
  useEffect(() => {
    if (!history.data) return;
    const partMap = new Map<string, GroupParticipant>();
    for (const p of participants.data || []) partMap.set(p.character_id, p);
    const next: SpeakerSegment[] = history.data.map((m: any) => {
      if (m.role === "user") {
        return { role: "user", raw: m.content || "" };
      }
      const cid = m.character_id;
      const p = cid ? partMap.get(cid) : undefined;
      const stickers = ((m.metadata?.stickers || m.meta?.stickers) as ChatSticker[] | undefined) || [];
      return {
        role: "assistant",
        character_id: cid,
        display_name: p?.display_name,
        avatar_url: p?.avatar_url,
        message_id: m.id,
        raw: m.content || "",
        stickers,
      };
    });
    setSegments(next);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [history.data, participants.data]);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [segments]);

  const send = async () => {
    const body = text.trim();
    if (!body || sending) return;
    setText("");
    setErr(null);
    setSending(true);
    abortRef.current?.abort();
    const ac = new AbortController();
    abortRef.current = ac;

    setSegments((prev) => [...prev, { role: "user", raw: body }]);

    // Track each speaker's accumulated streamed content locally — relying on
    // the setSegments updater side effects to compute parts is unsafe under
    // React 18 concurrent rendering, since the updater can be deferred and
    // the schedule loop would see the wrong content (or run twice in strict
    // mode, scheduling duplicate setTimeouts).
    let currentSpeakerRaw = "";

    try {
      await streamGroupChat(
        conversationId,
        { content: body },
        {
          onSpeaker: (s) => {
            currentSpeakerRaw = "";
            setSegments((prev) => [
              ...prev,
              {
                role: "assistant",
                character_id: s.character_id,
                display_name: s.display_name,
                avatar_url: s.avatar_url,
                raw: "",
                streaming: true,
              },
            ]);
          },
          onDelta: (chunk) => {
            currentSpeakerRaw += chunk;
            setSegments((prev) => {
              if (prev.length === 0) return prev;
              const last = prev[prev.length - 1];
              if (last.role !== "assistant") return prev;
              return [...prev.slice(0, -1), { ...last, raw: (last.raw || "") + chunk }];
            });
          },
          onBubbleDone: (b) => {
            const parts = currentSpeakerRaw
              .split(/\n{2,}/)
              .map((p) => p.trim())
              .filter(Boolean);
            const isMulti = parts.length > 1;
            setSegments((prev) => {
              if (prev.length === 0) return prev;
              const last = prev[prev.length - 1];
              if (last.role !== "assistant" || last.character_id !== b.character_id) return prev;
              const updated: SpeakerSegment = {
                ...last,
                streaming: false,
                message_id: b.message_id,
                stickers: b.stickers || [],
                revealedBubbles: isMulti ? 1 : undefined,
              };
              return [...prev.slice(0, -1), updated];
            });
            // Schedule staggered reveal for the rest, outside the updater so
            // we don't schedule duplicate setTimeouts under strict mode.
            if (isMulti && b.message_id) {
              let cum = 0;
              for (let bi = 1; bi < parts.length; bi++) {
                const prevLen = [...parts[bi - 1]].length;
                const delay = Math.min(
                  2000,
                  Math.max(600, prevLen * 60) + 400 + Math.random() * 1100,
                );
                cum += delay;
                setTimeout(() => {
                  setSegments((cur) =>
                    cur.map((seg) =>
                      seg.message_id === b.message_id
                        ? { ...seg, revealedBubbles: bi + 1 }
                        : seg,
                    ),
                  );
                }, cum);
              }
            }
          },
          onDone: () => {
            qc.invalidateQueries({ queryKey: ["conversation-messages", conversationId] });
          },
          onError: (e) => setErr(e.message),
        },
        ac.signal,
      );
    } finally {
      setSending(false);
    }
  };

  const me = "我";

  return (
    <AuthGuard>
      <div className="flex min-h-screen flex-col bg-gradient-to-br from-pink-50 via-orange-50 to-rose-50">
        <TopBar />
        <header className="border-b border-border/40 bg-white/60 backdrop-blur">
          <div className="mx-auto flex max-w-3xl items-center justify-between px-6 py-3">
            <div className="flex items-center gap-3">
              <button
                onClick={() => router.push("/dashboard")}
                className="text-sm text-muted-foreground hover:text-foreground"
              >
                ←
              </button>
              <div>
                <p className="text-sm font-medium">群聊</p>
                <p className="flex items-center gap-1 text-xs text-muted-foreground">
                  {(participants.data || []).map((p, i) => (
                    <span key={p.character_id}>
                      {i > 0 && <span className="mx-1">·</span>}
                      {p.display_name}
                    </span>
                  ))}
                </p>
              </div>
            </div>
          </div>
        </header>

        <main
          ref={scrollRef}
          className="mx-auto w-full max-w-3xl flex-1 overflow-y-auto px-6 py-6"
        >
          {segments.length === 0 && (
            <p className="text-center text-sm text-muted-foreground">
              发条消息开启群聊。可以 @ 某人定向喊话，不 @ 时由群里最有反应的角色自然回应。
            </p>
          )}

          <div className="space-y-4">
            {segments.map((seg, idx) => {
              const isUser = seg.role === "user";
              const all = seg.raw.split(/\n{2,}/).map((p) => p.trim()).filter(Boolean);
              const showCount =
                seg.revealedBubbles && seg.revealedBubbles < all.length
                  ? seg.revealedBubbles
                  : all.length || 1;
              const visible = all.length > 0 ? all.slice(0, showCount) : [seg.raw];
              const stillTyping = !isUser && !seg.streaming && showCount < all.length;
              return (
                <div
                  key={idx}
                  className={`flex items-start gap-2 ${isUser ? "flex-row-reverse" : "flex-row"}`}
                >
                  <Avatar
                    url={isUser ? null : seg.avatar_url}
                    fallback={isUser ? me : seg.display_name}
                  />
                  <div
                    className={`max-w-[78%] flex flex-col gap-1 ${
                      isUser ? "items-end" : "items-start"
                    }`}
                  >
                    {!isUser && seg.display_name && (
                      <span className="px-1 text-xs text-muted-foreground">
                        {seg.display_name}
                      </span>
                    )}
                    {visible.map((part, bi) => (
                      <div
                        key={bi}
                        className={
                          isUser
                            ? "rounded-2xl bg-accent px-3 py-2 text-sm text-white"
                            : "rounded-2xl bg-muted px-3 py-2 text-sm"
                        }
                      >
                        <MessageBubble
                          text={part}
                          stickers={isUser ? undefined : seg.stickers}
                        />
                        {seg.streaming && bi === visible.length - 1 && (
                          <span className="ml-0.5 inline-block h-3 w-1.5 animate-pulse rounded-sm bg-current align-middle opacity-60" />
                        )}
                      </div>
                    ))}
                    {stillTyping && (
                      <div className="rounded-2xl bg-muted px-3 py-2 text-sm">
                        <span className="inline-flex items-center gap-1 text-muted-foreground">
                          <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-current [animation-delay:-0.3s]" />
                          <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-current [animation-delay:-0.15s]" />
                          <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-current" />
                        </span>
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
          </div>

          {err && (
            <p className="mt-3 rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-600">{err}</p>
          )}
        </main>

        <footer className="border-t border-border/40 bg-white/70 backdrop-blur">
          <div className="mx-auto flex max-w-3xl gap-2 px-6 py-4">
            <Textarea
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="@葡萄 也可以直接喊她…"
              rows={2}
              className="flex-1"
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  send();
                }
              }}
            />
            <Button onClick={send} disabled={sending || !text.trim()}>
              {sending ? "…" : "发送"}
            </Button>
          </div>
        </footer>
      </div>
    </AuthGuard>
  );
}
