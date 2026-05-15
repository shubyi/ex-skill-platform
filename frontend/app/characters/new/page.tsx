"use client";

import { useState, useEffect, useMemo, useRef } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AuthGuard } from "@/components/auth-guard";
import { TopBar } from "@/components/topbar";
import { Button } from "@/components/ui/button";
import { Input, Label, Textarea } from "@/components/ui/input";
import { useCreateCharacter, useUploadAvatar } from "@/lib/queries";
import { resolveAssetUrl } from "@/lib/api";

const RELATIONSHIP_OPTIONS = [
  { value: "ex", label: "前任", emoji: "💔" },
  { value: "lover", label: "恋人", emoji: "💗" },
  { value: "crush", label: "暗恋对象", emoji: "🌷" },
  { value: "friend", label: "朋友", emoji: "🤝" },
  { value: "best_friend", label: "挚友", emoji: "🌟" },
  { value: "family", label: "家人", emoji: "🏠" },
  { value: "parent", label: "父母", emoji: "🌳" },
  { value: "child", label: "孩子", emoji: "🌱" },
  { value: "sibling", label: "兄弟姐妹", emoji: "🧸" },
  { value: "colleague", label: "同事", emoji: "💼" },
  { value: "mentor", label: "老师 / 前辈", emoji: "📚" },
  { value: "classmate", label: "同学", emoji: "🎓" },
  { value: "pet", label: "宠物", emoji: "🐾" },
  { value: "fictional", label: "虚构角色", emoji: "✨" },
  { value: "other", label: "其他", emoji: "🌸" },
];

function slugify(input: string): string {
  if (!input) return "";
  const base = input
    .toLowerCase()
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/[^a-z0-9一-龥]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .replace(/-{2,}/g, "-");
  if (base) return base.slice(0, 48);
  // pure CJK / unsupported chars: fall back to a short hash
  let hash = 0;
  for (let i = 0; i < input.length; i++) {
    hash = (hash * 31 + input.charCodeAt(i)) >>> 0;
  }
  return `c-${hash.toString(36)}`;
}

export default function NewCharacterPage() {
  const router = useRouter();
  const create = useCreateCharacter();
  const uploadAvatar = useUploadAvatar();
  const fileRef = useRef<HTMLInputElement>(null);
  const [slug, setSlug] = useState("");
  const [slugTouched, setSlugTouched] = useState(false);
  const [displayName, setDisplayName] = useState("");
  const [description, setDescription] = useState("");
  const [relationshipType, setRelationshipType] = useState("");
  const [avatarUrl, setAvatarUrl] = useState<string | null>(null);
  const [avatarError, setAvatarError] = useState<string | null>(null);

  const autoSlug = useMemo(() => slugify(displayName), [displayName]);

  useEffect(() => {
    if (!slugTouched) setSlug(autoSlug);
  }, [autoSlug, slugTouched]);

  const handleAvatarPick = async (file: File | undefined) => {
    if (!file) return;
    setAvatarError(null);
    if (!file.type.startsWith("image/")) {
      setAvatarError("请选择图片文件");
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      setAvatarError("图片不能超过 5MB");
      return;
    }
    try {
      const res = await uploadAvatar.mutateAsync(file);
      setAvatarUrl(res.avatar_url);
    } catch (err: any) {
      setAvatarError(err?.message || "上传失败");
    }
  };

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const finalSlug = (slug || autoSlug).trim();
    const selected = RELATIONSHIP_OPTIONS.find((o) => o.value === relationshipType);
    const res = await create.mutateAsync({
      slug: finalSlug,
      display_name: displayName,
      description: description || undefined,
      relationship_type: selected?.label || undefined,
      avatar_url: avatarUrl || undefined,
    });
    router.push(`/characters/${res.id}/sources`);
  };

  const initial = displayName.slice(0, 1) || "·";
  const selectedRel = RELATIONSHIP_OPTIONS.find((o) => o.value === relationshipType);
  const avatarSrc = resolveAssetUrl(avatarUrl);

  return (
    <AuthGuard>
      <TopBar />
      <main className="mx-auto max-w-3xl px-4 py-8">
        <div className="mb-6 flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">新建角色</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              先给 ta 一个名字与关系类型，下一步开始上传素材
            </p>
          </div>
          <Link
            href="/dashboard"
            className="text-xs text-muted-foreground transition hover:text-foreground"
          >
            ← 返回面板
          </Link>
        </div>

        <div className="glass-card overflow-hidden p-6">
          <div className="mb-6 flex items-center gap-4 rounded-2xl bg-gradient-to-r from-pink-50/80 via-rose-50/60 to-orange-50/70 p-4">
            <button
              type="button"
              onClick={() => fileRef.current?.click()}
              className="group relative flex h-20 w-20 shrink-0 items-center justify-center overflow-hidden rounded-3xl bg-gradient-to-br from-pink-400 via-rose-400 to-orange-300 text-2xl font-bold text-white shadow-md transition hover:shadow-lg"
              title="上传头像"
            >
              {avatarSrc ? (
                <img
                  src={avatarSrc}
                  alt="avatar"
                  className="h-full w-full object-cover"
                />
              ) : (
                <span>{initial}</span>
              )}
              <span className="absolute inset-x-0 bottom-0 bg-black/40 py-1 text-center text-[10px] text-white opacity-0 transition group-hover:opacity-100">
                {uploadAvatar.isPending ? "上传中…" : avatarSrc ? "更换头像" : "上传头像"}
              </span>
            </button>
            <input
              ref={fileRef}
              type="file"
              accept="image/png,image/jpeg,image/gif,image/webp"
              className="hidden"
              onChange={(e) => {
                handleAvatarPick(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
            <div className="min-w-0 flex-1">
              <p className="truncate text-base font-semibold">
                {displayName || "未命名角色"}
              </p>
              <p className="mt-0.5 truncate text-xs text-muted-foreground">
                {selectedRel ? `${selectedRel.emoji} ${selectedRel.label}` : "未设关系"}
                {slug && <span className="ml-2 font-mono text-[11px]">/{slug}</span>}
              </p>
              <div className="mt-1.5 flex items-center gap-3 text-[11px]">
                <button
                  type="button"
                  onClick={() => fileRef.current?.click()}
                  className="text-rose-600 transition hover:underline"
                >
                  {avatarSrc ? "更换头像" : "+ 上传头像"}
                </button>
                {avatarSrc && (
                  <button
                    type="button"
                    onClick={() => setAvatarUrl(null)}
                    className="text-muted-foreground transition hover:text-rose-600"
                  >
                    移除
                  </button>
                )}
                {avatarError && <span className="text-rose-600">{avatarError}</span>}
              </div>
            </div>
          </div>

          <form id="new-character" onSubmit={onSubmit} className="space-y-5">
            <div>
              <Label htmlFor="display_name">显示名称</Label>
              <Input
                id="display_name"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder="ta 的名字 / 昵称"
                required
                autoFocus
              />
            </div>

            <div>
              <div className="mb-1 flex items-center justify-between">
                <Label htmlFor="slug" className="mb-0">slug（用于 URL）</Label>
                {slugTouched && (
                  <button
                    type="button"
                    onClick={() => {
                      setSlugTouched(false);
                      setSlug(autoSlug);
                    }}
                    className="text-xs text-rose-600 transition hover:underline"
                  >
                    自动生成
                  </button>
                )}
              </div>
              <Input
                id="slug"
                value={slug}
                onChange={(e) => {
                  setSlugTouched(true);
                  setSlug(e.target.value);
                }}
                placeholder="auto-generated-from-name"
                required
                className="font-mono text-xs"
              />
              <p className="mt-1 text-[11px] text-muted-foreground">
                根据名称自动生成，可手动修改；只允许小写字母 / 数字 / 中文 / 连字符
              </p>
            </div>

            <div>
              <Label>关系类型</Label>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                {RELATIONSHIP_OPTIONS.map((opt) => {
                  const active = relationshipType === opt.value;
                  return (
                    <button
                      key={opt.value}
                      type="button"
                      onClick={() => setRelationshipType(opt.value)}
                      className={`flex items-center gap-2 rounded-2xl border px-3 py-2 text-sm transition ${
                        active
                          ? "border-pink-300 bg-gradient-to-r from-pink-50 to-orange-50 text-rose-700 shadow-sm"
                          : "border-transparent bg-white/50 text-muted-foreground hover:bg-white/80 hover:text-foreground"
                      }`}
                    >
                      <span className="text-base">{opt.emoji}</span>
                      <span>{opt.label}</span>
                    </button>
                  );
                })}
              </div>
            </div>

            <div>
              <Label htmlFor="description">描述（可选）</Label>
              <Textarea
                id="description"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="一两句关于 ta 的简介，比如：大学室友，毕业后在杭州，喜欢摄影。"
              />
            </div>

            {create.error && (
              <p className="rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-600">
                {(create.error as any).message}
              </p>
            )}

            <div className="flex items-center justify-end gap-3 pt-2">
              <Link href="/dashboard">
                <Button variant="ghost" type="button" className="rounded-full">
                  取消
                </Button>
              </Link>
              <Button
                type="submit"
                className="h-11 rounded-full px-6"
                disabled={create.isPending || !displayName || !slug}
              >
                {create.isPending ? "创建中…" : "创建角色 →"}
              </Button>
            </div>
          </form>
        </div>
      </main>
    </AuthGuard>
  );
}
