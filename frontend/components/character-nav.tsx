"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";

/** Single source of truth for character feature tabs. Used by:
 *  - this sidebar (full vertical nav)
 *  - dashboard secondary row (compact horizontal pills)
 *  Keeping one list ensures the two always stay in sync. */
export interface CharacterTab {
  href: string;
  label: string;
  icon: string;
  /** Top-level "primary action" rendered prominently on the dashboard. */
  primary?: boolean;
}

export const CHARACTER_TABS: CharacterTab[] = [
  { href: "sources", label: "素材", icon: "📥", primary: true },
  { href: "build", label: "构建", icon: "⚙", primary: true },
  { href: "memory", label: "记忆", icon: "📖" },
  { href: "persona", label: "人设", icon: "🪄" },
  { href: "graph", label: "关系图", icon: "🕸" },
  { href: "versions", label: "版本", icon: "⏱" },
  { href: "corrections", label: "纠偏", icon: "✎" },
  { href: "voice", label: "音色", icon: "🎤" },
  { href: "stickers", label: "表情包", icon: "🐸" },
  { href: "bot", label: "机器人", icon: "🤖" },
];

const TABS = CHARACTER_TABS;

export function CharacterNav({ characterId }: { characterId: string }) {
  const pathname = usePathname();
  return (
    <aside className="glass-card flex w-52 shrink-0 flex-col p-3">
      <Link
        href={`/chat/${characterId}`}
        className="mb-3 flex items-center justify-center gap-2 rounded-2xl bg-gradient-to-r from-pink-400 via-rose-400 to-orange-300 px-4 py-2.5 text-sm font-medium text-white shadow-md transition hover:shadow-lg"
      >
        <span>💬</span> 进入聊天
      </Link>
      <Link
        href="/dashboard"
        className="mb-2 block rounded-xl px-3 py-1.5 text-xs text-muted-foreground transition hover:bg-white/60 hover:text-foreground"
      >
        ← 返回面板
      </Link>
      <nav className="flex flex-col gap-1">
        {TABS.map((tab) => {
          const href = `/characters/${characterId}/${tab.href}`;
          const active = pathname?.startsWith(href);
          return (
            <Link
              key={tab.href}
              href={href}
              className={cn(
                "flex items-center gap-2 rounded-xl px-3 py-2 text-sm transition",
                active
                  ? "bg-gradient-to-r from-pink-100 to-orange-50 text-rose-700 shadow-sm"
                  : "text-muted-foreground hover:bg-white/60 hover:text-foreground",
              )}
            >
              <span className="text-base">{tab.icon}</span>
              <span>{tab.label}</span>
            </Link>
          );
        })}
      </nav>
    </aside>
  );
}
