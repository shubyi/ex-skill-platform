"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Textarea } from "@/components/ui/input";
import { apiFetch } from "@/lib/api";
import { useCorrections, useCreateCorrection } from "@/lib/queries";

export default function CorrectionsPage({ params }: { params: { id: string } }) {
  const { id } = params;
  const { data, refetch } = useCorrections(id);
  const create = useCreateCorrection(id);
  const [feedback, setFeedback] = useState("");

  const onSubmit = async () => {
    if (!feedback.trim()) return;
    await create.mutateAsync({ user_feedback: feedback });
    setFeedback("");
  };

  const onDelete = async (cid: string) => {
    await apiFetch(`/characters/${id}/corrections/${cid}`, { method: "DELETE" });
    refetch();
  };

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>新增纠偏</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <Textarea
            rows={4}
            value={feedback}
            onChange={(e) => setFeedback(e.target.value)}
            placeholder="例如：ta 不会用『亲爱的』开头，会直接喊我名字"
          />
          <div>
            <Button onClick={onSubmit} disabled={create.isPending}>
              提交
            </Button>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>已有规则</CardTitle>
        </CardHeader>
        <CardContent>
          {!data || data.length === 0 ? (
            <p className="text-sm text-muted-foreground">暂无</p>
          ) : (
            <ul className="space-y-2">
              {data.map((c: any) => (
                <li key={c.id} className="rounded-md border border-border p-3 text-sm">
                  <div className="flex items-center justify-between">
                    <span className="rounded-md bg-muted px-2 py-0.5 text-xs">{c.rule_type}</span>
                    <span className="text-xs text-muted-foreground">{c.status}</span>
                  </div>
                  <p className="mt-2 font-medium">{c.correction_rule || c.user_feedback}</p>
                  {c.original_assistant_message && (
                    <p className="mt-1 text-xs text-muted-foreground">
                      原回复：{c.original_assistant_message.slice(0, 120)}
                    </p>
                  )}
                  <div className="mt-2 text-right">
                    <Button size="sm" variant="ghost" onClick={() => onDelete(c.id)}>
                      移除
                    </Button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
