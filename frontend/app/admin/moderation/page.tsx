"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

interface Event {
  id: string;
  user_id: string | null;
  character_id: string | null;
  object_type: string;
  object_id: string | null;
  risk_type: string;
  severity: string;
  decision: string;
  details: Record<string, unknown>;
  created_at: string | null;
}

const SEVERITY_COLORS: Record<string, string> = {
  low: "bg-slate-100 text-slate-700",
  medium: "bg-amber-100 text-amber-700",
  high: "bg-rose-100 text-rose-700",
  critical: "bg-rose-200 text-rose-900",
};

export default function AdminModerationPage() {
  const [events, setEvents] = useState<Event[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const res = await apiFetch<Event[]>("/admin/moderation-events");
        setEvents(res);
      } catch (err: any) {
        setError(err?.message || "加载失败");
      }
    })();
  }, []);

  return (
    <section className="space-y-4">
      {error && (
        <p className="rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-600">{error}</p>
      )}
      <div className="overflow-hidden rounded-2xl border border-white/60 bg-white/70 shadow-sm backdrop-blur">
        <table className="w-full text-sm">
          <thead className="bg-white/80 text-left text-xs uppercase tracking-wide text-muted-foreground">
            <tr>
              <th className="px-4 py-3">时间</th>
              <th className="px-4 py-3">类型</th>
              <th className="px-4 py-3">风险</th>
              <th className="px-4 py-3">严重度</th>
              <th className="px-4 py-3">决定</th>
              <th className="px-4 py-3">用户</th>
              <th className="px-4 py-3">详情</th>
            </tr>
          </thead>
          <tbody>
            {events.map((e) => (
              <tr key={e.id} className="border-t border-white/60 align-top">
                <td className="px-4 py-3 text-xs text-muted-foreground">
                  {e.created_at ? new Date(e.created_at).toLocaleString() : "-"}
                </td>
                <td className="px-4 py-3 font-mono text-xs">{e.object_type}</td>
                <td className="px-4 py-3 text-xs">{e.risk_type}</td>
                <td className="px-4 py-3">
                  <span
                    className={`rounded-full px-2 py-0.5 text-xs ${
                      SEVERITY_COLORS[e.severity] || "bg-slate-100"
                    }`}
                  >
                    {e.severity}
                  </span>
                </td>
                <td className="px-4 py-3 text-xs">{e.decision}</td>
                <td className="px-4 py-3 text-xs text-muted-foreground">
                  {e.user_id?.slice(0, 8) || "-"}
                </td>
                <td className="px-4 py-3">
                  <pre className="max-w-md overflow-x-auto whitespace-pre-wrap break-all text-[11px] text-muted-foreground">
                    {Object.keys(e.details).length ? JSON.stringify(e.details, null, 2) : "-"}
                  </pre>
                </td>
              </tr>
            ))}
            {events.length === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-muted-foreground">
                  暂无记录
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
