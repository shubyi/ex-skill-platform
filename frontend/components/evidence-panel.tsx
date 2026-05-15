"use client";

import { useState } from "react";

interface EvidenceItem {
  memory_chunk_id?: string;
  title?: string;
  content?: string;
  vector_similarity?: number;
  rerank_score?: number;
}

const PREVIEW_CHARS = 140;

function scoreColor(score: number | undefined): string {
  if (score == null) return "bg-slate-100 text-slate-600";
  if (score >= 0.6) return "bg-emerald-100 text-emerald-700";
  if (score >= 0.3) return "bg-amber-100 text-amber-700";
  return "bg-rose-100 text-rose-700";
}

function ScoreBadge({ label, value }: { label: string; value: number | undefined }) {
  if (value == null) return null;
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-1.5 py-0.5 text-[10px] font-medium ${scoreColor(value)}`}
      title={`${label}: ${value.toFixed(4)}`}
    >
      <span className="opacity-70">{label}</span>
      <span className="font-mono">{value.toFixed(2)}</span>
    </span>
  );
}

function EvidenceCard({ item, rank }: { item: EvidenceItem; rank: number }) {
  const [expanded, setExpanded] = useState(false);
  const content = item.content || "";
  const isLong = content.length > PREVIEW_CHARS;
  const display = expanded || !isLong ? content : content.slice(0, PREVIEW_CHARS) + "…";

  return (
    <div className="group rounded-xl border border-border/60 bg-white/70 p-3 shadow-sm transition hover:border-rose-200 hover:shadow-md">
      <div className="mb-2 flex items-center gap-2">
        <span
          className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[10px] font-semibold ${
            rank === 1
              ? "bg-gradient-to-br from-rose-400 to-orange-300 text-white shadow"
              : rank <= 3
                ? "bg-rose-50 text-rose-700"
                : "bg-slate-50 text-slate-600"
          }`}
        >
          {rank}
        </span>
        {item.title && (
          <p className="min-w-0 flex-1 truncate text-xs font-medium text-foreground/90">
            {item.title}
          </p>
        )}
        <div className="ml-auto flex shrink-0 items-center gap-1">
          <ScoreBadge label="rerank" value={item.rerank_score} />
          <ScoreBadge label="sim" value={item.vector_similarity} />
        </div>
      </div>
      <p className="whitespace-pre-wrap break-words text-xs leading-relaxed text-foreground/80">
        {display}
      </p>
      {isLong && (
        <button
          onClick={() => setExpanded((v) => !v)}
          className="mt-1 text-[11px] text-rose-500 hover:text-rose-700"
        >
          {expanded ? "收起" : "展开全文"}
        </button>
      )}
      {item.memory_chunk_id && (
        <p className="mt-1 truncate font-mono text-[10px] text-muted-foreground/60">
          chunk {item.memory_chunk_id.slice(0, 8)}
        </p>
      )}
    </div>
  );
}

export function EvidencePanel({ items }: { items: EvidenceItem[] }) {
  if (!items?.length) {
    return (
      <div className="rounded-xl border border-dashed border-border/60 bg-white/40 p-4 text-center">
        <p className="text-2xl opacity-30">🔍</p>
        <p className="mt-1 text-xs text-muted-foreground">本轮未检索到相关记忆</p>
      </div>
    );
  }
  return (
    <div className="space-y-2">
      <p className="px-1 text-[11px] text-muted-foreground">
        共 {items.length} 条 · 按相关性排序
      </p>
      {items.map((item, idx) => (
        <EvidenceCard key={item.memory_chunk_id || idx} item={item} rank={idx + 1} />
      ))}
    </div>
  );
}
