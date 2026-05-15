"use client";

import { AuthGuard } from "@/components/auth-guard";
import { TopBar } from "@/components/topbar";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { apiFetch } from "@/lib/api";
import { useCharacters } from "@/lib/queries";
import { useState } from "react";

export default function PrivacyPage() {
  const characters = useCharacters();
  const [busy, setBusy] = useState<string | null>(null);
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const [exportText, setExportText] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const deleteSources = async (id: string) => {
    setBusy(id);
    setError(null);
    setNotice(null);
    try {
      const res = await apiFetch<{ ok: boolean; deleted_sources: number }>(
        `/me/characters/${id}/sources`,
        { method: "DELETE" },
      );
      setNotice(`已删除 ${res.deleted_sources} 条素材`);
      setConfirmId(null);
      await characters.refetch();
    } catch (err: any) {
      setError(err?.message || "删除失败");
    } finally {
      setBusy(null);
    }
  };

  const exportData = async () => {
    setError(null);
    try {
      const data = await apiFetch("/me/export");
      setExportText(JSON.stringify(data, null, 2));
    } catch (err: any) {
      setError(err?.message || "导出失败");
    }
  };

  return (
    <AuthGuard>
      <TopBar />
      <main className="mx-auto max-w-3xl space-y-4 px-4 py-8">
        <Card>
          <CardHeader>
            <CardTitle>导出我的数据</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <Button onClick={exportData}>生成 JSON</Button>
            {exportText && (
              <pre className="max-h-80 overflow-auto rounded-md bg-muted p-2 text-xs">
                {exportText}
              </pre>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>删除原始素材</CardTitle>
          </CardHeader>
          <CardContent>
            {error && (
              <p className="mb-3 rounded-md bg-rose-50 px-3 py-2 text-sm text-rose-600">
                {error}
              </p>
            )}
            {notice && (
              <p className="mb-3 rounded-md bg-emerald-50 px-3 py-2 text-sm text-emerald-700">
                {notice}
              </p>
            )}
            {characters.isLoading ? (
              <p className="text-sm text-muted-foreground">加载角色中…</p>
            ) : !characters.data || characters.data.length === 0 ? (
              <p className="text-sm text-muted-foreground">没有角色</p>
            ) : (
              <ul className="space-y-2 text-sm">
                {characters.data.map((c) => {
                  const isConfirming = confirmId === c.id;
                  const isBusy = busy === c.id;
                  return (
                    <li
                      key={c.id}
                      className="flex items-center justify-between gap-3 rounded-md border border-border p-2"
                    >
                      <span className="truncate">{c.display_name}</span>
                      {isConfirming ? (
                        <div className="flex shrink-0 items-center gap-2">
                          <span className="text-xs text-rose-600">确认删除全部素材？</span>
                          <Button
                            size="sm"
                            variant="destructive"
                            disabled={isBusy}
                            onClick={() => deleteSources(c.id)}
                          >
                            {isBusy ? "删除中…" : "确认"}
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={isBusy}
                            onClick={() => setConfirmId(null)}
                          >
                            取消
                          </Button>
                        </div>
                      ) : (
                        <Button
                          size="sm"
                          variant="destructive"
                          disabled={isBusy}
                          onClick={() => {
                            setError(null);
                            setNotice(null);
                            setConfirmId(c.id);
                          }}
                        >
                          删除素材
                        </Button>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </CardContent>
        </Card>
      </main>
    </AuthGuard>
  );
}
