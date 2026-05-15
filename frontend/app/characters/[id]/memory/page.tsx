"use client";

import { useMemory } from "@/lib/queries";
import { MarkdownLite, splitSections } from "@/components/markdown-lite";

interface TimelineItem {
  time?: string;
  title?: string;
  name?: string;
  summary?: string;
  description?: string;
}
interface EventItem {
  title?: string;
  name?: string;
  summary?: string;
  description?: string;
  significance?: string;
}
interface PlaceItem {
  name?: string;
  significance?: string;
  summary?: string;
}
interface JokeItem {
  phrase?: string;
  title?: string;
  context?: string;
  summary?: string;
}
interface ConflictItem {
  trigger?: string;
  pattern?: string;
  summary?: string;
}

const FALLBACK_ICON_MAP: Record<string, string> = {
  "时间线": "⏳",
  "Timeline": "⏳",
  "共同经历": "🤝",
  "关键事件": "✨",
  "key events": "✨",
  "地点": "📍",
  "places": "📍",
  "Inside Jokes": "🃏",
  "口头禅": "🃏",
  "争吵模式": "⚔",
  "冲突": "⚔",
  "甜蜜瞬间": "💝",
  "亲密": "💝",
  "证据不足": "❓",
};

function pickFallbackIcon(heading: string): string {
  for (const key of Object.keys(FALLBACK_ICON_MAP)) {
    if (heading.toLowerCase().includes(key.toLowerCase())) return FALLBACK_ICON_MAP[key];
  }
  return "✦";
}

function isSpecialHeading(h: string): boolean {
  return /(证据不足|缺失|missing|todo)/i.test(h);
}

function PanelCard({
  title,
  icon,
  children,
  variant,
}: {
  title: string;
  icon: string;
  children: React.ReactNode;
  variant?: "default" | "warn";
}) {
  return (
    <div
      className={
        variant === "warn"
          ? "glass-card border-amber-200/70 bg-amber-50/60 p-5"
          : "glass-card p-5"
      }
    >
      <div className="mb-3 flex items-center gap-2">
        <span className="text-base">{icon}</span>
        <h3
          className={`text-sm font-semibold tracking-tight ${variant === "warn" ? "text-amber-700" : ""}`}
        >
          {title}
        </h3>
      </div>
      {children}
    </div>
  );
}

function Empty() {
  return <p className="text-sm text-muted-foreground">证据不足</p>;
}

export default function MemoryPage({ params }: { params: { id: string } }) {
  const { id } = params;
  const { data, isLoading } = useMemory(id);

  if (isLoading) return <p className="text-sm text-muted-foreground">加载中…</p>;
  if (!data || !data.markdown) {
    return (
      <div className="glass-card p-8 text-center text-sm text-muted-foreground">
        暂无关系记忆，请先到「构建」生成。
      </div>
    );
  }

  const timeline: TimelineItem[] = data.timeline || [];
  const keyEvents: EventItem[] = data.key_events || [];
  const places: PlaceItem[] = data.places || [];
  const insideJokes: JokeItem[] = data.inside_jokes || [];
  const conflicts: ConflictItem[] = data.conflict_patterns || [];
  const sweets: EventItem[] = data.sweet_moments || [];

  const hasStructured =
    timeline.length +
      keyEvents.length +
      places.length +
      insideJokes.length +
      conflicts.length +
      sweets.length >
    0;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold tracking-tight">关系记忆</h2>
          <p className="text-xs text-muted-foreground">版本 v{data.version}</p>
        </div>
      </div>

      {hasStructured ? (
        <div className="grid items-start gap-4 md:grid-cols-2">
          <PanelCard title="时间线" icon="⏳">
            {timeline.length === 0 ? (
              <Empty />
            ) : (
              <ol className="space-y-3">
                {timeline.map((ev, i) => (
                  <li key={i} className="relative pl-5">
                    <span className="absolute left-0 top-1.5 flex h-2 w-2 rounded-full bg-gradient-to-br from-pink-400 to-orange-300" />
                    <div className="text-sm font-medium">
                      {ev.title || ev.name || `事件 ${i + 1}`}
                      {ev.time && (
                        <span className="ml-2 text-[11px] font-normal text-muted-foreground">
                          {ev.time}
                        </span>
                      )}
                    </div>
                    {(ev.summary || ev.description) && (
                      <p className="mt-0.5 text-xs text-foreground/80">
                        {ev.summary || ev.description}
                      </p>
                    )}
                  </li>
                ))}
              </ol>
            )}
          </PanelCard>

          <PanelCard title="关键事件" icon="✨">
            {keyEvents.length === 0 ? (
              <Empty />
            ) : (
              <ul className="space-y-2">
                {keyEvents.map((ev, i) => (
                  <li key={i} className="rounded-xl bg-white/60 px-3 py-2">
                    <div className="text-sm font-medium">{ev.title || ev.name || "—"}</div>
                    {(ev.summary || ev.description) && (
                      <p className="mt-0.5 text-xs text-foreground/80">
                        {ev.summary || ev.description}
                      </p>
                    )}
                    {ev.significance && (
                      <p className="mt-1 text-[11px] text-rose-600">⌁ {ev.significance}</p>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </PanelCard>

          <PanelCard title="地点" icon="📍">
            {places.length === 0 ? (
              <Empty />
            ) : (
              <ul className="space-y-1.5">
                {places.map((p, i) => (
                  <li key={i} className="flex items-start gap-2 text-sm">
                    <span className="mt-0.5 shrink-0 rounded-full bg-amber-100 px-1.5 py-0.5 text-[10px] text-amber-700">
                      {p.name || "—"}
                    </span>
                    <span className="text-foreground/85">{p.significance || p.summary || ""}</span>
                  </li>
                ))}
              </ul>
            )}
          </PanelCard>

          <PanelCard title="Inside Jokes" icon="🃏">
            {insideJokes.length === 0 ? (
              <Empty />
            ) : (
              <ul className="space-y-2">
                {insideJokes.map((j, i) => (
                  <li key={i} className="rounded-xl bg-rose-50/60 px-3 py-2">
                    <div className="text-sm font-semibold text-rose-700">
                      "{j.phrase || j.title || "—"}"
                    </div>
                    {(j.context || j.summary) && (
                      <p className="mt-0.5 text-xs text-foreground/80">{j.context || j.summary}</p>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </PanelCard>

          <PanelCard title="争吵模式" icon="⚔">
            {conflicts.length === 0 ? (
              <Empty />
            ) : (
              <ul className="space-y-2">
                {conflicts.map((c, i) => (
                  <li key={i} className="text-sm">
                    <span className="rounded-full bg-orange-100 px-2 py-0.5 text-[11px] text-orange-700">
                      {c.trigger || "—"}
                    </span>
                    <span className="ml-2 text-muted-foreground">→</span>
                    <span className="ml-2 text-foreground/85">{c.pattern || c.summary || ""}</span>
                  </li>
                ))}
              </ul>
            )}
          </PanelCard>

          <PanelCard title="甜蜜瞬间" icon="💝">
            {sweets.length === 0 ? (
              <Empty />
            ) : (
              <ul className="space-y-2">
                {sweets.map((ev, i) => (
                  <li key={i} className="rounded-xl bg-pink-50/60 px-3 py-2">
                    <div className="text-sm font-medium">{ev.title || ev.name || "—"}</div>
                    {(ev.summary || ev.description) && (
                      <p className="mt-0.5 text-xs text-foreground/80">
                        {ev.summary || ev.description}
                      </p>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </PanelCard>
        </div>
      ) : (
        <div className="grid items-start gap-4 md:grid-cols-2">
          {splitSections(data.markdown).map((s, idx) => {
            const special = isSpecialHeading(s.heading);
            return (
              <PanelCard
                key={idx}
                title={s.heading}
                icon={pickFallbackIcon(s.heading)}
                variant={special ? "warn" : "default"}
              >
                <MarkdownLite source={s.body} />
              </PanelCard>
            );
          })}
        </div>
      )}
    </div>
  );
}
