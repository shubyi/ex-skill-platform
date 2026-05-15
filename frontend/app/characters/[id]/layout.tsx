"use client";

import Link from "next/link";
import { AuthGuard } from "@/components/auth-guard";
import { CharacterNav } from "@/components/character-nav";
import { TopBar } from "@/components/topbar";
import { useCharacter } from "@/lib/queries";
import { resolveAssetUrl } from "@/lib/api";

export default function CharacterLayout({
  children,
  params,
}: {
  children: React.ReactNode;
  params: { id: string };
}) {
  const { id } = params;
  const { data } = useCharacter(id);
  const avatar = resolveAssetUrl(data?.avatar_url);
  const initial = data?.display_name?.slice(0, 1) || "·";

  return (
    <AuthGuard>
      <TopBar />
      <div className="mx-auto max-w-7xl px-4 py-6">
        <div className="mb-5 flex items-center gap-4">
          <Link
            href="/dashboard"
            className="flex h-12 w-12 shrink-0 items-center justify-center overflow-hidden rounded-2xl bg-gradient-to-br from-pink-400 via-rose-400 to-orange-300 text-base font-bold text-white shadow-md transition hover:shadow-lg"
          >
            {avatar ? (
              <img src={avatar} alt={data?.display_name || "avatar"} className="h-full w-full object-cover" />
            ) : (
              initial
            )}
          </Link>
          <div className="min-w-0 flex-1">
            <h1 className="truncate text-xl font-semibold tracking-tight">
              {data?.display_name || "角色"}
            </h1>
            <p className="truncate text-xs text-muted-foreground">
              {data?.relationship_type || "未设关系"} · 状态 {data?.status || "—"}
            </p>
          </div>
        </div>
        <div className="flex gap-6">
          <CharacterNav characterId={id} />
          <section className="flex-1 min-w-0">{children}</section>
        </div>
      </div>
    </AuthGuard>
  );
}
