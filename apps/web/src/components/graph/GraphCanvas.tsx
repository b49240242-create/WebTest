/** 通用图谱画布：ELK 自动布局 + React Flow 渲染（缩放/自适应/小地图/高亮淡化）。 */

import { useEffect, useMemo, useState } from "react";
import {
  Background,
  BackgroundVariant,
  Controls,
  MarkerType,
  MiniMap,
  ReactFlow,
  type Edge,
  type Node,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";

import { layoutGraph, type LayoutDirection } from "./elkLayout";
import { NODE_TYPES, type TypeNodeData, type TypeNodeType } from "./TypeNode";
import { typeColor, type TypeColor } from "./typeColors";

export interface GraphNodeSpec {
  id: string;
  label: string;
  sublabel?: string;
  typeSid: string;
  typeLabel?: string;
}

export interface GraphEdgeSpec {
  id: string;
  source: string;
  target: string;
  label?: string;
}

export interface GraphCanvasProps {
  nodes: GraphNodeSpec[];
  edges: GraphEdgeSpec[];
  direction?: LayoutDirection;
  /** 高亮集合；传 null/undefined 表示不做高亮（全部正常显示） */
  highlightNodeIds?: Set<string> | null;
  highlightEdgeIds?: Set<string> | null;
  /** 类型 → 颜色 映射（由页面按工作区全量类型分配，保证同图内类型颜色互不重复） */
  typeColors?: Record<string, TypeColor>;
  selectedNodeId?: string | null;
  onNodeClick?: (nodeId: string) => void;
  onPaneClick?: () => void;
}

const EDGE_HIGHLIGHT_COLOR = "#2563eb";
const EDGE_BASE_COLOR = "#94a3b8";

export function GraphCanvas({
  nodes: nodeSpecs,
  edges: edgeSpecs,
  direction = "RIGHT",
  highlightNodeIds = null,
  highlightEdgeIds = null,
  typeColors,
  selectedNodeId = null,
  onNodeClick,
  onPaneClick,
}: GraphCanvasProps) {
  // 布局结果带签名：签名不匹配（新图/新布局）视为未就绪，避免展示旧坐标
  const [layout, setLayout] = useState<{
    signature: string;
    positions: Record<string, { x: number; y: number }>;
  } | null>(null);

  const signature = useMemo(
    () =>
      `${direction}|${nodeSpecs.map((n) => n.id).join(",")}|${edgeSpecs
        .map((e) => `${e.id}:${e.source}>${e.target}`)
        .join(",")}`,
    [direction, nodeSpecs, edgeSpecs],
  );
  const positions = layout?.signature === signature ? layout.positions : null;

  // ELK 分层布局（异步计算；签名变化才重算）
  useEffect(() => {
    let cancelled = false;
    layoutGraph(
      nodeSpecs.map((n) => ({ id: n.id })),
      edgeSpecs.map((e) => ({ id: e.id, source: e.source, target: e.target })),
      direction,
    )
      .then((result) => {
        if (cancelled) return;
        setLayout({ signature, positions: result.positions });
      })
      .catch(() => {
        if (cancelled) return;
        // 布局失败时退化为网格排布，保证仍可查看
        const fallback: Record<string, { x: number; y: number }> = {};
        nodeSpecs.forEach((n, i) => {
          fallback[n.id] = { x: (i % 5) * 260, y: Math.floor(i / 5) * 110 };
        });
        setLayout({ signature, positions: fallback });
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [signature]);

  const layoutReady = positions !== null;

  const highlightActive = highlightNodeIds !== null && highlightNodeIds !== undefined;

  const flowNodes = useMemo<Node<TypeNodeData>[]>(() => {
    return nodeSpecs.map((spec) => {
      const node: TypeNodeType = {
        id: spec.id,
        type: "typeNode",
        position: positions?.[spec.id] ?? { x: 0, y: 0 },
        data: {
          label: spec.label,
          sublabel: spec.sublabel,
          typeSid: spec.typeSid,
          typeLabel: spec.typeLabel,
          color: typeColors?.[spec.typeSid] ?? typeColor(spec.typeSid),
          dimmed: highlightActive && !highlightNodeIds!.has(spec.id),
          selected: selectedNodeId === spec.id,
        },
        draggable: false,
        connectable: false,
      };
      return node;
    });
  }, [nodeSpecs, positions, highlightActive, highlightNodeIds, selectedNodeId, typeColors]);

  const flowEdges = useMemo<Edge[]>(() => {
    return edgeSpecs.map((spec) => {
      const highlighted = highlightActive && Boolean(highlightEdgeIds?.has(spec.id));
      const dimmed = highlightActive && !highlighted;
      return {
        id: spec.id,
        source: spec.source,
        target: spec.target,
        label: spec.label,
        type: "smoothstep",
        style: {
          stroke: highlighted ? EDGE_HIGHLIGHT_COLOR : EDGE_BASE_COLOR,
          strokeWidth: highlighted ? 2.5 : 1.25,
          opacity: dimmed ? 0.15 : 1,
        },
        labelStyle: { fontSize: 9, fill: "#64748b" },
        markerEnd: {
          type: MarkerType.ArrowClosed,
          width: 14,
          height: 14,
          color: highlighted ? EDGE_HIGHLIGHT_COLOR : EDGE_BASE_COLOR,
        },
        zIndex: highlighted ? 10 : 0,
      };
    });
  }, [edgeSpecs, highlightActive, highlightEdgeIds]);

  if (!layoutReady) {
    return (
      <div className="flex h-full w-full items-center justify-center text-sm text-muted-foreground">
        计算 ELK 分层布局…
      </div>
    );
  }

  return (
    <div className="h-full w-full">
      <ReactFlow
        key={signature}
        nodes={flowNodes}
        edges={flowEdges}
        nodeTypes={NODE_TYPES}
        fitView
        fitViewOptions={{ padding: 0.15, maxZoom: 1.1 }}
        minZoom={0.08}
        maxZoom={2}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable={false}
        onNodeClick={(_, node) => onNodeClick?.(node.id)}
        onPaneClick={() => onPaneClick?.()}
        proOptions={{ hideAttribution: true }}
      >
        <Background variant={BackgroundVariant.Dots} gap={18} size={1} color="#cbd5e1" />
        <Controls showInteractive={false} />
        <MiniMap
          pannable
          zoomable
          nodeColor={(node) => {
            const data = node.data as Partial<TypeNodeData> | undefined;
            return data?.color?.solid ?? (data?.typeSid ? typeColor(data.typeSid).solid : "#94a3b8");
          }}
          nodeStrokeWidth={2}
          className="!bg-white"
        />
      </ReactFlow>
    </div>
  );
}
