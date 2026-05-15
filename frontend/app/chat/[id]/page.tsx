"use client";

import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { AuthGuard } from "@/components/auth-guard";
import { TopBar } from "@/components/topbar";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Textarea } from "@/components/ui/input";
import { EvidencePanel } from "@/components/evidence-panel";
import { apiFetch, ASSET_BASE, resolveAssetUrl } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import {
  ChatAttachment,
  ChatSticker,
  streamChat,
  uploadChatFile,
  useCharacter,
  useConversationMessages,
  useConversations,
  useCreateCorrection,
  useDeleteConversation,
  useUpdateConversation,
} from "@/lib/queries";

interface Turn {
  role: "user" | "assistant";
  content: string;
  evidence?: any[];
  message_id?: string;
  streaming?: boolean;
  attachments?: ChatAttachment[];
  stickers?: ChatSticker[];
  /** Number of "\n\n"-separated bubbles to currently render. undefined ⇒
   *  show all (used for single-bubble messages and hydrated history). When
   *  the assistant emits multi-bubble output, we reveal them one at a time
   *  with realistic typing delays — this field tracks how many are visible. */
  revealedBubbles?: number;
}

const STICKER_TAG_RE = /\[贴[:：]\s*([^\]]{1,32}?)\s*\]/g;

function MessageBody({
  content,
  stickers,
  streaming,
}: {
  content: string;
  stickers?: ChatSticker[];
  streaming?: boolean;
}) {
  const map = new Map<string, ChatSticker>();
  for (const s of stickers || []) map.set(s.short_name, s);

  type Seg = { kind: "text"; value: string } | { kind: "sticker"; sticker: ChatSticker };
  const segments: Seg[] = [];
  if (streaming || map.size === 0) {
    segments.push({ kind: "text", value: content });
  } else {
    let last = 0;
    for (const m of content.matchAll(STICKER_TAG_RE)) {
      const idx = m.index ?? 0;
      const name = m[1].trim();
      const sticker = map.get(name);
      if (!sticker) continue;
      if (idx > last) segments.push({ kind: "text", value: content.slice(last, idx) });
      segments.push({ kind: "sticker", sticker });
      last = idx + m[0].length;
    }
    if (last < content.length) segments.push({ kind: "text", value: content.slice(last) });
    if (segments.length === 0) segments.push({ kind: "text", value: content });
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
        const text = seg.value.replace(/^\n+|\n+$/g, "");
        if (!text) return null;
        return (
          <p key={i} className="whitespace-pre-wrap">
            {text}
            {streaming && i === segments.length - 1 && (
              <span className="ml-0.5 inline-block h-3 w-1.5 animate-pulse rounded-sm bg-current align-middle opacity-60" />
            )}
          </p>
        );
      })}
    </div>
  );
}

const KIND_ICON: Record<string, string> = {
  image: "🖼",
  file: "📎",
  voice: "🎤",
  video: "🎬",
};

function fmtSize(n?: number): string {
  if (!n) return "";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

function TTSButton({ messageId }: { messageId: string }) {
  const [state, setState] = useState<"idle" | "loading" | "ready" | "playing" | "error">("idle");
  const [url, setUrl] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  const ensureAudio = () => {
    if (!audioRef.current) {
      audioRef.current = new Audio();
      audioRef.current.onended = () => setState("ready");
      audioRef.current.onerror = () => {
        setErr("播放失败");
        setState("error");
      };
    }
    return audioRef.current;
  };

  const onClick = async () => {
    if (state === "playing") {
      audioRef.current?.pause();
      setState("ready");
      return;
    }
    if (state === "ready" && url) {
      const a = ensureAudio();
      a.src = url;
      a.play().catch(() => {});
      setState("playing");
      return;
    }
    setErr(null);
    setState("loading");
    try {
      const res = await apiFetch<{ url: string }>(`/chat/messages/${messageId}/tts`, {
        method: "POST",
        body: {},
      });
      const fullUrl = res.url.startsWith("http") ? res.url : `${ASSET_BASE || ""}${res.url}`;
      setUrl(fullUrl);
      const a = ensureAudio();
      a.src = fullUrl;
      a.play().catch(() => {});
      setState("playing");
    } catch (e: any) {
      setErr(e?.message || "合成失败");
      setState("error");
    }
  };

  const label =
    state === "loading" ? "合成中…" : state === "playing" ? "⏸ 停止" : state === "error" ? "重试 🔊" : "🔊 朗读";

  return (
    <button
      onClick={onClick}
      title={err || "用角色音色朗读这条回复"}
      className={`text-muted-foreground hover:text-foreground ${state === "error" ? "text-rose-500" : ""}`}
    >
      {label}
    </button>
  );
}

function AttachmentChips({
  items,
  onRemove,
  inMessage,
}: {
  items: ChatAttachment[];
  onRemove?: (idx: number) => void;
  inMessage?: boolean;
}) {
  if (!items.length) return null;
  return (
    <div className={`flex flex-wrap gap-2 ${inMessage ? "" : "px-1"}`}>
      {items.map((a, i) => {
        const url = resolveAssetUrl(a.url) || a.url;
        if (a.kind === "image") {
          return (
            <div key={i} className="group relative h-20 w-20 overflow-hidden rounded-lg border border-border/60 bg-white shadow-sm">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={url} alt={a.name || "image"} className="h-full w-full object-cover" />
              {onRemove && (
                <button
                  onClick={() => onRemove(i)}
                  className="absolute right-0.5 top-0.5 rounded-full bg-black/60 px-1.5 py-0.5 text-[10px] text-white opacity-0 transition group-hover:opacity-100"
                >
                  ✕
                </button>
              )}
            </div>
          );
        }
        return (
          <div
            key={i}
            className="group flex max-w-[180px] items-center gap-1.5 rounded-full border border-border/60 bg-white/80 px-2.5 py-1 text-xs shadow-sm"
          >
            <span>{KIND_ICON[a.kind] || "📦"}</span>
            <a
              href={url}
              target="_blank"
              rel="noreferrer"
              className="min-w-0 truncate text-foreground/90 hover:text-rose-600"
              title={a.name || ""}
            >
              {a.name || "attachment"}
            </a>
            {a.size != null && (
              <span className="shrink-0 text-[10px] text-muted-foreground">{fmtSize(a.size)}</span>
            )}
            {onRemove && (
              <button
                onClick={() => onRemove(i)}
                className="rounded-full px-1 text-muted-foreground hover:bg-rose-50 hover:text-rose-600"
              >
                ✕
              </button>
            )}
          </div>
        );
      })}
    </div>
  );
}

function Avatar({ url, fallback, ring }: { url: string | null; fallback: string; ring: string }) {
  if (url) {
    // eslint-disable-next-line @next/next/no-img-element
    return (
      <img
        src={url}
        alt={fallback}
        className={`h-8 w-8 shrink-0 rounded-full object-cover shadow-sm ring-2 ${ring}`}
      />
    );
  }
  return (
    <div
      className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-xs font-semibold text-white shadow-sm ring-2 ${ring} bg-gradient-to-br from-rose-400 to-orange-300`}
    >
      {fallback?.[0]?.toUpperCase() || "·"}
    </div>
  );
}

export default function ChatPage({ params }: { params: { id: string } }) {
  const { id } = params;
  const character = useCharacter(id);
  const correct = useCreateCorrection(id);
  const user = useAuth((s) => s.user);
  const qc = useQueryClient();

  const [convFilter, setConvFilter] = useState<"active" | "archived">("active");
  const conversations = useConversations(id, convFilter);
  const updateConv = useUpdateConversation();
  const deleteConv = useDeleteConversation();
  const [conversationId, setConversationId] = useState<string | undefined>();
  const messagesQuery = useConversationMessages(conversationId);

  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [activeEvidence, setActiveEvidence] = useState<any[] | undefined>();
  const [correctionFor, setCorrectionFor] = useState<Turn | null>(null);
  const [correctionText, setCorrectionText] = useState("");
  const [sending, setSending] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [pending, setPending] = useState<ChatAttachment[]>([]);
  const [uploading, setUploading] = useState(0);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [dragOver, setDragOver] = useState(false);

  // Idle-nudge timer: when the user goes silent for ~8 min after their last
  // message, ping the backend to let the character send an unprompted "where
  // did you go?" reply (real-chat feel — see chat_service.generate_idle_nudge).
  // Only fires once per idle window; backend skips if last msg isn't from user.
  const idleTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const turnsSig = (() => {
    if (turns.length === 0) return "empty";
    const last = turns[turns.length - 1];
    return `${turns.length}:${last.role}:${last.streaming ? "s" : "d"}`;
  })();
  useEffect(() => {
    if (idleTimerRef.current) clearTimeout(idleTimerRef.current);
    if (!conversationId || turns.length === 0) return;
    const last = turns[turns.length - 1];
    if (last.streaming) return;
    // We want the AI to react when *user* fell silent — so schedule whenever
    // the last activity in the chat is the user's own message. Backend
    // re-validates this and won't double-nudge.
    if (last.role !== "user") return;
    const NUDGE_DELAY_MS = 8 * 60 * 1000;
    idleTimerRef.current = setTimeout(async () => {
      if (!conversationId) return;
      if (typeof document !== "undefined" && document.hidden) return;
      try {
        const r = await apiFetch<{
          nudged: boolean;
          message_id?: string;
          content?: string;
          stickers?: ChatSticker[];
        }>(`/chat/conversations/${conversationId}/idle-nudge`, { method: "POST" });
        if (!r.nudged || !r.content || !r.message_id) return;
        const parts = r.content.split(/\n{2,}/).map((p) => p.trim()).filter(Boolean);
        const isMulti = parts.length > 1;
        setTurns((prev) => [
          ...prev,
          {
            role: "assistant",
            content: r.content!,
            message_id: r.message_id,
            stickers: r.stickers || [],
            revealedBubbles: isMulti ? 1 : undefined,
          },
        ]);
        if (isMulti && r.message_id) {
          let cum = 0;
          for (let bi = 1; bi < parts.length; bi++) {
            const prevLen = [...parts[bi - 1]].length;
            const delay = Math.min(
              2000,
              Math.max(600, prevLen * 60) + 400 + Math.random() * 1100,
            );
            cum += delay;
            setTimeout(() => {
              setTurns((cur) =>
                cur.map((tt) =>
                  tt.message_id === r.message_id
                    ? { ...tt, revealedBubbles: bi + 1 }
                    : tt,
                ),
              );
            }, cum);
          }
        }
        qc.invalidateQueries({ queryKey: ["conversation-messages", conversationId] });
      } catch {
        // best-effort; silent failure is fine for an unprompted nudge
      }
    }, NUDGE_DELAY_MS);
    return () => {
      if (idleTimerRef.current) clearTimeout(idleTimerRef.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [turnsSig, conversationId]);

  const handleFiles = async (files: FileList | File[]) => {
    const arr = Array.from(files).slice(0, 5);
    if (!arr.length) return;
    setUploadError(null);
    setUploading((n) => n + arr.length);
    try {
      const results = await Promise.allSettled(arr.map((f) => uploadChatFile(f)));
      const okItems: ChatAttachment[] = [];
      const errs: string[] = [];
      for (const r of results) {
        if (r.status === "fulfilled") okItems.push(r.value);
        else errs.push((r.reason as any)?.message || "上传失败");
      }
      if (okItems.length) setPending((p) => [...p, ...okItems]);
      if (errs.length) setUploadError(errs.join(" / "));
    } finally {
      setUploading((n) => Math.max(0, n - arr.length));
    }
  };

  const onPaste = (e: React.ClipboardEvent) => {
    const files = Array.from(e.clipboardData.files);
    if (files.length) {
      e.preventDefault();
      handleFiles(files);
    }
  };

  const onDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragOver(false);
    if (e.dataTransfer.files.length) handleFiles(e.dataTransfer.files);
  };

  // Auto-pick the most recent conversation when the list loads.
  useEffect(() => {
    if (conversationId) return;
    const list = conversations.data;
    if (list && list.length > 0) {
      setConversationId(list[0].id);
    }
  }, [conversations.data, conversationId]);

  // Track which conversation id we last hydrated from the server, so that
  // subsequent refetches (after we send a message) don't overwrite the
  // optimistic `turns` we just streamed in.
  const hydratedForRef = useRef<string | undefined>(undefined);

  useEffect(() => {
    const msgs = messagesQuery.data;
    if (!msgs) return;
    if (hydratedForRef.current === conversationId) return;
    if (sending) return;
    const next: Turn[] = msgs
      .filter((m) => m.role === "user" || m.role === "assistant")
      .map((m: any) => ({
        role: m.role as "user" | "assistant",
        content: m.content,
        evidence: (m.retrieval_context as any)?.evidence || [],
        message_id: m.id,
        attachments: m.attachments || [],
        stickers: m.stickers || [],
      }));
    setTurns(next);
    const lastAssistant = [...next].reverse().find((t) => t.role === "assistant");
    if (lastAssistant?.evidence?.length) setActiveEvidence(lastAssistant.evidence);
    hydratedForRef.current = conversationId;
  }, [messagesQuery.data, conversationId, sending]);

  const startNewConversation = () => {
    setConversationId(undefined);
    setTurns([]);
    setActiveEvidence(undefined);
    hydratedForRef.current = undefined;
  };

  const characterAvatar = resolveAssetUrl(character.data?.avatar_url || null);
  const userAvatar = resolveAssetUrl(user?.avatar_url || null);
  const characterName = character.data?.display_name || "角色";
  const userName = user?.display_name || user?.email || "你";

  const send = async () => {
    if (sending) return;
    const content = text.trim();
    if (!content && pending.length === 0) return;
    const attachments = pending;
    setText("");
    setPending([]);
    setSending(true);

    setTurns((t) => [
      ...t,
      { role: "user", content, attachments },
      { role: "assistant", content: "", streaming: true },
    ]);

    const controller = new AbortController();
    abortRef.current = controller;

    // Track the assistant's accumulated streamed content locally — relying on
    // setTurns updater side effects to populate `parts` is unsafe under React
    // 18 concurrent rendering, where the updater can run after the surrounding
    // synchronous code (so the schedule loop would see parts=[] and skip).
    let assistantContent = "";

    try {
      await streamChat(
        id,
        { content, conversation_id: conversationId, attachments },
        {
          onMeta: ({ conversation_id, retrieval_context }) => {
            setConversationId(conversation_id);
            const evidence = retrieval_context?.evidence || [];
            setActiveEvidence(evidence);
            setTurns((t) => {
              if (t.length === 0) return t;
              const last = t[t.length - 1];
              if (last.role !== "assistant") return t;
              return [...t.slice(0, -1), { ...last, evidence }];
            });
          },
          onDelta: (chunk) => {
            assistantContent += chunk;
            setTurns((t) => {
              if (t.length === 0) return t;
              const last = t[t.length - 1];
              if (last.role !== "assistant") return t;
              return [
                ...t.slice(0, -1),
                { ...last, content: (last.content || "") + chunk },
              ];
            });
          },
          onDone: ({ message_id, conversation_id, stickers }) => {
            // Use the message_id as a stable key — index might shift if user
            // sends another message during the staggered reveal, so we look
            // up the turn by message_id when applying scheduled bumps.
            const parts = assistantContent
              .split(/\n{2,}/)
              .map((p) => p.trim())
              .filter(Boolean);
            const isMulti = parts.length > 1;
            setTurns((t) => {
              if (t.length === 0) return t;
              const last = t[t.length - 1];
              if (last.role !== "assistant") return t;
              return [
                ...t.slice(0, -1),
                {
                  ...last,
                  streaming: false,
                  message_id,
                  stickers: stickers || [],
                  revealedBubbles: isMulti ? 1 : undefined,
                },
              ];
            });
            // Schedule remaining bubbles with realistic typing delays:
            // length-proportional (60ms/char) + 400-1500ms random jitter,
            // capped at 2s so the "typing" bubble never feels stuck.
            if (isMulti && message_id) {
              let cum = 0;
              for (let bi = 1; bi < parts.length; bi++) {
                const prevLen = [...parts[bi - 1]].length;
                const delay = Math.min(
                  2000,
                  Math.max(600, prevLen * 60) + 400 + Math.random() * 1100,
                );
                cum += delay;
                setTimeout(() => {
                  setTurns((cur) =>
                    cur.map((tt) =>
                      tt.message_id === message_id
                        ? { ...tt, revealedBubbles: bi + 1 }
                        : tt,
                    ),
                  );
                }, cum);
              }
            }
            // Refresh sidebar list (new conv may have appeared) and the
            // server-side message cache so a refresh shows the same history.
            qc.invalidateQueries({ queryKey: ["conversations", id] });
            if (conversation_id) {
              qc.invalidateQueries({ queryKey: ["conversation-messages", conversation_id] });
            }
          },
          onError: (err) => {
            setTurns((t) => {
              if (t.length === 0) return t;
              const last = t[t.length - 1];
              if (last.role !== "assistant") return t;
              return [
                ...t.slice(0, -1),
                {
                  ...last,
                  streaming: false,
                  content: last.content || `调用失败：${err.message}`,
                },
              ];
            });
          },
        },
        controller.signal,
      );
    } finally {
      setSending(false);
      abortRef.current = null;
    }
  };

  const submitCorrection = async () => {
    if (!correctionFor || !correctionText.trim()) return;
    await correct.mutateAsync({
      user_feedback: correctionText,
      original_assistant_message: correctionFor.content,
      message_id: correctionFor.message_id,
      conversation_id: conversationId,
    });
    setCorrectionFor(null);
    setCorrectionText("");
  };

  return (
    <AuthGuard>
      <TopBar />
      <main className="mx-auto max-w-7xl px-4 py-6">
        <div className="mb-4 flex items-center gap-3">
          <Avatar url={characterAvatar} fallback={characterName} ring="ring-rose-200" />
          <div className="min-w-0 flex-1">
            <h1 className="truncate text-xl font-semibold">{characterName}</h1>
            <p className="truncate text-xs text-muted-foreground">
              {character.data?.relationship_type}
              {messagesQuery.isFetching && " · 加载中…"}
            </p>
          </div>
          <Button variant="outline" size="sm" className="rounded-full" onClick={startNewConversation}>
            + 新对话
          </Button>
        </div>
        <div className="grid gap-4 lg:grid-cols-[1fr_360px]">
          <Card className="flex h-[70vh] flex-col">
            <CardContent className="flex-1 space-y-4 overflow-auto p-4">
              {turns.length === 0 && (
                <p className="text-sm text-muted-foreground">说点什么开始对话…</p>
              )}
              {turns.map((t, idx) => (
                <div
                  key={idx}
                  className={`flex items-start gap-2 ${t.role === "user" ? "flex-row-reverse" : "flex-row"}`}
                >
                  {t.role === "assistant" ? (
                    <Avatar url={characterAvatar} fallback={characterName} ring="ring-rose-200" />
                  ) : (
                    <Avatar url={userAvatar} fallback={userName} ring="ring-orange-200" />
                  )}
                  <div className={`max-w-[78%] ${t.role === "user" ? "items-end" : "items-start"} flex flex-col gap-1`}>
                    {t.attachments && t.attachments.length > 0 && (
                      <AttachmentChips items={t.attachments} inMessage />
                    )}
                    {(t.content || t.streaming) && (
                      // Split assistant replies on blank lines (\n\n+) into
                      // separate bubbles, and stagger their reveal with
                      // realistic typing delays — feels more like real WeChat
                      // (several short messages, each preceded by a "typing"
                      // beat) instead of one wall of text dropped in at once.
                      (() => {
                        const isMulti =
                          t.role === "assistant" &&
                          !t.streaming &&
                          /\n{2,}/.test(t.content);
                        const allParts = isMulti
                          ? t.content.split(/\n{2,}/).map((p) => p.trim()).filter(Boolean)
                          : [t.content];
                        const showCount =
                          t.revealedBubbles && t.revealedBubbles < allParts.length
                            ? t.revealedBubbles
                            : allParts.length;
                        const visibleParts = allParts.slice(0, showCount);
                        const stillTyping =
                          t.role === "assistant" && !t.streaming && showCount < allParts.length;
                        return (
                          <>
                            {visibleParts.map((part, bi) => (
                              <div
                                key={bi}
                                className={
                                  t.role === "user"
                                    ? "rounded-2xl bg-accent px-3 py-2 text-sm text-white"
                                    : "rounded-2xl bg-muted px-3 py-2 text-sm"
                                }
                              >
                                <MessageBody
                                  content={part}
                                  stickers={t.stickers}
                                  streaming={t.streaming && bi === visibleParts.length - 1}
                                />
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
                          </>
                        );
                      })()
                    )}
                    {t.role === "assistant" && !t.streaming && (
                      <div className="mt-1 flex items-center gap-2 text-xs">
                        {t.message_id && <TTSButton messageId={t.message_id} />}
                        <button
                          className="text-muted-foreground hover:text-foreground"
                          onClick={() => setActiveEvidence(t.evidence)}
                        >
                          查看证据
                        </button>
                        <button
                          className="text-muted-foreground hover:text-foreground"
                          onClick={() => {
                            setCorrectionFor(t);
                            setCorrectionText("");
                          }}
                        >
                          ta 不会这样说
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              ))}
            </CardContent>
            <div
              className={`relative border-t border-border p-3 ${dragOver ? "bg-rose-50/60" : ""}`}
              onDragOver={(e) => {
                e.preventDefault();
                if (!dragOver) setDragOver(true);
              }}
              onDragLeave={() => setDragOver(false)}
              onDrop={onDrop}
            >
              {dragOver && (
                <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center rounded-b-md border-2 border-dashed border-rose-300 bg-rose-50/80">
                  <span className="text-sm text-rose-600">松开上传文件 / 图片</span>
                </div>
              )}

              {pending.length > 0 && (
                <div className="mb-2">
                  <AttachmentChips
                    items={pending}
                    onRemove={(idx) => setPending((p) => p.filter((_, i) => i !== idx))}
                  />
                </div>
              )}
              {uploading > 0 && (
                <p className="mb-1 text-[11px] text-muted-foreground">
                  上传中… ({uploading} 个文件)
                </p>
              )}
              {uploadError && (
                <p className="mb-1 rounded-md bg-rose-50 px-2 py-1 text-[11px] text-rose-600">
                  {uploadError}
                </p>
              )}

              <Textarea
                rows={3}
                value={text}
                onChange={(e) => setText(e.target.value)}
                onPaste={onPaste}
                placeholder="按 Cmd/Ctrl + Enter 发送 · 支持粘贴 / 拖拽图片文件"
                onKeyDown={(e) => {
                  if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
                    e.preventDefault();
                    send();
                  }
                }}
              />

              <input
                ref={fileInputRef}
                type="file"
                multiple
                hidden
                onChange={(e) => {
                  if (e.target.files?.length) handleFiles(e.target.files);
                  e.target.value = "";
                }}
              />
              <div className="mt-2 flex items-center justify-between gap-2">
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    onClick={() => fileInputRef.current?.click()}
                    className="rounded-full p-1.5 text-muted-foreground transition hover:bg-rose-50 hover:text-rose-600"
                    title="上传文件 / 图片"
                  >
                    📎
                  </button>
                  <span className="text-[11px] text-muted-foreground">
                    {pending.length > 0 ? `已选 ${pending.length} 个` : "支持图片 / PDF / Office / 音视频，单个 ≤ 25MB"}
                  </span>
                </div>
                <Button
                  onClick={send}
                  disabled={sending || (!text.trim() && pending.length === 0) || uploading > 0}
                >
                  {sending ? "生成中…" : "发送"}
                </Button>
              </div>
            </div>
          </Card>

          <div className="space-y-3">
            <Card>
              <CardHeader className="flex flex-row items-center justify-between gap-2 space-y-0">
                <CardTitle>对话历史</CardTitle>
                <button
                  onClick={startNewConversation}
                  className="text-xs text-rose-500 hover:text-rose-700"
                >
                  + 新对话
                </button>
              </CardHeader>
              <CardContent className="space-y-2">
                <div className="flex gap-1 rounded-full bg-muted/60 p-0.5 text-[11px]">
                  {(["active", "archived"] as const).map((tab) => (
                    <button
                      key={tab}
                      onClick={() => setConvFilter(tab)}
                      className={`flex-1 rounded-full px-2 py-1 transition ${
                        convFilter === tab
                          ? "bg-white text-foreground shadow-sm"
                          : "text-muted-foreground hover:text-foreground"
                      }`}
                    >
                      {tab === "active" ? "进行中" : "已归档"}
                    </button>
                  ))}
                </div>
                <div className="max-h-[220px] space-y-1 overflow-y-auto pr-1">
                  {(conversations.data?.length ?? 0) === 0 && (
                    <p className="px-2 py-3 text-center text-xs text-muted-foreground">
                      {convFilter === "active" ? "还没有对话，先聊一句吧" : "暂无归档对话"}
                    </p>
                  )}
                  {conversations.data?.map((c) => {
                    const active = c.id === conversationId;
                    return (
                      <div
                        key={c.id}
                        className={`group flex items-center gap-1 rounded-xl px-2 py-1.5 transition ${
                          active
                            ? "bg-gradient-to-r from-rose-50 to-orange-50"
                            : "hover:bg-white/60"
                        }`}
                      >
                        <button
                          onClick={() => setConversationId(c.id)}
                          className="flex min-w-0 flex-1 items-center justify-between gap-2 text-left"
                        >
                          <span className={`truncate text-xs ${active ? "text-rose-700 font-medium" : ""}`}>
                            {c.title || "新对话"}
                          </span>
                          <span className="shrink-0 text-[10px] text-muted-foreground">
                            {c.created_at
                              ? new Date(c.created_at).toLocaleDateString()
                              : ""}
                          </span>
                        </button>
                        <div className="flex shrink-0 gap-0.5 opacity-0 transition group-hover:opacity-100">
                          <button
                            title={convFilter === "active" ? "归档" : "恢复"}
                            onClick={() =>
                              updateConv.mutate({
                                id: c.id,
                                status: convFilter === "active" ? "archived" : "active",
                              })
                            }
                            className="rounded-md p-1 text-muted-foreground hover:bg-white hover:text-foreground"
                          >
                            {convFilter === "active" ? "📁" : "↩"}
                          </button>
                          <button
                            title="删除"
                            onClick={() => {
                              if (!confirm(`确认删除"${c.title || "新对话"}"？此操作不可恢复。`)) return;
                              deleteConv.mutate(c.id, {
                                onSuccess: () => {
                                  if (c.id === conversationId) startNewConversation();
                                },
                              });
                            }}
                            className="rounded-md p-1 text-muted-foreground hover:bg-rose-50 hover:text-rose-600"
                          >
                            🗑
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>检索证据</CardTitle>
              </CardHeader>
              <CardContent>
                <EvidencePanel items={activeEvidence || []} />
              </CardContent>
            </Card>
            {correctionFor && (
              <Card>
                <CardHeader>
                  <CardTitle>新建纠偏</CardTitle>
                </CardHeader>
                <CardContent className="space-y-2">
                  <p className="text-xs text-muted-foreground">
                    原回复：{correctionFor.content.slice(0, 120)}
                  </p>
                  <Textarea
                    rows={3}
                    value={correctionText}
                    onChange={(e) => setCorrectionText(e.target.value)}
                    placeholder="ta 应该 / 不应该这样说…"
                  />
                  <div className="flex justify-end gap-2">
                    <Button variant="ghost" size="sm" onClick={() => setCorrectionFor(null)}>
                      取消
                    </Button>
                    <Button size="sm" onClick={submitCorrection} disabled={correct.isPending}>
                      提交
                    </Button>
                  </div>
                </CardContent>
              </Card>
            )}
          </div>
        </div>
      </main>
    </AuthGuard>
  );
}
