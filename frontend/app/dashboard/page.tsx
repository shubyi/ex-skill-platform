"use client";

import Link from "next/link";
import { useState, useMemo } from "react";
import { AuthGuard } from "@/components/auth-guard";
import { TopBar } from "@/components/topbar";
import { Button } from "@/components/ui/button";
import { resolveAssetUrl } from "@/lib/api";
import { CHARACTER_TABS } from "@/components/character-nav";
import { MarkdownLite } from "@/components/markdown-lite";
import {
  useCharacters,
  useCharacter,
  useProfile,
  useMemory,
  useGraphOverview,
  useBilling,
  useLedger,
  useDeleteCharacter,
  useUpdateCharacter,
  type CharacterRead,
} from "@/lib/queries";

export default function DashboardPage() {
  const { data: characters, isLoading } = useCharacters();
  const [activeId, setActiveId] = useState<string | null>(null);
  const [search, setSearch] = useState("");

  const filtered = useMemo(() => {
    if (!characters) return [];
    if (!search.trim()) return characters;
    const q = search.toLowerCase();
    return characters.filter(
      (c) =>
        c.display_name.toLowerCase().includes(q) ||
        (c.relationship_type || "").toLowerCase().includes(q),
    );
  }, [characters, search]);

  const selectedId = activeId ?? characters?.[0]?.id ?? null;

  return (
    <AuthGuard>
      <TopBar />
      <main className="mx-auto grid max-w-[1400px] gap-4 px-4 py-6 lg:grid-cols-[280px_minmax(0,1fr)_320px]">
        <CharacterList
          items={filtered}
          loading={isLoading}
          selectedId={selectedId}
          onSelect={setActiveId}
          search={search}
          onSearch={setSearch}
        />
        <CenterPanel selectedId={selectedId} characters={characters} />
        <RightPanel selectedId={selectedId} />
      </main>
    </AuthGuard>
  );
}

function CharacterList({
  items,
  loading,
  selectedId,
  onSelect,
  search,
  onSearch,
}: {
  items: CharacterRead[];
  loading: boolean;
  selectedId: string | null;
  onSelect: (id: string) => void;
  search: string;
  onSearch: (v: string) => void;
}) {
  return (
    <aside className="glass-card flex h-[calc(100vh-7rem)] flex-col p-4">
      <div className="mb-3 flex items-center justify-between gap-1.5">
        <h2 className="text-sm font-semibold tracking-tight">我的角色</h2>
        <div className="flex gap-1.5">
          <Link href="/chat/group/new">
            <Button size="sm" variant="outline" className="rounded-full text-xs">
              + 群聊
            </Button>
          </Link>
          <Link href="/characters/new">
            <Button size="sm" className="rounded-full text-xs">
              + 新建
            </Button>
          </Link>
        </div>
      </div>
      <div className="relative mb-3">
        <input
          value={search}
          onChange={(e) => onSearch(e.target.value)}
          placeholder="搜索角色…"
          className="h-9 w-full rounded-full border border-border bg-white/70 pl-9 pr-3 text-sm text-foreground placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        />
        <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground">⌕</span>
      </div>
      <div className="scrollbar-thin -mx-1 flex-1 overflow-y-auto px-1">
        {loading && <p className="px-2 text-xs text-muted-foreground">加载中…</p>}
        {!loading && items.length === 0 && (
          <div className="rounded-2xl bg-white/50 p-6 text-center">
            <p className="text-2xl">🌸</p>
            <p className="mt-2 text-sm text-muted-foreground">还没有角色</p>
            <p className="mt-1 text-xs text-muted-foreground">点上方"新建"开始</p>
          </div>
        )}
        <ul className="space-y-1.5">
          {items.map((c) => {
            const active = c.id === selectedId;
            const initial = c.display_name.slice(0, 1);
            const avatar = resolveAssetUrl(c.avatar_url);
            return (
              <li key={c.id}>
                <button
                  onClick={() => onSelect(c.id)}
                  className={`flex w-full items-center gap-3 rounded-2xl border px-3 py-2.5 text-left transition ${
                    active
                      ? "border-pink-300 bg-gradient-to-r from-pink-50 to-orange-50 shadow-sm"
                      : "border-transparent bg-white/40 hover:bg-white/70"
                  }`}
                >
                  <span
                    className={`flex h-10 w-10 shrink-0 items-center justify-center overflow-hidden rounded-2xl text-sm font-semibold text-white shadow-sm ${
                      active
                        ? "bg-gradient-to-br from-pink-400 to-orange-300"
                        : "bg-gradient-to-br from-rose-300 to-amber-300"
                    }`}
                  >
                    {avatar ? (
                      <img src={avatar} alt={c.display_name} className="h-full w-full object-cover" />
                    ) : (
                      initial
                    )}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium">{c.display_name}</span>
                    <span className="block truncate text-xs text-muted-foreground">
                      {c.relationship_type || "未设关系"}
                    </span>
                  </span>
                  <span className="pill-pink shrink-0">{c.status}</span>
                </button>
              </li>
            );
          })}
        </ul>
      </div>
    </aside>
  );
}

function CenterPanel({
  selectedId,
  characters,
}: {
  selectedId: string | null;
  characters: CharacterRead[] | undefined;
}) {
  const { data: character } = useCharacter(selectedId || undefined);
  const { data: profile } = useProfile(selectedId || undefined);
  const { data: memory } = useMemory(selectedId || undefined);
  const del = useDeleteCharacter();
  const update = useUpdateCharacter(selectedId || "");
  const [confirming, setConfirming] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const currentStyle = (character?.response_style || "auto") as
    | "auto"
    | "chat"
    | "novel";

  const onDelete = async () => {
    if (!selectedId) return;
    setDeleteError(null);
    try {
      await del.mutateAsync(selectedId);
      setConfirming(false);
    } catch (err: any) {
      setDeleteError(err?.message || "删除失败");
    }
  };

  if (!selectedId) {
    return (
      <section className="glass-card flex h-[calc(100vh-7rem)] flex-col items-center justify-center text-center">
        <span className="text-5xl">💝</span>
        <p className="mt-3 text-sm text-muted-foreground">从左侧选择一个角色，开始陪伴吧</p>
      </section>
    );
  }

  const persona = profile?.persona || "";
  const memoryText = profile?.memory || "";
  const keyEvents = (memory?.key_events as any[]) || [];
  const timeline = (memory?.timeline as any[]) || [];

  return (
    <section className="flex h-[calc(100vh-7rem)] flex-col gap-6 overflow-y-auto pr-1 scrollbar-thin">
      <div className="glass-card relative mb-2 shrink-0 overflow-hidden p-6 pb-8">
        <div className="pointer-events-none absolute -right-8 -top-8 z-0 h-40 w-40 rounded-full bg-gradient-to-br from-pink-200/60 to-orange-200/60 blur-2xl" />
        <div className="relative z-10 flex items-start gap-5">
          <div className="flex h-20 w-20 items-center justify-center overflow-hidden rounded-3xl bg-gradient-to-br from-pink-400 via-rose-400 to-orange-300 text-3xl font-bold text-white shadow-lg">
            {(() => {
              const avatar = resolveAssetUrl(character?.avatar_url);
              if (avatar) {
                return (
                  <img
                    src={avatar}
                    alt={character?.display_name || "avatar"}
                    className="h-full w-full object-cover"
                  />
                );
              }
              return character?.display_name?.slice(0, 1) || "·";
            })()}
          </div>
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2">
              <Link
                href={`/characters/${selectedId}`}
                className="truncate text-2xl font-semibold tracking-tight transition hover:text-rose-600"
                title="进入角色总览"
              >
                {character?.display_name || "—"}
              </Link>
              <span className="pill-pink">{character?.status}</span>
            </div>
            <p className="mt-1 text-sm text-muted-foreground">
              {character?.relationship_type || "未设关系"} · 版本 {profile?.version ?? "—"}
            </p>
            <p className="mt-2 line-clamp-2 text-sm text-muted-foreground">
              {character?.description || "暂无描述"}
            </p>
            <div className="mt-3 flex flex-wrap items-center gap-1.5">
              <span className="text-xs text-muted-foreground">回复风格</span>
              {(["auto", "chat", "novel"] as const).map((v) => {
                const active = currentStyle === v;
                const label = { auto: "✨ 自动", chat: "💬 真人", novel: "📖 小说" }[v];
                return (
                  <button
                    key={v}
                    onClick={() => {
                      if (v !== currentStyle && selectedId)
                        update.mutate({ response_style: v });
                    }}
                    disabled={!selectedId || update.isPending}
                    className={`rounded-full border px-2.5 py-0.5 text-[11px] transition ${
                      active
                        ? "border-rose-300 bg-gradient-to-r from-pink-100 to-orange-50 text-rose-700"
                        : "border-border/60 bg-white/60 text-muted-foreground hover:border-rose-200 hover:text-foreground"
                    }`}
                  >
                    {label}
                  </button>
                );
              })}
            </div>
            <div className="mt-4 flex flex-wrap items-center gap-2">
              <Link href={`/chat/${selectedId}`}>
                <Button className="rounded-full px-5">💬 开始聊天</Button>
              </Link>
              <span className="ml-auto">
                {confirming ? (
                  <span className="flex items-center gap-2">
                    <Button
                      variant="destructive"
                      size="sm"
                      className="rounded-full"
                      disabled={del.isPending}
                      onClick={onDelete}
                    >
                      {del.isPending ? "删除中…" : "确认删除"}
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="rounded-full"
                      disabled={del.isPending}
                      onClick={() => setConfirming(false)}
                    >
                      取消
                    </Button>
                  </span>
                ) : (
                  <Button
                    variant="ghost"
                    size="sm"
                    className="rounded-full text-rose-600 hover:bg-rose-50"
                    onClick={() => {
                      setDeleteError(null);
                      setConfirming(true);
                    }}
                  >
                    🗑 删除
                  </Button>
                )}
              </span>
            </div>
            {deleteError && (
              <p className="mt-2 text-xs text-rose-600">{deleteError}</p>
            )}
          </div>
        </div>
      </div>

      {/* Feature nav — plain rounded bar (no backdrop-blur) so it has its own
          flow box without sharing any stacking context with the Hero card
          above. Sits clearly below the hero with explicit margin. */}
      <nav className="mt-2 flex shrink-0 flex-wrap items-center gap-1.5 rounded-2xl border border-border/60 bg-white/95 p-3 shadow-sm">
        {CHARACTER_TABS.map((tab) => (
          <Link key={tab.href} href={`/characters/${selectedId}/${tab.href}`}>
            <Button
              variant={tab.primary ? "outline" : "ghost"}
              size="sm"
              className={
                tab.primary
                  ? "h-9 rounded-full text-sm"
                  : "h-9 rounded-full text-sm text-muted-foreground hover:bg-rose-50 hover:text-rose-700"
              }
            >
              <span className="mr-1">{tab.icon}</span>
              {tab.label}
            </Button>
          </Link>
        ))}
      </nav>

      <div className="mt-2 grid shrink-0 items-start gap-5 md:grid-cols-2">
        <PanelCard
          title="人设速览"
          icon="🪄"
          action={
            persona ? (
              <Link href={`/characters/${selectedId}/persona`} className="text-xs text-rose-500 hover:text-rose-700">
                查看完整 →
              </Link>
            ) : null
          }
        >
          {persona ? (
            <div className="scrollbar-thin max-h-[260px] overflow-y-auto pr-2">
              <MarkdownLite source={persona} />
            </div>
          ) : (
            <Empty hint="还没生成人设。先去构建 → 触发 profile" />
          )}
        </PanelCard>

        <PanelCard title="关键记忆" icon="📖">
          {keyEvents.length === 0 && memoryText.length === 0 ? (
            <Empty hint="还没生成记忆纲要" />
          ) : (
            <div className="space-y-2">
              {keyEvents.slice(0, 4).map((ev: any, i: number) => (
                <div key={i} className="rounded-xl bg-pink-50/70 p-3">
                  <p className="text-xs font-medium text-rose-700">
                    {ev.title || ev.summary || ev.name || "—"}
                  </p>
                  {ev.time && (
                    <p className="mt-1 text-[11px] text-muted-foreground">{ev.time}</p>
                  )}
                </div>
              ))}
              {keyEvents.length === 0 && memoryText && (
                <div className="scrollbar-thin max-h-[220px] overflow-y-auto pr-2">
                  <MarkdownLite source={memoryText} />
                </div>
              )}
            </div>
          )}
        </PanelCard>

        <PanelCard title="时间线" icon="⏳">
          {timeline.length > 0 ? (
            <ol className="space-y-2">
              {timeline.slice(0, 5).map((t: any, i: number) => (
                <li key={i} className="flex items-start gap-3">
                  <span className="mt-1 flex h-2 w-2 shrink-0 rounded-full bg-gradient-to-br from-pink-400 to-orange-300" />
                  <div className="min-w-0">
                    <p className="text-xs font-medium">{t.title || t.summary || "事件"}</p>
                    <p className="text-[11px] text-muted-foreground">{t.time || ""}</p>
                  </div>
                </li>
              ))}
            </ol>
          ) : (
            <Empty hint="时间线为空" />
          )}
        </PanelCard>

        <PanelCard title="角色总览" icon="✨">
          <ul className="space-y-1.5 text-sm">
            <li className="flex justify-between">
              <span className="text-muted-foreground">slug</span>
              <span className="truncate font-mono text-xs">{character?.slug}</span>
            </li>
            <li className="flex justify-between">
              <span className="text-muted-foreground">visibility</span>
              <span>{character?.visibility}</span>
            </li>
            <li className="flex justify-between">
              <span className="text-muted-foreground">profile 版本</span>
              <span>{profile?.version ?? "未生成"}</span>
            </li>
            <li className="flex justify-between">
              <span className="text-muted-foreground">总角色数</span>
              <span>{characters?.length ?? 0}</span>
            </li>
          </ul>
        </PanelCard>
      </div>
    </section>
  );
}

function RightPanel({ selectedId }: { selectedId: string | null }) {
  const billing = useBilling();
  const ledger = useLedger();
  const graph = useGraphOverview(selectedId || undefined);

  const credits = billing.data?.credits_remaining ?? 0;
  const total = billing.data?.credits_total ?? 0;
  const pct = total > 0 ? Math.min(100, (credits / total) * 100) : 0;

  return (
    <aside className="flex h-[calc(100vh-7rem)] flex-col gap-4 overflow-y-auto pr-1 scrollbar-thin">
      <div className="glass-card overflow-hidden p-5">
        <div className="flex items-center justify-between">
          <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
            额度
          </span>
          <span className="pill-rose">{billing.data?.plan || "free"}</span>
        </div>
        <p className="mt-2 text-3xl font-semibold gradient-text">{credits}</p>
        <p className="text-xs text-muted-foreground">/ {total} credits</p>
        <div className="mt-3 h-2 overflow-hidden rounded-full bg-pink-50">
          <div
            className="h-full rounded-full bg-gradient-to-r from-pink-400 to-orange-300 transition-all"
            style={{ width: `${pct}%` }}
          />
        </div>
        <Link href="/settings/billing">
          <Button variant="ghost" size="sm" className="mt-3 h-8 w-full rounded-full text-xs">
            查看账单 →
          </Button>
        </Link>
      </div>

      <PanelCard title="知识图谱" icon="🕸">
        {!selectedId ? (
          <Empty hint="选个角色看看图" />
        ) : (
          <div className="space-y-2 text-sm">
            <div className="flex items-center justify-between rounded-xl bg-pink-50/70 px-3 py-2">
              <span className="text-muted-foreground text-xs">节点</span>
              <span className="text-base font-semibold">{graph.data?.nodes?.length ?? 0}</span>
            </div>
            <div className="flex items-center justify-between rounded-xl bg-orange-50/70 px-3 py-2">
              <span className="text-muted-foreground text-xs">关系</span>
              <span className="text-base font-semibold">{graph.data?.edges?.length ?? 0}</span>
            </div>
            <Link href={`/characters/${selectedId}/graph`}>
              <Button variant="ghost" size="sm" className="mt-1 h-8 w-full rounded-full text-xs">
                打开图谱 →
              </Button>
            </Link>
          </div>
        )}
      </PanelCard>

      <PanelCard title="最近消费" icon="📒">
        {(ledger.data?.length ?? 0) === 0 ? (
          <Empty hint="还没有消费记录" />
        ) : (
          <ul className="space-y-1.5">
            {(ledger.data || []).slice(0, 6).map((row: any) => (
              <li key={row.id} className="flex items-center justify-between rounded-xl bg-white/50 px-3 py-2 text-xs">
                <span className="truncate text-muted-foreground">{row.action}</span>
                <span className={row.credits_delta < 0 ? "text-rose-600" : "text-emerald-600"}>
                  {row.credits_delta > 0 ? `+${row.credits_delta}` : row.credits_delta}
                </span>
              </li>
            ))}
          </ul>
        )}
      </PanelCard>
    </aside>
  );
}

function PanelCard({
  title,
  icon,
  children,
  action,
}: {
  title: string;
  icon: string;
  children: React.ReactNode;
  action?: React.ReactNode;
}) {
  return (
    <div className="glass-card relative p-5">
      <div className="mb-3 flex items-center gap-2">
        <span className="text-base">{icon}</span>
        <h3 className="text-sm font-semibold tracking-tight">{title}</h3>
        {action && <div className="ml-auto">{action}</div>}
      </div>
      {children}
    </div>
  );
}

function Empty({ hint }: { hint: string }) {
  return <p className="rounded-xl bg-white/40 p-3 text-xs text-muted-foreground">{hint}</p>;
}
