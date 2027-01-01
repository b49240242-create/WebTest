/** ELK Layered 自动布局封装：把抽象图（节点 + 有向边）算成坐标。 */

import ELK from "elkjs/lib/elk.bundled.js";
import type { ElkExtendedEdge, ElkNode } from "elkjs/lib/elk-api";

export const GRAPH_NODE_WIDTH = 208;
export const GRAPH_NODE_HEIGHT = 58;

export type LayoutDirection = "RIGHT" | "DOWN";

export interface LayoutNodeInput {
  id: string;
  width?: number;
  height?: number;
}

export interface LayoutEdgeInput {
  id: string;
  source: string;
  target: string;
}

export interface LayoutPosition {
  x: number;
  y: number;
}

export interface LayoutResult {
  positions: Record<string, LayoutPosition>;
  /** 自环边（source === target）不参与布局，由调用方决定是否渲染 */
  selfLoopEdgeIds: string[];
}

const elk = new ELK();

/**
 * 运行 ELK Layered 布局。若无边或单节点也能正常返回（单节点位于原点）。
 * 自环边会被剔除，仅把 id 返回给调用方，避免 ELK 对自环报错。
 */
export async function layoutGraph(
  nodes: LayoutNodeInput[],
  edges: LayoutEdgeInput[],
  direction: LayoutDirection = "RIGHT",
): Promise<LayoutResult> {
  const selfLoopEdgeIds: string[] = [];
  const validEdges = edges.filter((edge) => {
    if (edge.source === edge.target) {
      selfLoopEdgeIds.push(edge.id);
      return false;
    }
    return true;
  });

  const graph: ElkNode = {
    id: "root",
    layoutOptions: {
      "elk.algorithm": "layered",
      "elk.direction": direction,
      "elk.layered.spacing.nodeNodeBetweenLayers": "88",
      "elk.spacing.nodeNode": "32",
      "elk.layered.nodePlacement.strategy": "NETWORK_SIMPLEX",
      "elk.edgeRouting": "ORTHOGONAL",
      "elk.padding": "[top=24,left=24,bottom=24,right=24]",
    },
    children: nodes.map((node) => ({
      id: node.id,
      width: node.width ?? GRAPH_NODE_WIDTH,
      height: node.height ?? GRAPH_NODE_HEIGHT,
    })),
    edges: validEdges.map(
      (edge): ElkExtendedEdge => ({
        id: edge.id,
        sources: [edge.source],
        targets: [edge.target],
      }),
    ),
  };

  const laidOut = await elk.layout(graph);
  const positions: Record<string, LayoutPosition> = {};
  for (const child of laidOut.children ?? []) {
    positions[child.id] = { x: child.x ?? 0, y: child.y ?? 0 };
  }
  return { positions, selfLoopEdgeIds };
}
