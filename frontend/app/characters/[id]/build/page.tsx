"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useJob, useTriggerBuild } from "@/lib/queries";

function Step({
  characterId,
  kind,
  title,
  description,
}: {
  characterId: string;
  kind: "memory-chunks" | "embeddings" | "profile";
  title: string;
  description: string;
}) {
  const trigger = useTriggerBuild(characterId, kind);
  const [jobId, setJobId] = useState<string | undefined>();
  const job = useJob(jobId);

  const run = async () => {
    const res = await trigger.mutateAsync();
    setJobId(res.job_id);
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        <p className="mt-1 text-xs text-muted-foreground">{description}</p>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex items-center gap-3">
          <Button onClick={run} disabled={trigger.isPending || (job.data?.state === "running")}>
            {job.data?.state === "running" ? "运行中…" : "执行"}
          </Button>
          {job.data && (
            <span className="rounded-md bg-muted px-2 py-1 text-xs">
              {job.data.state} · {job.data.progress}%
            </span>
          )}
        </div>
        {job.data?.error && <p className="text-xs text-destructive">{job.data.error}</p>}
        {job.data?.result && (
          <pre className="max-h-48 overflow-auto rounded-md bg-muted p-2 text-xs">
            {JSON.stringify(job.data.result, null, 2)}
          </pre>
        )}
      </CardContent>
    </Card>
  );
}

export default function BuildPage({ params }: { params: { id: string } }) {
  const { id } = params;
  return (
    <div className="space-y-4">
      <Step
        characterId={id}
        kind="memory-chunks"
        title="① 切分记忆块"
        description="把素材切成可检索的 chunk，写入 PostgreSQL。"
      />
      <Step
        characterId={id}
        kind="embeddings"
        title="② 生成向量并写 ArangoDB"
        description="对未嵌入的 chunk 调用 SiliconFlow embedding（按 chunk 扣 1 credit）。"
      />
      <Step
        characterId={id}
        kind="profile"
        title="③ 生成 Persona / Memory"
        description="基于素材生成人设与关系记忆，并构建关系图（每次扣 5 credits）。"
      />
    </div>
  );
}
