"use client";

import { useState } from "react";
import Link from "next/link";
import { CHARACTER_TABS } from "@/components/character-nav";
import { MarkdownLite, splitSections } from "@/components/markdown-lite";
import { Button } from "@/components/ui/button";
import {
  useCharacter,
  useMemory,
  usePersona,
  useUpdateCharacter,
} from "@/lib/queries";

const STYLE_OPTIONS: {
  value: "auto" | "chat" | "novel";
  label: string;
  desc: string;
  icon: string;
}[] = [
  {
    value: "auto",
    label: "自动",
    icon: "✨",
    desc: "按素材类型自动判断：聊天记录 → 真人 ; 小说/百科 → 叙事",
  },
  {
    value: "chat",
    label: "真人聊天",
    icon: "💬",
    desc: "像微信发消息：第一人称、不加（动作）、不写心理旁白",
  },
  {
    value: "novel",
    label: "小说叙事",
    icon: "📖",
    desc: "允许（动作 / 神态 / 场景）描写，第三人称视角，类似剧本",
  },
];

export default function CharacterIndexPage({ params }: { params: { id: string } }) {
  const { id } = params;
  const character = useCharacter(id);
  const persona = usePersona(id);
  const memory = useMemory(id);
  const update = useUpdateCharacter(id);

  const currentStyle = (character.data?.response_style || "auto") as "auto" | "chat" | "novel";
  const [savingStyle, setSavingStyle] = useState<string | null>(null);

  const setStyle = async (value: "auto" | "chat" | "novel") => {
    if (value === currentStyle) return;
    setSavingStyle(value);
    try {
      await update.mutateAsync({ response_style: value });
    } finally {
      setSavingStyle(null);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold tracking-tight">角色概览</h2>
          <p className="text-xs text-muted-foreground">
            {character.data?.relationship_type || "未设关系"} ·{" "}
            状态 {character.data?.status || "—"}
          </p>
        </div>
        <Link href={`/chat/${id}`}>
          <Button className="rounded-full">💬 开始聊天</Button>
        </Link>
      </div>

      <div className="glass-card p-5">
        <div className="mb-3 flex items-center gap-2">
          <span className="text-base">🎨</span>
          <h3 className="text-sm font-semibold tracking-tight">回复风格</h3>
          <span className="ml-auto text-[11px] text-muted-foreground">
            立即生效，对所有对话适用
          </span>
        </div>
        <div className="grid gap-2 md:grid-cols-3">
          {STYLE_OPTIONS.map((opt) => {
            const active = currentStyle === opt.value;
            const saving = savingStyle === opt.value;
            return (
              <button
                key={opt.value}
                onClick={() => setStyle(opt.value)}
                disabled={saving}
                className={`relative flex flex-col gap-1 rounded-2xl border p-4 text-left transition ${
                  active
                    ? "border-rose-300 bg-gradient-to-br from-pink-50 to-orange-50 shadow-sm"
                    : "border-border/60 bg-white/60 hover:border-rose-200 hover:bg-white/80"
                } ${saving ? "opacity-60" : ""}`}
              >
                <div className="flex items-center gap-2">
                  <span className="text-lg">{opt.icon}</span>
                  <span className={`text-sm font-medium ${active ? "text-rose-700" : ""}`}>
                    {opt.label}
                  </span>
                  {active && (
                    <span className="ml-auto rounded-full bg-rose-500 px-1.5 py-0.5 text-[10px] font-medium text-white">
                      当前
                    </span>
                  )}
                </div>
                <p className="text-[11px] leading-relaxed text-muted-foreground">{opt.desc}</p>
              </button>
            );
          })}
        </div>
      </div>

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {CHARACTER_TABS.map((tab) => (
          <Link
            key={tab.href}
            href={`/characters/${id}/${tab.href}`}
            className="glass-card group flex items-center gap-3 p-4 transition hover:border-rose-200 hover:shadow-md"
          >
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-gradient-to-br from-pink-100 to-orange-50 text-xl">
              {tab.icon}
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium">{tab.label}</p>
              <p className="text-[11px] text-muted-foreground">
                {DESCRIPTIONS[tab.href] || ""}
              </p>
            </div>
            <span className="text-muted-foreground transition group-hover:translate-x-0.5 group-hover:text-rose-500">
              →
            </span>
          </Link>
        ))}
      </div>

      {persona.data?.markdown && (
        <div className="glass-card p-5">
          <div className="mb-3 flex items-center gap-2">
            <span className="text-base">🪄</span>
            <h3 className="text-sm font-semibold tracking-tight">人设速览</h3>
            <Link
              href={`/characters/${id}/persona`}
              className="ml-auto text-xs text-rose-500 hover:text-rose-700"
            >
              查看完整 →
            </Link>
          </div>
          <div className="scrollbar-thin max-h-[260px] overflow-y-auto pr-2">
            <MarkdownLite source={persona.data.markdown} />
          </div>
        </div>
      )}

      {memory.data?.markdown && (
        <div className="glass-card p-5">
          <div className="mb-3 flex items-center gap-2">
            <span className="text-base">📖</span>
            <h3 className="text-sm font-semibold tracking-tight">记忆速览</h3>
            <Link
              href={`/characters/${id}/memory`}
              className="ml-auto text-xs text-rose-500 hover:text-rose-700"
            >
              查看完整 →
            </Link>
          </div>
          <div className="scrollbar-thin max-h-[260px] overflow-y-auto pr-2">
            <MarkdownLite
              source={
                splitSections(memory.data.markdown).slice(0, 2).map((s) =>
                  `## ${s.heading}\n${s.body}`
                ).join("\n\n") || memory.data.markdown
              }
            />
          </div>
        </div>
      )}
    </div>
  );
}

const DESCRIPTIONS: Record<string, string> = {
  sources: "上传聊天记录 / 文档 / 口述",
  build: "切片 + embedding + 生成人格",
  memory: "时间线、关键事件、地点等",
  persona: "硬规则、说话风格、情绪",
  graph: "实体关系图谱",
  versions: "历史版本与回滚",
  corrections: "ta 不会这样说 - 纠偏规则",
  voice: "上传参考音频做音色克隆",
  bot: "接 QQ / 微信 / 飞书 / 钉钉",
};
