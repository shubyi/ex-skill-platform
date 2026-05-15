"use client";

import { useEffect, useRef, useState } from "react";
import { apiFetch, ASSET_BASE } from "@/lib/api";
import { Button } from "@/components/ui/button";

interface Sticker {
  id: string;
  short_name: string;
  caption: string;
  emotion_tags: string[];
  source: "manual" | "auto";
  use_count: number;
  size: number | null;
  mime: string | null;
  url: string;
  created_at: string | null;
}

const ACCEPT = "image/png,image/jpeg,image/webp,image/gif";

function fullUrl(u: string): string {
  return u.startsWith("http") ? u : `${ASSET_BASE || ""}${u}`;
}

function fmtSize(n?: number | null): string {
  if (!n) return "";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export default function CharacterStickersPage({ params }: { params: { id: string } }) {
  const { id } = params;
  const [items, setItems] = useState<Sticker[]>([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  const [editing, setEditing] = useState<Sticker | null>(null);
  const [editName, setEditName] = useState("");
  const [editCaption, setEditCaption] = useState("");
  const fileRef = useRef<HTMLInputElement | null>(null);

  const load = async () => {
    setLoading(true);
    try {
      const data = await apiFetch<Sticker[]>(`/characters/${id}/stickers`);
      setItems(data);
    } catch (e: any) {
      setErr(e?.message || "加载失败");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  const upload = async (files: FileList | File[]) => {
    const arr = Array.from(files).slice(0, 12);
    if (!arr.length) return;
    setErr(null);
    setUploading((n) => n + arr.length);
    try {
      await Promise.allSettled(
        arr.map(async (f) => {
          const fd = new FormData();
          fd.append("file", f, f.name);
          await apiFetch(`/characters/${id}/stickers`, { method: "POST", body: fd });
        }),
      );
      await load();
    } catch (e: any) {
      setErr(e?.message || "上传失败");
    } finally {
      setUploading((n) => Math.max(0, n - arr.length));
    }
  };

  const onPick = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const fs = e.target.files;
    e.target.value = "";
    if (fs && fs.length) await upload(fs);
  };

  const onDrop = (e: React.DragEvent) => {
    e.preventDefault();
    if (e.dataTransfer.files.length) upload(e.dataTransfer.files);
  };

  const startEdit = (s: Sticker) => {
    setEditing(s);
    setEditName(s.short_name);
    setEditCaption(s.caption);
  };

  const saveEdit = async () => {
    if (!editing) return;
    try {
      await apiFetch(`/characters/${id}/stickers/${editing.id}`, {
        method: "PATCH",
        body: { short_name: editName.trim(), caption: editCaption.trim() },
      });
      setEditing(null);
      await load();
    } catch (e: any) {
      setErr(e?.message || "保存失败");
    }
  };

  const remove = async (s: Sticker) => {
    if (!confirm(`确定删除「${s.short_name}」？`)) return;
    try {
      await apiFetch(`/characters/${id}/stickers/${s.id}`, { method: "DELETE" });
      await load();
    } catch (e: any) {
      setErr(e?.message || "删除失败");
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex items-baseline justify-between">
        <h2 className="text-lg font-semibold tracking-tight">表情包</h2>
        <p className="text-xs text-muted-foreground">
          {items.length ? `共 ${items.length} 张` : "还没有表情包"}
        </p>
      </div>

      <div
        className="glass-card p-5"
        onDragOver={(e) => e.preventDefault()}
        onDrop={onDrop}
      >
        <ul className="mb-4 ml-4 list-disc space-y-0.5 text-xs text-muted-foreground">
          <li>支持 PNG / JPG / WebP / GIF，单张 ≤ 5MB</li>
          <li>上传后系统自动用视觉模型为表情打"短名 + 情绪描述"，可手动改</li>
          <li>聊天时模型会按"短名"挑表情发；常用的会被优先放进 prompt</li>
          <li>从聊天记录 ZIP 导入素材时，里面的表情图也会自动入库（标 source=auto）</li>
        </ul>

        <input ref={fileRef} type="file" accept={ACCEPT} multiple hidden onChange={onPick} />
        <div className="flex flex-wrap items-center gap-2">
          <Button onClick={() => fileRef.current?.click()} disabled={uploading > 0}>
            📂 上传表情
          </Button>
          {uploading > 0 && (
            <span className="text-xs text-muted-foreground">上传中… ({uploading})</span>
          )}
          <span className="ml-auto text-xs text-muted-foreground">
            也可以拖拽图片到这块区域
          </span>
        </div>
        {err && (
          <p className="mt-3 rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-600">{err}</p>
        )}
      </div>

      {loading ? (
        <p className="text-sm text-muted-foreground">加载中…</p>
      ) : items.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          先传几张表情，让 ta 在聊天里能"发"出来。
        </p>
      ) : (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4">
          {items.map((s) => (
            <div
              key={s.id}
              className="group flex flex-col overflow-hidden rounded-xl border border-border/60 bg-white shadow-sm"
            >
              <div className="relative aspect-square bg-rose-50/50">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={fullUrl(s.url)}
                  alt={s.short_name}
                  className="h-full w-full object-contain"
                />
                <span
                  className={`absolute left-1.5 top-1.5 rounded-full px-1.5 py-0.5 text-[10px] font-medium ${
                    s.source === "auto"
                      ? "bg-emerald-100 text-emerald-700"
                      : "bg-blue-100 text-blue-700"
                  }`}
                >
                  {s.source === "auto" ? "自动" : "手动"}
                </span>
                {s.use_count > 0 && (
                  <span className="absolute right-1.5 top-1.5 rounded-full bg-black/60 px-1.5 py-0.5 text-[10px] text-white">
                    用过 {s.use_count}
                  </span>
                )}
              </div>
              <div className="space-y-1 p-2.5 text-xs">
                <div className="flex items-baseline gap-1.5">
                  <span className="rounded-md bg-rose-50 px-1.5 py-0.5 font-medium text-rose-700">
                    [贴:{s.short_name}]
                  </span>
                </div>
                <p className="line-clamp-2 text-muted-foreground">{s.caption || "（无描述）"}</p>
                <div className="flex items-center justify-between pt-1">
                  <span className="text-[10px] text-muted-foreground">{fmtSize(s.size)}</span>
                  <div className="flex gap-1.5">
                    <button
                      onClick={() => startEdit(s)}
                      className="text-muted-foreground hover:text-foreground"
                    >
                      ✎ 改
                    </button>
                    <button
                      onClick={() => remove(s)}
                      className="text-rose-500 hover:text-rose-700"
                    >
                      删
                    </button>
                  </div>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {editing && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4 backdrop-blur-sm">
          <div className="w-full max-w-md rounded-2xl bg-white p-5 shadow-2xl">
            <h3 className="mb-3 text-base font-semibold">编辑表情</h3>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={fullUrl(editing.url)}
              alt={editing.short_name}
              className="mx-auto mb-3 h-32 w-32 rounded-lg object-contain bg-rose-50/50"
            />
            <label className="mb-2 block text-xs">
              短名（LLM 通过 [贴:xxx] 引用）
              <input
                value={editName}
                onChange={(e) => setEditName(e.target.value)}
                maxLength={16}
                className="mt-1 w-full rounded-lg border border-border/60 bg-white px-2.5 py-1.5 text-sm"
                placeholder="如 无奈 / 翻白眼 / 哈哈"
              />
            </label>
            <label className="mb-3 block text-xs">
              情绪描述（给模型看，决定何时发）
              <textarea
                value={editCaption}
                onChange={(e) => setEditCaption(e.target.value)}
                maxLength={120}
                rows={2}
                className="mt-1 w-full resize-none rounded-lg border border-border/60 bg-white px-2.5 py-1.5 text-sm"
                placeholder="如 一脸无语的样子"
              />
            </label>
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setEditing(null)}>
                取消
              </Button>
              <Button onClick={saveEdit}>保存</Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
