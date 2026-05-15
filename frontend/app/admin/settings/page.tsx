"use client";

import { useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input, Label } from "@/components/ui/input";

interface SettingItem {
  key: string;
  label: string;
  description: string;
  category: string;
  type: "int" | "float" | "str";
  min: number | null;
  max: number | null;
  default: number | string;
  value: number | string;
  overridden: boolean;
}

const CATEGORY_LABELS: Record<string, { label: string; icon: string }> = {
  providers: { label: "模型 Provider 路由", icon: "🔌" },
  chat: { label: "聊天 & 摘要", icon: "💬" },
  rag: { label: "检索 (RAG)", icon: "🔍" },
  billing: { label: "Credits / 计费", icon: "💎" },
};

interface ProviderInfo {
  name: string;
  label: string;
  base_url: string;
  configured: boolean;
  supports: string[];
}

export default function AdminSettingsPage() {
  const [items, setItems] = useState<SettingItem[]>([]);
  const [providers, setProviders] = useState<ProviderInfo[]>([]);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedAt, setSavedAt] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const [s, p] = await Promise.all([
        apiFetch<{ items: SettingItem[] }>("/admin/settings"),
        apiFetch<ProviderInfo[]>("/admin/providers"),
      ]);
      setItems(s.items);
      setProviders(p);
      setDraft({});
    } catch (err: any) {
      setError(err?.message || "加载失败");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const grouped = useMemo(() => {
    const map = new Map<string, SettingItem[]>();
    for (const it of items) {
      if (!map.has(it.category)) map.set(it.category, []);
      map.get(it.category)!.push(it);
    }
    return Array.from(map.entries());
  }, [items]);

  const onChange = (key: string, raw: string) => {
    setDraft((d) => ({ ...d, [key]: raw }));
  };

  const dirtyEntries = Object.entries(draft).filter(([k, v]) => {
    const it = items.find((x) => x.key === k);
    if (!it) return false;
    return String(it.value) !== v;
  });

  const save = async () => {
    if (dirtyEntries.length === 0) return;
    setError(null);
    const updates: Record<string, number | string> = {};
    for (const [k, v] of dirtyEntries) {
      const it = items.find((x) => x.key === k)!;
      if (it.type === "int") updates[k] = parseInt(v, 10);
      else if (it.type === "float") updates[k] = parseFloat(v);
      else updates[k] = v;
    }
    try {
      await apiFetch("/admin/settings", { method: "PATCH", body: { updates } });
      setSavedAt(new Date().toLocaleTimeString());
      await load();
    } catch (err: any) {
      setError(err?.message || "保存失败");
    }
  };

  const reset = async (key: string) => {
    try {
      await apiFetch(`/admin/settings/${key}`, { method: "DELETE" });
      await load();
    } catch (err: any) {
      setError(err?.message || "重置失败");
    }
  };

  return (
    <section className="space-y-4">
      <div className="flex items-center gap-3">
        <p className="text-sm text-muted-foreground">
          这些参数立即生效，不需要重启服务。环境变量是默认值，可在此覆盖。
        </p>
        <div className="ml-auto flex items-center gap-2">
          {savedAt && (
            <span className="text-xs text-emerald-600">已保存 · {savedAt}</span>
          )}
          <Button
            onClick={save}
            disabled={dirtyEntries.length === 0}
            className="rounded-full"
          >
            {dirtyEntries.length > 0 ? `保存 ${dirtyEntries.length} 项修改` : "保存"}
          </Button>
        </div>
      </div>

      {error && (
        <p className="rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-600">{error}</p>
      )}

      {loading && items.length === 0 && (
        <p className="text-sm text-muted-foreground">加载中…</p>
      )}

      {providers.length > 0 && (
        <div className="glass-card p-5">
          <div className="mb-3 flex items-center gap-2">
            <span className="text-base">🔑</span>
            <h3 className="text-sm font-semibold tracking-tight">已知 Provider 状态</h3>
            <span className="ml-auto text-[11px] text-muted-foreground">
              API key 通过环境变量配置（如 MIMO_API_KEY）
            </span>
          </div>
          <div className="grid gap-2 md:grid-cols-2">
            {providers.map((p) => (
              <div
                key={p.name}
                className={`flex items-center gap-2 rounded-xl border px-3 py-2 ${
                  p.configured
                    ? "border-emerald-200/70 bg-emerald-50/50"
                    : "border-border/60 bg-white/40"
                }`}
              >
                <span
                  className={`h-2 w-2 shrink-0 rounded-full ${
                    p.configured ? "bg-emerald-400" : "bg-slate-300"
                  }`}
                />
                <div className="min-w-0 flex-1">
                  <div className="flex items-baseline gap-2">
                    <span className="text-sm font-medium">{p.label}</span>
                    <code className="font-mono text-[10px] text-muted-foreground">{p.name}</code>
                  </div>
                  <div className="flex flex-wrap gap-1 mt-0.5">
                    {p.supports.map((s) => (
                      <span
                        key={s}
                        className="rounded-full bg-slate-100 px-1.5 py-0.5 text-[9px] text-slate-600"
                      >
                        {s}
                      </span>
                    ))}
                  </div>
                </div>
                <span
                  className={`shrink-0 text-[10px] font-medium ${
                    p.configured ? "text-emerald-700" : "text-muted-foreground"
                  }`}
                >
                  {p.configured ? "已配置" : "未配置"}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {grouped.map(([cat, list]) => {
        const meta = CATEGORY_LABELS[cat] || { label: cat, icon: "⚙" };
        return (
          <div key={cat} className="glass-card p-5">
            <div className="mb-4 flex items-center gap-2">
              <span className="text-base">{meta.icon}</span>
              <h3 className="text-sm font-semibold tracking-tight">{meta.label}</h3>
            </div>
            <div className="grid gap-4 md:grid-cols-2">
              {list.map((it) => {
                const draftVal = draft[it.key] ?? String(it.value);
                const isDirty = draftVal !== String(it.value);
                return (
                  <div key={it.key} className="space-y-1.5">
                    <div className="flex items-baseline justify-between gap-2">
                      <Label className="mb-0">
                        {it.label}
                        {it.overridden && (
                          <span className="ml-2 rounded-full bg-rose-100 px-1.5 py-0.5 text-[10px] font-medium text-rose-700">
                            已覆盖
                          </span>
                        )}
                        {isDirty && (
                          <span className="ml-2 rounded-full bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-700">
                            未保存
                          </span>
                        )}
                      </Label>
                      <code className="font-mono text-[10px] text-muted-foreground">{it.key}</code>
                    </div>
                    <div className="flex items-center gap-2">
                      {it.key.endsWith("_provider") ? (
                        <select
                          className="h-9 flex-1 rounded-md border border-border bg-background px-3 text-sm"
                          value={draftVal}
                          onChange={(e) => onChange(it.key, e.target.value)}
                        >
                          {providers.map((p) => (
                            <option key={p.name} value={p.name}>
                              {p.label} ({p.name}){p.configured ? "" : " · 未配置"}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <Input
                          type={it.type === "str" ? "text" : "number"}
                          step={it.type === "float" ? "0.01" : "1"}
                          min={it.min ?? undefined}
                          max={it.max ?? undefined}
                          value={draftVal}
                          onChange={(e) => onChange(it.key, e.target.value)}
                          className="flex-1"
                        />
                      )}
                      {it.overridden && (
                        <button
                          onClick={() => reset(it.key)}
                          className="shrink-0 rounded-md px-2 py-1 text-[11px] text-muted-foreground hover:bg-rose-50 hover:text-rose-600"
                          title={`重置为环境默认值 ${it.default}`}
                        >
                          ↺ 默认
                        </button>
                      )}
                    </div>
                    <p className="text-[11px] text-muted-foreground">
                      {it.description}
                      {it.min != null && it.max != null && (
                        <>
                          {" · "}
                          范围 {it.min}–{it.max}
                        </>
                      )}
                      {it.overridden && (
                        <>
                          {" · "}
                          默认 <code className="font-mono">{String(it.default)}</code>
                        </>
                      )}
                    </p>
                  </div>
                );
              })}
            </div>
          </div>
        );
      })}
    </section>
  );
}
