"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { AuthGuard } from "@/components/auth-guard";
import { TopBar } from "@/components/topbar";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { resolveAssetUrl } from "@/lib/api";
import { useCharacters, useCreateGroup } from "@/lib/queries";

export default function NewGroupPage() {
  const router = useRouter();
  const characters = useCharacters();
  const create = useCreateGroup();
  const [picked, setPicked] = useState<Record<string, number>>({}); // character_id → talkativeness
  const [title, setTitle] = useState("");
  const [topic, setTopic] = useState("");
  const [err, setErr] = useState<string | null>(null);

  const togglePick = (id: string) => {
    setPicked((m) => {
      const next = { ...m };
      if (id in next) delete next[id];
      else next[id] = 50;
      return next;
    });
  };

  const setTalk = (id: string, value: number) => {
    setPicked((m) => ({ ...m, [id]: value }));
  };

  const submit = async () => {
    setErr(null);
    const ids = Object.keys(picked);
    if (ids.length < 2) {
      setErr("至少选 2 个角色");
      return;
    }
    if (ids.length > 6) {
      setErr("最多 6 个");
      return;
    }
    try {
      const r = await create.mutateAsync({
        character_ids: ids,
        title: title.trim() || undefined,
        topic: topic.trim() || undefined,
        talkativeness: picked,
      });
      router.push(`/chat/group/${r.id}`);
    } catch (e: any) {
      setErr(e?.message || "创建失败");
    }
  };

  const items = characters.data || [];
  const pickedCount = Object.keys(picked).length;

  return (
    <AuthGuard>
      <div className="min-h-screen bg-gradient-to-br from-pink-50 via-orange-50 to-rose-50">
        <TopBar />
        <main className="mx-auto max-w-3xl px-6 py-6">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">新建群聊</CardTitle>
            </CardHeader>
            <CardContent className="space-y-5">
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="text-xs">
                  <span className="mb-1 block text-muted-foreground">群标题（可选）</span>
                  <input
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                    maxLength={100}
                    placeholder="如：闺蜜局 / 家庭群"
                    className="h-9 w-full rounded-lg border border-border/60 bg-white px-3 text-sm"
                  />
                </label>
                <label className="text-xs">
                  <span className="mb-1 block text-muted-foreground">话题（可选，给模型一个开场基调）</span>
                  <input
                    value={topic}
                    onChange={(e) => setTopic(e.target.value)}
                    maxLength={120}
                    placeholder="如：周末出行 / 吐槽工作"
                    className="h-9 w-full rounded-lg border border-border/60 bg-white px-3 text-sm"
                  />
                </label>
              </div>

              <div>
                <p className="mb-2 text-xs text-muted-foreground">
                  选 2-6 个角色（已选 {pickedCount}）。Talkativeness 决定该角色被自动选中发言的倾向（0=只在被 @ 时说话）。
                </p>
                <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {items.map((c) => {
                    const isPicked = c.id in picked;
                    return (
                      <li
                        key={c.id}
                        className={`rounded-2xl border p-3 transition ${
                          isPicked
                            ? "border-pink-300 bg-gradient-to-r from-pink-50 to-orange-50"
                            : "border-border/60 bg-white"
                        }`}
                      >
                        <button
                          onClick={() => togglePick(c.id)}
                          className="flex w-full items-center gap-2 text-left"
                        >
                          <span
                            className={`flex h-9 w-9 shrink-0 items-center justify-center overflow-hidden rounded-xl text-sm font-semibold text-white ${
                              isPicked
                                ? "bg-gradient-to-br from-pink-400 to-orange-300"
                                : "bg-gradient-to-br from-rose-300 to-amber-300"
                            }`}
                          >
                            {c.avatar_url ? (
                              // eslint-disable-next-line @next/next/no-img-element
                              <img
                                src={resolveAssetUrl(c.avatar_url) || c.avatar_url}
                                alt={c.display_name}
                                className="h-full w-full object-cover"
                              />
                            ) : (
                              c.display_name.slice(0, 1)
                            )}
                          </span>
                          <span className="min-w-0 flex-1">
                            <span className="block truncate text-sm font-medium">
                              {c.display_name}
                            </span>
                            <span className="block truncate text-xs text-muted-foreground">
                              {c.relationship_type || "未设关系"}
                            </span>
                          </span>
                          <span
                            className={`text-xs ${
                              isPicked ? "text-rose-600" : "text-muted-foreground"
                            }`}
                          >
                            {isPicked ? "✓ 已选" : "+"}
                          </span>
                        </button>
                        {isPicked && (
                          <div className="mt-2 flex items-center gap-2 text-[11px]">
                            <span className="text-muted-foreground">话痨度</span>
                            <input
                              type="range"
                              min={0}
                              max={100}
                              step={5}
                              value={picked[c.id]}
                              onChange={(e) => setTalk(c.id, parseInt(e.target.value, 10))}
                              className="flex-1"
                            />
                            <span className="w-8 text-right tabular-nums">{picked[c.id]}</span>
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              </div>

              {err && <p className="text-sm text-rose-600">{err}</p>}

              <div className="flex justify-end gap-2">
                <Button variant="outline" onClick={() => router.push("/dashboard")}>
                  取消
                </Button>
                <Button onClick={submit} disabled={create.isPending || pickedCount < 2}>
                  {create.isPending ? "创建中…" : "创建并进入群聊"}
                </Button>
              </div>
            </CardContent>
          </Card>
        </main>
      </div>
    </AuthGuard>
  );
}
