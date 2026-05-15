"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

interface AuditLog {
  id: string;
  user_id: string | null;
  character_id: string | null;
  action: string;
  ip_address: string | null;
  user_agent: string | null;
  metadata: Record<string, unknown>;
  created_at: string | null;
}

export default function AdminAuditPage() {
  const [logs, setLogs] = useState<AuditLog[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    (async () => {
      setLoading(true);
      try {
        const res = await apiFetch<AuditLog[]>("/admin/audit-logs");
        setLogs(res);
      } catch (err: any) {
        setError(err?.message || "加载失败");
      } finally {
        setLoading(false);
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
              <th className="px-4 py-3">操作</th>
              <th className="px-4 py-3">用户</th>
              <th className="px-4 py-3">IP</th>
              <th className="px-4 py-3">详情</th>
            </tr>
          </thead>
          <tbody>
            {logs.map((log) => (
              <tr key={log.id} className="border-t border-white/60 align-top">
                <td className="px-4 py-3 text-xs text-muted-foreground">
                  {log.created_at ? new Date(log.created_at).toLocaleString() : "-"}
                </td>
                <td className="px-4 py-3 font-mono text-xs">{log.action}</td>
                <td className="px-4 py-3 text-xs text-muted-foreground">
                  {log.user_id?.slice(0, 8) || "-"}
                </td>
                <td className="px-4 py-3 text-xs">{log.ip_address || "-"}</td>
                <td className="px-4 py-3">
                  <pre className="max-w-md overflow-x-auto whitespace-pre-wrap break-all text-[11px] text-muted-foreground">
                    {Object.keys(log.metadata).length ? JSON.stringify(log.metadata, null, 2) : "-"}
                  </pre>
                </td>
              </tr>
            ))}
            {logs.length === 0 && !loading && (
              <tr>
                <td colSpan={5} className="px-4 py-8 text-center text-muted-foreground">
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
