"use client";

import { useMemo } from "react";
import { GraphCanvas } from "@/components/graph-canvas";
import { useGraphOverview } from "@/lib/queries";

interface Node {
  _key?: string;
  _id?: string;
  entity_type?: string;
  canonical_name?: string;
  aliases?: string[];
  confidence?: number;
}

const TYPE_META: Record<string, { label: string; icon: string; color: string }> = {
  person: { label: "人物", icon: "👤", color: "from-rose-100 to-pink-100 text-rose-700" },
  place: { label: "地点", icon: "📍", color: "from-amber-100 to-orange-100 text-amber-700" },
  event: { label: "事件", icon: "📅", color: "from-violet-100 to-purple-100 text-violet-700" },
  emotion: { label: "情绪", icon: "💗", color: "from-pink-100 to-rose-100 text-pink-700" },
  phrase: { label: "口头禅 / 短语", icon: "💬", color: "from-sky-100 to-blue-100 text-sky-700" },
  speech_habits: { label: "语言习惯", icon: "🗨", color: "from-cyan-100 to-sky-100 text-cyan-700" },
  memory_chunks: { label: "记忆块", icon: "🧠", color: "from-emerald-100 to-teal-100 text-emerald-700" },
};

export default function GraphPage({ params }: { params: { id: string } }) {
  const { id } = params;
  const { data, isLoading } = useGraphOverview(id);

  const grouped = useMemo(() => {
    const map = new Map<string, Node[]>();
    for (const n of (data?.nodes || []) as Node[]) {
      const key = n.entity_type || (n._id?.split("/")[0] ?? "other");
      if (!map.has(key)) map.set(key, []);
      map.get(key)!.push(n);
    }
    const order = Object.keys(TYPE_META);
    return Array.from(map.entries()).sort(([a], [b]) => {
      const ai = order.indexOf(a);
      const bi = order.indexOf(b);
      if (ai === -1 && bi === -1) return a.localeCompare(b);
      if (ai === -1) return 1;
      if (bi === -1) return -1;
      return ai - bi;
    });
  }, [data]);

  if (isLoading) return <p className="text-sm text-muted-foreground">加载中…</p>;
  if (data?.error) {
    return <p className="rounded-xl bg-rose-50 p-3 text-sm text-rose-600">{data.error}</p>;
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold tracking-tight">关系图谱</h2>
          <p className="text-xs text-muted-foreground">
            {data?.nodes?.length || 0} 节点 · {data?.edges?.length || 0} 关系
          </p>
        </div>
      </div>

      <div className="glass-card p-3">
        <GraphCanvas data={data} />
      </div>

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {grouped.map(([type, nodes]) => {
          const meta = TYPE_META[type] || { label: type, icon: "✦", color: "from-slate-100 to-slate-50 text-slate-700" };
          return (
            <div key={type} className="glass-card p-5">
              <div className="mb-3 flex items-center gap-2">
                <span className="text-base">{meta.icon}</span>
                <h3 className="text-sm font-semibold tracking-tight">{meta.label}</h3>
                <span className={`ml-auto rounded-full bg-gradient-to-r ${meta.color} px-2 py-0.5 text-[10px] font-medium`}>
                  {nodes.length}
                </span>
              </div>
              <ul className="space-y-1.5">
                {nodes.slice(0, 30).map((n) => (
                  <li
                    key={n._key || n._id}
                    className="rounded-xl bg-white/60 px-3 py-2 text-sm"
                  >
                    <div className="font-medium text-foreground">
                      {n.canonical_name || n._key?.slice(0, 8) || "—"}
                    </div>
                    {n.aliases && n.aliases.length > 0 && (
                      <div className="mt-0.5 flex flex-wrap gap-1">
                        {n.aliases.slice(0, 4).map((a, i) => (
                          <span
                            key={i}
                            className="rounded-full bg-rose-50 px-1.5 py-0.5 text-[10px] text-rose-600"
                          >
                            {a}
                          </span>
                        ))}
                      </div>
                    )}
                  </li>
                ))}
                {nodes.length > 30 && (
                  <li className="text-center text-[11px] text-muted-foreground">
                    还有 {nodes.length - 30} 个未显示
                  </li>
                )}
              </ul>
            </div>
          );
        })}
        {grouped.length === 0 && (
          <div className="glass-card p-8 text-center text-sm text-muted-foreground md:col-span-2 xl:col-span-3">
            暂无图谱节点。先到「构建」生成 profile，会同时建图。
          </div>
        )}
      </div>
    </div>
  );
}
