"use client";

import {
  QueryClient,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { apiFetch, ApiError, uploadFile } from "./api";
import { useAuth, type AuthUser } from "./auth";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry(failureCount, error) {
        if (error instanceof ApiError && error.status === 401) return false;
        return failureCount < 1;
      },
      staleTime: 30_000,
    },
  },
});

export interface CharacterRead {
  id: string;
  slug: string;
  display_name: string;
  description: string | null;
  relationship_type: string | null;
  avatar_url: string | null;
  status: string;
  visibility: string;
  metadata: Record<string, unknown>;
  response_style?: "chat" | "novel" | "auto";
}

export function useMe() {
  return useQuery<AuthUser>({
    queryKey: ["me"],
    queryFn: () => apiFetch<AuthUser>("/auth/me"),
    enabled: !!useAuth((s) => s.token),
  });
}

export function useCharacters() {
  return useQuery<CharacterRead[]>({
    queryKey: ["characters"],
    queryFn: () => apiFetch<CharacterRead[]>("/characters"),
  });
}

export function useCharacter(id: string | undefined) {
  return useQuery<CharacterRead>({
    queryKey: ["character", id],
    queryFn: () => apiFetch<CharacterRead>(`/characters/${id}`),
    enabled: !!id,
  });
}

export function useSources(characterId: string | undefined) {
  return useQuery<any[]>({
    queryKey: ["sources", characterId],
    queryFn: () => apiFetch<any[]>(`/characters/${characterId}/sources`),
    enabled: !!characterId,
  });
}

export function useProfile(characterId: string | undefined) {
  return useQuery<{ persona: string; memory: string; version: number | null }>({
    queryKey: ["profile", characterId],
    queryFn: () => apiFetch(`/characters/${characterId}/profile`),
    enabled: !!characterId,
  });
}

export function useMemory(characterId: string | undefined) {
  return useQuery<any>({
    queryKey: ["memory", characterId],
    queryFn: () => apiFetch(`/characters/${characterId}/memory`),
    enabled: !!characterId,
  });
}

export function usePersona(characterId: string | undefined) {
  return useQuery<any>({
    queryKey: ["persona", characterId],
    queryFn: () => apiFetch(`/characters/${characterId}/persona`),
    enabled: !!characterId,
  });
}

export function useVersions(characterId: string | undefined) {
  return useQuery<any[]>({
    queryKey: ["versions", characterId],
    queryFn: () => apiFetch(`/characters/${characterId}/versions`),
    enabled: !!characterId,
  });
}

export function useCorrections(characterId: string | undefined) {
  return useQuery<any[]>({
    queryKey: ["corrections", characterId],
    queryFn: () => apiFetch(`/characters/${characterId}/corrections`),
    enabled: !!characterId,
  });
}

export function useGraphOverview(characterId: string | undefined) {
  return useQuery<{ nodes: any[]; edges: any[]; error?: string }>({
    queryKey: ["graph", characterId],
    queryFn: () => apiFetch(`/characters/${characterId}/graph/overview`),
    enabled: !!characterId,
  });
}

export function useBilling() {
  return useQuery<any>({
    queryKey: ["billing"],
    queryFn: () => apiFetch(`/me/billing`),
  });
}

export function useLedger() {
  return useQuery<any[]>({
    queryKey: ["ledger"],
    queryFn: () => apiFetch(`/me/billing/ledger`),
  });
}

export function useJob(jobId: string | undefined, intervalMs = 1500) {
  return useQuery<any>({
    queryKey: ["job", jobId],
    queryFn: () => apiFetch(`/jobs/${jobId}`),
    enabled: !!jobId,
    refetchInterval: (query) => {
      const data = query.state.data as { state?: string } | undefined;
      if (!data) return intervalMs;
      return ["done", "failed"].includes(data.state || "") ? false : intervalMs;
    },
  });
}

export function useCreateCharacter() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: {
      slug: string;
      display_name: string;
      description?: string;
      relationship_type?: string;
      avatar_url?: string;
    }) => apiFetch<CharacterRead>("/characters", { method: "POST", body: payload }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["characters"] }),
  });
}

export function useUpdateCharacter(characterId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: Partial<{
      display_name: string;
      description: string | null;
      relationship_type: string | null;
      avatar_url: string | null;
      response_style: "chat" | "novel" | "auto";
    }>) =>
      apiFetch<CharacterRead>(`/characters/${characterId}`, { method: "PATCH", body: payload }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["characters"] });
      qc.invalidateQueries({ queryKey: ["character", characterId] });
    },
  });
}

export function useDeleteCharacter() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (characterId: string) =>
      apiFetch<{ ok: boolean; deleted: string }>(`/characters/${characterId}`, {
        method: "DELETE",
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["characters"] }),
  });
}

export function useUploadAvatar() {
  return useMutation({
    mutationFn: async (file: File) => {
      const fd = new FormData();
      fd.append("file", file);
      return uploadFile<{ avatar_url: string; size: number }>(
        "/characters/avatars/upload",
        fd,
      );
    },
  });
}

export function useChat(characterId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: { content: string; conversation_id?: string }) =>
      apiFetch<{
        conversation_id: string;
        message_id: string;
        content: string;
        retrieval_context: any;
        safety_flags: any[];
      }>(`/chat/characters/${characterId}/messages`, {
        method: "POST",
        body: payload,
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["billing"] }),
  });
}

export interface ConversationRead {
  id: string;
  title: string | null;
  status: string;
  created_at: string | null;
}

export interface ConversationMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  model: string | null;
  retrieval_context: any;
  safety_flags: any[];
  created_at: string | null;
}

export function useConversations(
  characterId: string | undefined,
  status: "active" | "archived" | "all" = "active",
) {
  return useQuery<ConversationRead[]>({
    queryKey: ["conversations", characterId, status],
    queryFn: () =>
      apiFetch(`/chat/characters/${characterId}/conversations?status_filter=${status}`),
    enabled: !!characterId,
  });
}

export function useUpdateConversation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...payload }: { id: string; status?: string; title?: string }) =>
      apiFetch(`/chat/conversations/${id}`, { method: "PATCH", body: payload }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["conversations"] }),
  });
}

export function useDeleteConversation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      apiFetch(`/chat/conversations/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["conversations"] }),
  });
}

export function useConversationMessages(conversationId: string | null | undefined) {
  return useQuery<ConversationMessage[]>({
    queryKey: ["conversation-messages", conversationId],
    queryFn: () => apiFetch(`/chat/conversations/${conversationId}/messages`),
    enabled: !!conversationId,
    staleTime: 0,
  });
}

export interface ChatSticker {
  short_name: string;
  caption: string;
  sticker_id: string;
  url: string;
}

export interface StreamHandlers {
  onMeta?: (meta: { conversation_id: string; retrieval_context: any }) => void;
  onDelta?: (text: string) => void;
  onDone?: (done: { conversation_id: string; message_id: string; stickers?: ChatSticker[] }) => void;
  onError?: (err: Error) => void;
}

export interface ChatAttachment {
  kind: "image" | "file" | "voice" | "video";
  url: string;
  name?: string;
  size?: number;
  mime?: string;
}

export async function uploadChatFile(file: File): Promise<ChatAttachment> {
  const fd = new FormData();
  fd.append("file", file, file.name);
  return apiFetch<ChatAttachment>("/chat/uploads", { method: "POST", body: fd });
}

export async function streamChat(
  characterId: string,
  payload: { content: string; conversation_id?: string; attachments?: ChatAttachment[] },
  handlers: StreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const { useAuth } = await import("./auth");
  const { API_BASE } = await import("./api");
  const token = useAuth.getState().token;
  const response = await fetch(
    `${API_BASE}/chat/characters/${characterId}/messages/stream`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify(payload),
      signal,
    },
  );
  if (!response.ok || !response.body) {
    handlers.onError?.(new Error(`stream failed: ${response.status}`));
    return;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const flushEvent = (raw: string) => {
    let event = "message";
    const dataLines: string[] = [];
    for (const line of raw.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
    }
    if (dataLines.length === 0) return;
    let parsed: any;
    try {
      parsed = JSON.parse(dataLines.join("\n"));
    } catch {
      return;
    }
    if (event === "meta") handlers.onMeta?.(parsed);
    else if (event === "delta") handlers.onDelta?.(parsed.content || "");
    else if (event === "done") handlers.onDone?.(parsed);
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let idx;
    while ((idx = buffer.indexOf("\n\n")) >= 0) {
      const raw = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      flushEvent(raw);
    }
  }
  if (buffer.trim()) flushEvent(buffer);
}

// ─────────────── Group chat ───────────────

export interface GroupParticipant {
  character_id: string;
  display_name: string;
  avatar_url: string | null;
  talkativeness: number;
  joined_at?: string | null;
}

export interface GroupChat {
  id: string;
  title: string;
  topic: string | null;
  mode: string;
  participants: GroupParticipant[];
}

export function useCreateGroup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: {
      character_ids: string[];
      title?: string;
      topic?: string;
      talkativeness?: Record<string, number>;
    }) => apiFetch<GroupChat>("/chat/groups", { method: "POST", body: payload }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["conversations"] }),
  });
}

export function useGroupParticipants(conversationId: string | undefined) {
  return useQuery<GroupParticipant[]>({
    queryKey: ["group-participants", conversationId],
    queryFn: () =>
      apiFetch<GroupParticipant[]>(`/chat/conversations/${conversationId}/participants`),
    enabled: !!conversationId,
  });
}

export interface GroupStreamHandlers {
  onMeta?: (meta: {
    conversation_id: string;
    user_message_id: string;
    participants: { character_id: string; display_name: string; avatar_url: string | null }[];
  }) => void;
  onSpeaker?: (speaker: {
    character_id: string;
    display_name: string;
    avatar_url: string | null;
  }) => void;
  onDelta?: (text: string) => void;
  onBubbleDone?: (b: {
    message_id: string;
    character_id: string;
    display_name: string;
    avatar_url: string | null;
    stickers?: ChatSticker[];
  }) => void;
  onDone?: (done: { conversation_id: string }) => void;
  onError?: (err: Error) => void;
}

export async function streamGroupChat(
  conversationId: string,
  payload: { content: string },
  handlers: GroupStreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const { useAuth } = await import("./auth");
  const { API_BASE } = await import("./api");
  const token = useAuth.getState().token;
  const response = await fetch(
    `${API_BASE}/chat/conversations/${conversationId}/messages/stream`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify(payload),
      signal,
    },
  );
  if (!response.ok || !response.body) {
    handlers.onError?.(new Error(`stream failed: ${response.status}`));
    return;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  const flushEvent = (raw: string) => {
    let event = "message";
    const dataLines: string[] = [];
    for (const line of raw.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
    }
    if (dataLines.length === 0) return;
    let parsed: any;
    try {
      parsed = JSON.parse(dataLines.join("\n"));
    } catch {
      return;
    }
    if (event === "meta") handlers.onMeta?.(parsed);
    else if (event === "speaker") handlers.onSpeaker?.(parsed);
    else if (event === "delta") handlers.onDelta?.(parsed.content || "");
    else if (event === "bubble_done") handlers.onBubbleDone?.(parsed);
    else if (event === "done") handlers.onDone?.(parsed);
    else if (event === "error") handlers.onError?.(new Error(parsed.message || "stream error"));
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let idx;
    while ((idx = buffer.indexOf("\n\n")) >= 0) {
      const raw = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      flushEvent(raw);
    }
  }
  if (buffer.trim()) flushEvent(buffer);
}

export function useCreateCorrection(characterId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: {
      user_feedback: string;
      original_assistant_message?: string;
      conversation_id?: string;
      message_id?: string;
    }) =>
      apiFetch(`/characters/${characterId}/corrections`, {
        method: "POST",
        body: payload,
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["corrections", characterId] }),
  });
}

export function useTriggerBuild(characterId: string, kind: "memory-chunks" | "embeddings" | "profile") {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () =>
      apiFetch<{ job_id: string; state: string }>(`/characters/${characterId}/build/${kind}`, {
        method: "POST",
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["sources", characterId] });
      qc.invalidateQueries({ queryKey: ["profile", characterId] });
    },
  });
}

export function useRollback(characterId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (target_version_id: string) =>
      apiFetch(`/characters/${characterId}/rollback`, {
        method: "POST",
        body: { target_version_id },
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["versions", characterId] }),
  });
}
