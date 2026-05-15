"use client";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useRollback, useVersions } from "@/lib/queries";

export default function VersionsPage({ params }: { params: { id: string } }) {
  const { id } = params;
  const { data } = useVersions(id);
  const rollback = useRollback(id);

  return (
    <Card>
      <CardHeader>
        <CardTitle>版本</CardTitle>
      </CardHeader>
      <CardContent>
        {!data || data.length === 0 ? (
          <p className="text-sm text-muted-foreground">暂无版本，先到「构建」生成 Persona / Memory。</p>
        ) : (
          <ul className="space-y-2">
            {data.map((v: any) => (
              <li
                key={v.id}
                className="flex items-center justify-between rounded-md border border-border p-3 text-sm"
              >
                <div>
                  <p className="font-medium">v{v.version}</p>
                  <p className="text-xs text-muted-foreground">
                    {v.change_summary || "—"} · {v.created_at}
                  </p>
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={rollback.isPending}
                  onClick={() => rollback.mutate(v.id)}
                >
                  回滚到此
                </Button>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
