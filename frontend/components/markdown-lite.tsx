"use client";

import { Fragment, useMemo } from "react";

// Lightweight markdown renderer — handles what LLM output produces:
// fenced code blocks (stripped), # / ## / ###, bullet lists, blockquote,
// **bold**, *italic*, `code`, blank-line paragraphs.
// Not a full spec — kept small to avoid adding a dependency.

type Block =
  | { type: "h"; level: 1 | 2 | 3; text: string }
  | { type: "ul"; items: string[] }
  | { type: "ol"; items: string[] }
  | { type: "quote"; text: string }
  | { type: "p"; text: string }
  | { type: "hr" };

function stripFences(src: string): string {
  // Remove ```lang ... ``` wrappers but keep their inner content.
  return src.replace(/```[a-zA-Z0-9_-]*\n?([\s\S]*?)```/g, (_, inner) => inner.trim() + "\n");
}

/** Split a markdown document into sections delimited by `## Heading`.
 *  Anything before the first `##` is collected under "intro" (skipped if empty).
 *  Single `# Heading` is treated as the document title and stripped. */
export function splitSections(md: string): { heading: string; body: string }[] {
  const cleaned = stripFences(md || "")
    .replace(/^#\s+[^\n]*\n+/, "") // drop top-level title (e.g. "# Persona")
    .replace(/\n---\n/g, "\n");
  const sections: { heading: string; body: string }[] = [];
  const lines = cleaned.split(/\r?\n/);
  let current: { heading: string; body: string[] } | null = null;
  for (const line of lines) {
    const m = /^##\s+(.+?)\s*$/.exec(line);
    if (m) {
      if (current) sections.push({ heading: current.heading, body: current.body.join("\n").trim() });
      current = { heading: m[1], body: [] };
    } else if (current) {
      current.body.push(line);
    }
  }
  if (current) sections.push({ heading: current.heading, body: current.body.join("\n").trim() });
  return sections.filter((s) => s.body);
}

function parse(md: string): Block[] {
  const lines = stripFences(md).split(/\r?\n/);
  const blocks: Block[] = [];
  let para: string[] = [];
  let bullets: string[] | null = null;
  let ordered: string[] | null = null;
  let quote: string[] | null = null;

  const flushPara = () => {
    if (para.length) {
      blocks.push({ type: "p", text: para.join(" ") });
      para = [];
    }
  };
  const flushList = () => {
    if (bullets) {
      blocks.push({ type: "ul", items: bullets });
      bullets = null;
    }
    if (ordered) {
      blocks.push({ type: "ol", items: ordered });
      ordered = null;
    }
  };
  const flushQuote = () => {
    if (quote) {
      blocks.push({ type: "quote", text: quote.join(" ") });
      quote = null;
    }
  };
  const flushAll = () => {
    flushPara();
    flushList();
    flushQuote();
  };

  for (const raw of lines) {
    const line = raw.trimEnd();
    if (!line.trim()) {
      flushAll();
      continue;
    }
    const h = /^(#{1,3})\s+(.+)$/.exec(line);
    if (h) {
      flushAll();
      blocks.push({ type: "h", level: h[1].length as 1 | 2 | 3, text: h[2] });
      continue;
    }
    if (/^([-*_])\1\1+\s*$/.test(line)) {
      flushAll();
      blocks.push({ type: "hr" });
      continue;
    }
    const bullet = /^\s*[-*]\s+(.+)$/.exec(line);
    if (bullet) {
      flushPara();
      flushQuote();
      ordered = null;
      bullets = bullets || [];
      bullets.push(bullet[1]);
      continue;
    }
    const orderedMatch = /^\s*\d+\.\s+(.+)$/.exec(line);
    if (orderedMatch) {
      flushPara();
      flushQuote();
      bullets = null;
      ordered = ordered || [];
      ordered.push(orderedMatch[1]);
      continue;
    }
    const qm = /^>\s?(.*)$/.exec(line);
    if (qm) {
      flushPara();
      flushList();
      quote = quote || [];
      quote.push(qm[1]);
      continue;
    }
    flushList();
    flushQuote();
    para.push(line);
  }
  flushAll();
  return blocks;
}

function Inline({ text }: { text: string }) {
  // Replace inline patterns with React nodes.
  // Order: code → bold → italic. Use a single pass with a tokenizer.
  const tokens: Array<{ kind: "text" | "code" | "bold" | "italic"; v: string }> = [];
  let rest = text;
  const re = /(`([^`]+)`|\*\*([^*]+)\*\*|\*([^*]+)\*|__([^_]+)__|_([^_]+)_)/;
  while (rest.length) {
    const m = re.exec(rest);
    if (!m) {
      tokens.push({ kind: "text", v: rest });
      break;
    }
    if (m.index > 0) tokens.push({ kind: "text", v: rest.slice(0, m.index) });
    if (m[2] != null) tokens.push({ kind: "code", v: m[2] });
    else if (m[3] != null || m[5] != null) tokens.push({ kind: "bold", v: m[3] ?? m[5] });
    else tokens.push({ kind: "italic", v: m[4] ?? m[6] });
    rest = rest.slice(m.index + m[0].length);
  }
  return (
    <>
      {tokens.map((t, i) => {
        if (t.kind === "code")
          return (
            <code key={i} className="rounded bg-rose-50 px-1 py-0.5 font-mono text-[0.85em] text-rose-700">
              {t.v}
            </code>
          );
        if (t.kind === "bold")
          return (
            <strong key={i} className="font-semibold text-foreground">
              {t.v}
            </strong>
          );
        if (t.kind === "italic")
          return (
            <em key={i} className="italic text-foreground/90">
              {t.v}
            </em>
          );
        return <Fragment key={i}>{t.v}</Fragment>;
      })}
    </>
  );
}

export function MarkdownLite({ source, className = "" }: { source: string; className?: string }) {
  const blocks = useMemo(() => parse(source || ""), [source]);
  return (
    <div className={`space-y-3 text-sm leading-relaxed text-foreground/90 ${className}`}>
      {blocks.map((b, i) => {
        if (b.type === "hr") return <hr key={i} className="border-border/60" />;
        if (b.type === "h") {
          const sizes = {
            1: "text-base font-semibold tracking-tight text-rose-700",
            2: "text-sm font-semibold tracking-tight text-rose-600",
            3: "text-xs font-semibold uppercase tracking-wider text-muted-foreground",
          } as const;
          const Tag = (`h${b.level + 2}` as unknown) as keyof JSX.IntrinsicElements;
          return (
            <Tag key={i} className={`mt-2 first:mt-0 ${sizes[b.level]}`}>
              <Inline text={b.text} />
            </Tag>
          );
        }
        if (b.type === "ul")
          return (
            <ul key={i} className="ml-4 list-disc space-y-1 marker:text-rose-300">
              {b.items.map((it, j) => (
                <li key={j}>
                  <Inline text={it} />
                </li>
              ))}
            </ul>
          );
        if (b.type === "ol")
          return (
            <ol key={i} className="ml-4 list-decimal space-y-1 marker:text-rose-300">
              {b.items.map((it, j) => (
                <li key={j}>
                  <Inline text={it} />
                </li>
              ))}
            </ol>
          );
        if (b.type === "quote")
          return (
            <blockquote
              key={i}
              className="rounded-xl border-l-2 border-rose-200 bg-rose-50/60 px-3 py-2 text-sm text-foreground/85"
            >
              <Inline text={b.text} />
            </blockquote>
          );
        return (
          <p key={i} className="leading-relaxed">
            <Inline text={b.text} />
          </p>
        );
      })}
    </div>
  );
}
