/** 图谱高亮计算：给定点击节点，沿边 BFS 求出全部可达下游与被达上游（纯函数，无 React 依赖）。 */

export interface DirectedEdge {
  id: string;
  source: string;
  target: string;
}

export interface HighlightResult {
  /** 需要高亮（保持不透明）的节点 ID 集合 */
  nodeIds: Set<string>;
  /** 需要高亮（保持不透明）的边 ID 集合 */
  edgeIds: Set<string>;
}

/**
 * 计算点击节点 `clickedId` 的上下游整条路径：
 * - 下游：从 clicked 出发沿 source→target 可达的所有节点与路径边；
 * - 上游：沿 target→source 反向可达的所有节点与路径边。
 * 返回集合以外的节点/边应淡化显示。
 */
export function computeReachHighlight(clickedId: string, edges: DirectedEdge[]): HighlightResult {
  const nodeIds = new Set<string>([clickedId]);
  const edgeIds = new Set<string>();

  const forward = new Map<string, DirectedEdge[]>();
  const backward = new Map<string, DirectedEdge[]>();
  for (const edge of edges) {
    if (!forward.has(edge.source)) forward.set(edge.source, []);
    forward.get(edge.source)!.push(edge);
    if (!backward.has(edge.target)) backward.set(edge.target, []);
    backward.get(edge.target)!.push(edge);
  }

  const walk = (adjacency: Map<string, DirectedEdge[]>, forwardDir: boolean) => {
    const queue: string[] = [clickedId];
    const visited = new Set<string>([clickedId]);
    while (queue.length > 0) {
      const current = queue.shift()!;
      for (const edge of adjacency.get(current) ?? []) {
        // 沿边方向或逆着边方向都会被当前邻接表保证是「经过该边」
        edgeIds.add(edge.id);
        const next = forwardDir ? edge.target : edge.source;
        nodeIds.add(next);
        if (!visited.has(next)) {
          visited.add(next);
          queue.push(next);
        }
      }
    }
  };

  walk(forward, true);
  walk(backward, false);
  return { nodeIds, edgeIds };
}
