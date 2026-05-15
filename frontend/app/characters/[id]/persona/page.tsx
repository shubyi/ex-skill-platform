"use client";

import { usePersona } from "@/lib/queries";
import { MarkdownLite, splitSections } from "@/components/markdown-lite";

const FIELD_LABELS: Record<string, string> = {
  display_name: "显示名",
  race_or_role: "种族 / 角色",
  appearance: "外貌",
  background: "背景",
  relationship_type: "关系",
  tone: "语气",
  habits: "习惯",
  examples: "示例台词",
  default_mood: "默认情绪",
  triggers: "触发点",
  expression: "表现方式",
  with_user: "与你",
  with_others: "与他人",
};

const SECTION_ICON: Record<string, string> = {
  identity: "🪪",
  speaking_style: "💬",
  emotional_patterns: "🌗",
  relationship_behavior: "💞",
};

const SECTION_TITLE: Record<string, string> = {
  identity: "身份",
  speaking_style: "说话风格",
  emotional_patterns: "情绪模式",
  relationship_behavior: "关系行为",
};

const FALLBACK_ICON_MAP: Record<string, string> = {
  "Layer 0": "🛡",
  "硬规则": "🛡",
  "身份": "🪪",
  "外貌": "👤",
  "说话风格": "💬",
  "情绪模式": "🌗",
  "关系行为": "💞",
  "禁止编造": "🚫",
  "禁忌": "🚫",
};

function pickFallbackIcon(heading: string): string {
  for (const key of Object.keys(FALLBACK_ICON_MAP)) {
    if (heading.includes(key)) return FALLBACK_ICON_MAP[key];
  }
  return "✦";
}

function isEmptyObject(o: any): boolean {
  return !o || typeof o !== "object" || Object.keys(o).length === 0;
}

function fieldLabel(key: string): string {
  return FIELD_LABELS[key] || key;
}

function FieldValue({ value }: { value: any }) {
  if (value == null || value === "") return <span className="text-muted-foreground">—</span>;
  if (Array.isArray(value)) {
    return (
      <ul className="ml-4 list-disc space-y-1 marker:text-rose-300">
        {value.map((v, i) => (
          <li key={i} className="text-sm">
            <FieldValue value={v} />
          </li>
        ))}
      </ul>
    );
  }
  if (typeof value === "object") {
    const entries = Object.entries(value);
    return (
      <dl className="space-y-1">
        {entries.map(([k, v]) => (
          <div key={k} className="flex flex-wrap gap-1 text-sm">
            <dt className="font-medium text-foreground">{fieldLabel(k)}：</dt>
            <dd className="flex-1 min-w-[10ch] text-foreground/85">
              <FieldValue value={v} />
            </dd>
          </div>
        ))}
      </dl>
    );
  }
  return <span className="text-foreground/90">{String(value)}</span>;
}

function StructuredCard({
  title,
  icon,
  data,
}: {
  title: string;
  icon: string;
  data: any;
}) {
  return (
    <div className="glass-card p-5">
      <div className="mb-3 flex items-center gap-2">
        <span className="text-base">{icon}</span>
        <h3 className="text-sm font-semibold tracking-tight">{title}</h3>
      </div>
      <FieldValue value={data} />
    </div>
  );
}

export default function PersonaPage({ params }: { params: { id: string } }) {
  const { id } = params;
  const { data, isLoading } = usePersona(id);

  if (isLoading) return <p className="text-sm text-muted-foreground">加载中…</p>;
  if (!data || !data.markdown) {
    return (
      <div className="glass-card p-8 text-center text-sm text-muted-foreground">
        暂无人设。先到「构建」生成 profile。
      </div>
    );
  }

  const hardRules: string[] = data.layer0_hard_rules || [];
  const structuredKeys = ["identity", "speaking_style", "emotional_patterns", "relationship_behavior"] as const;
  const hasStructured = structuredKeys.some((k) => !isEmptyObject(data[k]));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold tracking-tight">人设档案</h2>
          <p className="text-xs text-muted-foreground">版本 v{data.version}</p>
        </div>
      </div>

      {hardRules.length > 0 && (
        <div className="glass-card border-rose-200/70 bg-rose-50/60 p-5">
          <div className="mb-2 flex items-center gap-2">
            <span className="text-base">🛡</span>
            <h3 className="text-sm font-semibold text-rose-700">Layer 0 硬规则</h3>
            <span className="ml-auto rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-medium text-rose-700">
              不可违反
            </span>
          </div>
          <ul className="ml-4 list-disc space-y-1 text-sm text-rose-900/85 marker:text-rose-400">
            {hardRules.map((rule, idx) => (
              <li key={idx}>{rule}</li>
            ))}
          </ul>
        </div>
      )}

      {hasStructured ? (
        <div className="grid gap-4 md:grid-cols-2">
          {structuredKeys
            .filter((k) => !isEmptyObject(data[k]))
            .map((k) => (
              <StructuredCard
                key={k}
                title={SECTION_TITLE[k]}
                icon={SECTION_ICON[k]}
                data={data[k]}
              />
            ))}
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {splitSections(data.markdown)
            .filter((s) => !s.heading.includes("Layer 0"))
            .map((s, idx) => (
              <div key={idx} className="glass-card p-5">
                <div className="mb-3 flex items-center gap-2">
                  <span className="text-base">{pickFallbackIcon(s.heading)}</span>
                  <h3 className="text-sm font-semibold tracking-tight">{s.heading}</h3>
                </div>
                <MarkdownLite source={s.body} />
              </div>
            ))}
        </div>
      )}
    </div>
  );
}
