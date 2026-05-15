"use client";

import { useMemo, useState, useCallback } from "react";
import ReactFlow, {
  Background,
  Controls,
  MiniMap,
  MarkerType,
  type Edge,
  type Node,
} from "reactflow";
import "reactflow/dist/style.css";

interface GraphData {
  nodes: any[];
  edges: any[];
}

const TYPE_META: Record<string, { color: string; bg: string; label: string; icon: string }> = {
  person: { color: "#be123c", bg: "#fecdd3", label: "人物", icon: "👤" },
  place: { color: "#92400e", bg: "#fde68a", label: "地点", icon: "📍" },
  event: { color: "#6b21a8", bg: "#e9d5ff", label: "事件", icon: "📅" },
  phrase: { color: "#0e7490", bg: "#cffafe", label: "短语", icon: "💬" },
  speech_habits: { color: "#0e7490", bg: "#cffafe", label: "语言", icon: "🗨" },
  emotion: { color: "#9d174d", bg: "#fbcfe8", label: "情绪", icon: "💗" },
  memory_chunks: { color: "#475569", bg: "#e2e8f0", label: "记忆", icon: "🧠" },
};

const REL_META: Record<
  string,
  { label: string; color: string; animated?: boolean; dashed?: boolean }
> = {
  associated_with: { label: "关联", color: "#fb7185" },
  mentioned_in: { label: "提及", color: "#94a3b8", dashed: true },
  recalls: { label: "回忆", color: "#a855f7", animated: true },
};

function nodeKey(n: any): string {
  return n._id || n._key || "";
}

function nodeType(n: any): string {
  return n.entity_type || (n._id || "").split("/")[0] || "other";
}

function nodeLabel(n: any): string {
  const raw =
    n.canonical_name ||
    n.title ||
    n.summary ||
    (n.content || "").slice(0, 24) ||
    n._key ||
    "";
  return raw.length > 18 ? raw.slice(0, 17) + "…" : raw;
}

/** Cluster layout: each entity type lives in its own polar sector.
 * Sub-circle radius is sized so the circumference comfortably fits all items
 * with a minimum spacing — avoids the overlap you see with naive "sub-radius
 * grows linearly" formulas when there are 13+ items. */
function computePositions(nodes: any[]) {
  // Compact layout. We allow up to ~1/3 visual overlap (collision detection
  // pretends each node is 2/3 its real size), which keeps clusters tight and
  // readable instead of being scattered across the canvas.
  const NODE_PITCH = 140;
  const CLUSTER_GAP = 70;
  const OVERLAP_TOLERANCE = 0.67; // 1 - 0.67 = 33% allowed overlap

  const byType: Record<string, any[]> = {};
  for (const n of nodes) {
    const t = nodeType(n);
    (byType[t] = byType[t] || []).push(n);
  }
  const types = Object.keys(byType);

  // Compute each cluster's needed sub-radius first.
  // Minimum NODE_PITCH/2 ensures a 2-item cluster places nodes far enough
  // apart that even widest labels don't touch.
  const clusters = types.map((type) => {
    const items = byType[type];
    const subR =
      items.length <= 1
        ? 0
        : Math.max(NODE_PITCH / 2, (items.length * NODE_PITCH) / (2 * Math.PI));
    return { type, items, subR };
  });

  // Pull the character cluster out of the ring rotation — the character is
  // the conceptual root that everything else relates to, so it gets pinned
  // at the canvas center. This turns the graph from "ring of rings" into a
  // proper hub-and-spoke that reads like a relationship map.
  const characterCluster = clusters.find((c) => c.type === "characters");
  const ringClusters = clusters.filter((c) => c.type !== "characters");

  // Outer ring radius: ensure adjacent ring-clusters' perimeters don't overlap.
  // Arc length per cluster ≈ 2*(subR+gap). Total arc = 2π*outerR.
  // → outerR ≥ Σ(2*(subR+gap)) / 2π
  const arcSum = ringClusters.reduce(
    (s, c) => s + 2 * (c.subR + CLUSTER_GAP),
    0,
  );
  const outerR = Math.max(380, arcSum / (2 * Math.PI));

  const center = { x: 600, y: outerR + 200 };
  const positions = new Map<string, { x: number; y: number }>();

  if (characterCluster) {
    for (const item of characterCluster.items) {
      positions.set(nodeKey(item), { x: center.x, y: center.y });
    }
  }

  ringClusters.forEach((c, ti) => {
    const angle = (ti / ringClusters.length) * Math.PI * 2 - Math.PI / 2;
    // Memory chunks pushed further out (it's "noise" — keep it outside the
    // primary entity ring so the conceptual graph stays readable).
    const ringR = c.type === "memory_chunks" ? outerR + 240 : outerR;
    const clusterCenter = {
      x: center.x + Math.cos(angle) * ringR,
      y: center.y + Math.sin(angle) * ringR,
    };
    if (c.items.length === 1) {
      positions.set(nodeKey(c.items[0]), clusterCenter);
      return;
    }
    c.items.forEach((n, i) => {
      const subAngle = (i / c.items.length) * Math.PI * 2;
      positions.set(nodeKey(n), {
        x: clusterCenter.x + Math.cos(subAngle) * c.subR,
        y: clusterCenter.y + Math.sin(subAngle) * c.subR,
      });
    });
  });

  // Estimate each node's rendered AABB based on label length. Chinese ≈ 14px
  // per char at our font sizes; padding 24px horizontal, 12px vertical;
  // 12px extra buffer so close-but-not-overlapping reads cleanly.
  const sizeOf = (n: any) => {
    const label = nodeLabel(n);
    const cjkLen = [...label].length;
    // Use HTML pixel width directly. Both axes scale uniformly with zoom,
    // so AABB collisions in layout space match visual overlap.
    const w = Math.max(80, cjkLen * 16 + 40) + 24;
    const h = 36 + 24;
    return { w, h };
  };
  const sizes = new Map<string, { w: number; h: number }>();
  for (const n of nodes) sizes.set(nodeKey(n), sizeOf(n));

  // AABB-based separation: for each overlapping pair, push apart along the
  // axis with smallest overlap. Up to 100 iterations.
  const ids = nodes.map(nodeKey);
  for (let iter = 0; iter < 100; iter++) {
    let totalMove = 0;
    for (let i = 0; i < ids.length; i++) {
      for (let j = i + 1; j < ids.length; j++) {
        const a = positions.get(ids[i])!;
        const b = positions.get(ids[j])!;
        const sa = sizes.get(ids[i])!;
        const sb = sizes.get(ids[j])!;
        const dx = b.x - a.x;
        const dy = b.y - a.y;
        // Apply tolerance — allow up to 33% overlap before pushing apart.
        const minDx = ((sa.w + sb.w) / 2) * OVERLAP_TOLERANCE;
        const minDy = ((sa.h + sb.h) / 2) * OVERLAP_TOLERANCE;
        const overlapX = minDx - Math.abs(dx);
        const overlapY = minDy - Math.abs(dy);
        if (overlapX > 0 && overlapY > 0) {
          // Push along axis of smaller overlap
          // Full push (no damping) so convergence is exact
          if (overlapX < overlapY) {
            const push = overlapX / 2 + 0.5;
            if (dx > 0) {
              a.x -= push;
              b.x += push;
            } else {
              a.x += push;
              b.x -= push;
            }
            totalMove += push;
          } else {
            const push = overlapY / 2 + 0.5;
            if (dy > 0) {
              a.y -= push;
              b.y += push;
            } else {
              a.y += push;
              b.y -= push;
            }
            totalMove += push;
          }
        }
      }
    }
    if (totalMove < 0.5) break;
  }

  return positions;
}

export function GraphCanvas({ data }: { data: GraphData | undefined }) {
  // Hide memory chunks by default — they explode the node count (often 3000+)
  // and turn the graph into a dot fog. Users can toggle them on if they want
  // to see the full evidence trail.
  const [hideChunks, setHideChunks] = useState(true);
  const [hovered, setHovered] = useState<string | null>(null);

  const { nodes, edges, stats } = useMemo(() => {
    if (!data)
      return { nodes: [] as Node[], edges: [] as Edge[], stats: { n: 0, e: 0 } };

    const sourceNodes = hideChunks
      ? data.nodes.filter((n) => nodeType(n) !== "memory_chunks")
      : data.nodes;
    const visibleIds = new Set(sourceNodes.map(nodeKey));
    const sourceEdges = data.edges.filter(
      (e) => visibleIds.has(e._from) && visibleIds.has(e._to),
    );

    const degree = new Map<string, number>();
    for (const e of sourceEdges) {
      degree.set(e._from, (degree.get(e._from) || 0) + 1);
      degree.set(e._to, (degree.get(e._to) || 0) + 1);
    }

    const positions = computePositions(sourceNodes);

    const connectedToHovered = new Set<string>();
    if (hovered) {
      connectedToHovered.add(hovered);
      for (const e of sourceEdges) {
        if (e._from === hovered) connectedToHovered.add(e._to);
        if (e._to === hovered) connectedToHovered.add(e._from);
      }
    }

    const flowNodes: Node[] = sourceNodes.map((n) => {
      const id = nodeKey(n);
      const t = nodeType(n);
      const meta =
        TYPE_META[t] || { color: "#475569", bg: "#e2e8f0", label: t, icon: "✦" };
      const deg = degree.get(id) || 0;
      const fontSize = Math.min(11 + Math.floor(deg / 2), 16);
      const pos = positions.get(id) || { x: 600, y: 420 };
      const dim = !!hovered && !connectedToHovered.has(id);
      return {
        id,
        position: pos,
        data: { label: nodeLabel(n) },
        style: {
          background: meta.bg,
          color: meta.color,
          borderRadius: 999,
          padding: "6px 12px",
          fontSize,
          fontWeight: 600,
          border: `1.5px solid ${meta.color}`,
          opacity: dim ? 0.25 : 1,
          transition: "opacity 0.2s, box-shadow 0.2s",
          boxShadow: deg > 4 ? `0 4px 12px -2px ${meta.color}66` : "none",
        },
      };
    });

    const flowEdges: Edge[] = sourceEdges.map((e, idx) => {
      const colId = (e._id || "").split("/")[0];
      const meta = REL_META[colId] || { label: colId, color: "#94a3b8" };
      const involved = !hovered || e._from === hovered || e._to === hovered;
      return {
        id: e._key || `${e._from}->${e._to}-${idx}`,
        source: e._from,
        target: e._to,
        label: meta.label,
        type: "smoothstep",
        animated: meta.animated,
        labelStyle: { fontSize: 10, fontWeight: 600, fill: meta.color },
        labelBgPadding: [4, 2],
        labelBgBorderRadius: 4,
        labelBgStyle: { fill: "white", fillOpacity: 0.9 },
        style: {
          stroke: meta.color,
          strokeWidth: hovered && involved ? 2 : 1.2,
          strokeDasharray: meta.dashed ? "4 3" : undefined,
          opacity: hovered && !involved ? 0.1 : 0.7,
        },
        markerEnd: {
          type: MarkerType.ArrowClosed,
          color: meta.color,
          width: 14,
          height: 14,
        },
      };
    });

    return {
      nodes: flowNodes,
      edges: flowEdges,
      stats: { n: sourceNodes.length, e: sourceEdges.length },
    };
  }, [data, hideChunks, hovered]);

  const onNodeMouseEnter = useCallback(
    (_: any, node: Node) => setHovered(node.id),
    [],
  );
  const onNodeMouseLeave = useCallback(() => setHovered(null), []);

  return (
    <div className="relative h-[640px] w-full overflow-hidden rounded-xl border border-border/60 bg-gradient-to-br from-rose-50/30 to-orange-50/30">
      <div className="absolute left-3 top-3 z-10 flex items-center gap-2 rounded-full bg-white/80 px-3 py-1.5 text-xs shadow-sm backdrop-blur">
        <span className="text-muted-foreground">
          {stats.n} 节点 · {stats.e} 关系
        </span>
        <span className="h-3 w-px bg-border" />
        <label className="flex cursor-pointer items-center gap-1">
          <input
            type="checkbox"
            checked={hideChunks}
            onChange={(e) => setHideChunks(e.target.checked)}
            className="h-3 w-3"
          />
          隐藏记忆块
        </label>
      </div>

      <div className="absolute right-3 top-3 z-10 flex max-w-[180px] flex-col gap-1 rounded-xl bg-white/85 p-2 text-[10px] shadow-sm backdrop-blur">
        <div className="font-semibold text-muted-foreground">关系类型</div>
        {Object.entries(REL_META).map(([k, m]) => (
          <div key={k} className="flex items-center gap-1.5">
            <svg width="20" height="6" className="shrink-0">
              <line
                x1="0"
                y1="3"
                x2="20"
                y2="3"
                stroke={m.color}
                strokeWidth="1.5"
                strokeDasharray={m.dashed ? "3 2" : ""}
              />
            </svg>
            <span style={{ color: m.color, fontWeight: 600 }}>{m.label}</span>
          </div>
        ))}
        <div className="mt-1 font-semibold text-muted-foreground">节点类型</div>
        {Object.entries(TYPE_META).map(([k, m]) => (
          <div key={k} className="flex items-center gap-1.5">
            <span
              className="inline-block h-2.5 w-2.5 shrink-0 rounded-full"
              style={{ background: m.bg, border: `1px solid ${m.color}` }}
            />
            <span style={{ color: m.color }}>
              {m.icon} {m.label}
            </span>
          </div>
        ))}
      </div>

      <ReactFlow
        nodes={nodes}
        edges={edges}
        fitView
        fitViewOptions={{ padding: 0.15, maxZoom: 1 }}
        minZoom={0.3}
        maxZoom={2}
        proOptions={{ hideAttribution: true }}
        onNodeMouseEnter={onNodeMouseEnter}
        onNodeMouseLeave={onNodeMouseLeave}
        nodesDraggable
      >
        <Background gap={20} size={1} color="#fda4af33" />
        <Controls className="!rounded-lg !bg-white/90" />
        <MiniMap
          className="!bg-white/80"
          nodeColor={(n) => (n.style?.borderColor as string) || "#94a3b8"}
          maskColor="rgba(255,255,255,0.6)"
          pannable
          zoomable
        />
      </ReactFlow>
    </div>
  );
}
