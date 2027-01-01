import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { AlertTriangle, Search, X } from "lucide-react";

import {
  fetchItemDetail,
  fetchMetaDictionary,
  runTrace,
  searchItems,
  type ItemSummary,
  type TraceNode,
} from "@/api/api";
import { GraphCanvas, type GraphEdgeSpec, type GraphNodeSpec } from "@/components/graph/GraphCanvas";
import { computeReachHighlight } from "@/components/graph/highlight";
import { assignTypeColors, buildLegend } from "@/components/graph/typeColors";
import { Empty, ErrorPanel, Loading } from "@/components/common/States";
import { Inspector } from "@/components/Inspector";
import { useWorkspaceStore } from "@/stores/appStore";

interface StartItem {
  id: string;
  name: string;
  external_xid: string;
  item_type_sid: string;
}

function toSummary(node: Pick<TraceNode, "id" | "name" | "external_xid" | "item_type_sid" | "status">, workspaceId: string): ItemSummary {
  return {
    id: node.id,
    workspace_id: workspaceId,
    external_xid: node.external_xid,
    item_type_sid: node.item_type_sid,
    name: node.name,
    version_label: "",
    version_num: 1,
    is_latest: true,
    status: node.status,
    desc_format: "none",
    library_name: null,
  };
}

const DIRECTIONS: Array<{ value: "out" | "in" | "both"; label: string }> = [
  { value: "out", label: "下游（out）" },
  { value: "in", label: "上游（in）" },
  { value: "both", label: "双向（both）" },
];

/** 端到端追溯图谱画布（TASK-016）：ELK 分层布局 + 节点类型色标 + PartType 过滤 + 点击高亮上下游 + Inspector 联动。 */
export function TraceGraphPage() {
  const workspaceId = useWorkspaceStore((state) => state.currentWorkspaceId);
  const [searchParams, setSearchParams] = useSearchParams();

  const [startItem, setStartItem] = useState<StartItem | null>(null);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [pickerQuery, setPickerQuery] = useState("");
  const pickerRef = useRef<HTMLDivElement>(null);

  const [direction, setDirection] = useState<"out" | "in" | "both">("out");
  const [maxDepth, setMaxDepth] = useState(6);
  const [maxNodes, setMaxNodes] = useState(500);
  const [includePartTypes, setIncludePartTypes] = useState<string[]>([]);

  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [inspectorItem, setInspectorItem] = useState<ItemSummary | null>(null);

  // 定位起点（来自 URL ?start=<id>，例如从检查报告/其他页面跳转）
  const urlStartId = searchParams.get("start");
  const startDetail = useQuery({
    queryKey: ["trace", "start-detail", workspaceId, urlStartId],
    queryFn: ({ signal }) => fetchItemDetail(workspaceId!, urlStartId!, signal),
    enabled: workspaceId !== null && urlStartId !== null,
  });
  useEffect(() => {
    if (!startDetail.data) return;
    const d = startDetail.data;
    setStartItem({ id: d.id, name: d.name, external_xid: d.external_xid, item_type_sid: d.item_type_sid });
    setSearchParams({}, { replace: true });
  }, [startDetail.data, setSearchParams]);

  // 元模型字典（类型显示名 + PartType 过滤项）
  const metaQuery = useQuery({
    queryKey: ["meta-dictionary", workspaceId],
    queryFn: ({ signal }) => fetchMetaDictionary(workspaceId!, signal),
    enabled: !!workspaceId,
    staleTime: 60_000,
  });
  const typeNames = useMemo(() => {
    const map: Record<string, string> = {};
    for (const t of metaQuery.data?.item_types ?? []) map[t.sid] = t.name;
    return map;
  }, [metaQuery.data]);


  // 起点选择：搜索候选
  const pickerResults = useQuery({
    queryKey: ["trace", "picker", workspaceId, pickerQuery],
    queryFn: ({ signal }) =>
      searchItems(workspaceId!, { q: pickerQuery || undefined, limit: 15 }, signal),
    enabled: !!workspaceId && pickerOpen,
  });

  // 点击选择框外部关闭
  useEffect(() => {
    if (!pickerOpen) return;
    const handler = (event: MouseEvent) => {
      if (pickerRef.current && !pickerRef.current.contains(event.target as Node)) {
        setPickerOpen(false);
      }
    };
    window.addEventListener("mousedown", handler);
    return () => window.removeEventListener("mousedown", handler);
  }, [pickerOpen]);

  const traceQuery = useQuery({
    queryKey: ["trace", workspaceId, startItem?.id, direction, maxDepth, maxNodes, includePartTypes.join(",")],
    queryFn: ({ signal }) =>
      runTrace(
        {
          workspace_id: workspaceId,
          start_item_id: startItem!.id,
          direction,
          edge_sids: { include: includePartTypes.length > 0 ? includePartTypes : null },
          max_depth: maxDepth,
          max_nodes: maxNodes,
        },
        signal,
      ),
    enabled: !!workspaceId && startItem !== null,
  });

  const trace = traceQuery.data;

  // 颜色按工作区全量 ItemType 分配（字典序 → 调色板），保证同图内类型颜色互不重复
  const colorMap = useMemo(() => {
    const sids = (metaQuery.data?.item_types ?? []).map((t) => t.sid);
    if (sids.length === 0) {
      sids.push(...(traceQuery.data?.nodes ?? []).map((n) => n.item_type_sid));
    }
    return assignTypeColors(sids);
  }, [metaQuery.data, traceQuery.data]);

  // Trace 响应 → 画布节点/边
  const graphNodes = useMemo<GraphNodeSpec[]>(() => {
    return (trace?.nodes ?? []).map((node) => ({
      id: node.id,
      label: node.name || node.external_xid,
      sublabel: node.external_xid,
      typeSid: node.item_type_sid,
      typeLabel: typeNames[node.item_type_sid] ?? node.item_type_sid,
    }));
  }, [trace, typeNames]);

  const graphEdges = useMemo<GraphEdgeSpec[]>(() => {
    const nodeIds = new Set((trace?.nodes ?? []).map((n) => n.id));
    return (trace?.edges ?? [])
      .filter((edge) => edge.owner_item_id && edge.def_item_id && nodeIds.has(edge.owner_item_id) && nodeIds.has(edge.def_item_id))
      .map((edge) => ({
        id: edge.part_id,
        source: edge.owner_item_id!,
        target: edge.def_item_id!,
      }));
  }, [trace]);

  // 点击节点 → 高亮上游 + 下游整条路径
  const highlight = useMemo(() => {
    if (!selectedNodeId) return null;
    return computeReachHighlight(selectedNodeId, graphEdges);
  }, [selectedNodeId, graphEdges]);

  const legend = useMemo(
    () => buildLegend(graphNodes.map((n) => n.typeSid), typeNames, colorMap),
    [graphNodes, typeNames, colorMap],
  );

  const handleNodeClick = (nodeId: string) => {
    if (selectedNodeId === nodeId) {
      // 再次点击同一节点取消高亮
      setSelectedNodeId(null);
      return;
    }
    setSelectedNodeId(nodeId);
    const node = trace?.nodes.find((n) => n.id === nodeId);
    if (node && workspaceId) setInspectorItem(toSummary(node, workspaceId));
  };

  const handleInspectorSelect = (item: ItemSummary) => {
    setInspectorItem(item);
    if (graphNodes.some((n) => n.id === item.id)) {
      setSelectedNodeId(item.id);
    }
  };

  const togglePartType = (sid: string) => {
    setIncludePartTypes((prev) =>
      prev.includes(sid) ? prev.filter((x) => x !== sid) : [...prev, sid],
    );
  };

  if (!workspaceId) {
    return <Empty title="未选择 Workspace" hint="请先在顶部工具栏选择一个 Workspace。" />;
  }

  const truncated = Boolean(trace?.truncated);

  return (
    <div className="flex h-full flex-col gap-2 overflow-hidden p-3">
      {/* 工具栏 */}
      <div className="flex flex-wrap items-center gap-2">
        {/* 起点选择 */}
        <div ref={pickerRef} className="relative">
          <button
            type="button"
            onClick={() => setPickerOpen((v) => !v)}
            className="flex h-8 min-w-56 max-w-80 items-center gap-1.5 rounded-md border bg-background px-2.5 text-sm hover:bg-muted/60"
            title="选择追溯起点对象"
          >
            <Search className="size-3.5 shrink-0 text-muted-foreground" />
            {startItem ? (
              <span className="flex min-w-0 items-center gap-1.5">
                <span
                  className="shrink-0 rounded px-1 text-[10px] font-semibold uppercase"
                  style={{
                    backgroundColor: colorMap[startItem.item_type_sid]?.soft ?? "#e5e7eb",
                    color: colorMap[startItem.item_type_sid]?.solid ?? "#374151",
                  }}
                >
                  {typeNames[startItem.item_type_sid] ?? startItem.item_type_sid}
                </span>
                <span className="truncate">{startItem.name || startItem.external_xid}</span>
              </span>
            ) : (
              <span className="text-muted-foreground">选择起点对象…</span>
            )}
            {startItem && (
              <X
                className="ml-auto size-3.5 shrink-0 text-muted-foreground hover:text-foreground"
                onClick={(event) => {
                  event.stopPropagation();
                  setStartItem(null);
                  setSelectedNodeId(null);
                  setInspectorItem(null);
                }}
              />
            )}
          </button>
          {pickerOpen && (
            <div className="absolute left-0 top-9 z-30 w-96 rounded-md border bg-background p-2 shadow-lg">
              <input
                autoFocus
                value={pickerQuery}
                onChange={(event) => setPickerQuery(event.target.value)}
                placeholder="搜索名称或 External ID…"
                className="h-8 w-full rounded border bg-background px-2 text-sm"
              />
              <div className="mt-1.5 max-h-72 overflow-auto">
                {pickerResults.isPending ? (
                  <div className="p-2 text-xs text-muted-foreground">搜索中…</div>
                ) : (pickerResults.data?.items.length ?? 0) === 0 ? (
                  <div className="p-2 text-xs text-muted-foreground">没有匹配的对象</div>
                ) : (
                  pickerResults.data!.items.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => {
                        setStartItem({
                          id: item.id,
                          name: item.name,
                          external_xid: item.external_xid,
                          item_type_sid: item.item_type_sid,
                        });
                        setSelectedNodeId(null);
                        setInspectorItem(null);
                        setPickerOpen(false);
                        setPickerQuery("");
                      }}
                      className="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left text-xs hover:bg-muted/60"
                    >
                      <span className="w-14 shrink-0 truncate rounded bg-muted px-1 font-mono text-[10px] text-muted-foreground">
                        {item.item_type_sid}
                      </span>
                      <span className="min-w-0 flex-1 truncate">{item.name || "（未命名）"}</span>
                      <span className="shrink-0 font-mono text-[10px] text-muted-foreground">{item.external_xid}</span>
                    </button>
                  ))
                )}
              </div>
            </div>
          )}
        </div>

        <select
          aria-label="展开方向"
          value={direction}
          onChange={(event) => setDirection(event.target.value as "out" | "in" | "both")}
          className="h-8 rounded-md border bg-background px-2 text-sm hover:bg-muted/60"
        >
          {DIRECTIONS.map((d) => (
            <option key={d.value} value={d.value}>
              {d.label}
            </option>
          ))}
        </select>

        <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
          最大跳数
          <select
            aria-label="最大跳数"
            value={maxDepth}
            onChange={(event) => setMaxDepth(Number(event.target.value))}
            className="h-8 rounded-md border bg-background px-2 text-sm text-foreground"
          >
            {Array.from({ length: 12 }, (_, i) => i + 1).map((depth) => (
              <option key={depth} value={depth}>
                {depth}
              </option>
            ))}
          </select>
        </label>

        <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
          节点上限
          <select
            aria-label="节点上限"
            value={maxNodes}
            onChange={(event) => setMaxNodes(Number(event.target.value))}
            title="超出后返回 truncated=true，用于演示截断提示条"
            className="h-8 rounded-md border bg-background px-2 text-sm text-foreground"
          >
            {[5, 10, 25, 50, 100, 200, 500].map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </label>

        {trace && (
          <span className="ml-auto text-xs text-muted-foreground">
            {trace.nodes.length} 节点 · {graphEdges.length} 边
            {selectedNodeId && highlight && ` · 高亮 ${highlight.nodeIds.size} 节点 / ${highlight.edgeIds.size} 边`}
          </span>
        )}
      </div>

      {/* PartType 过滤 chips */}
      {(metaQuery.data?.part_types.length ?? 0) > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="mr-1 text-[11px] text-muted-foreground">边类型过滤（PartType）：</span>
          {(metaQuery.data?.part_types ?? []).map((partType) => {
            const active = includePartTypes.includes(partType.sid);
            return (
              <button
                key={partType.sid}
                type="button"
                onClick={() => togglePartType(partType.sid)}
                title={`${partType.name}（${partType.sid}）`}
                className={`h-6 rounded-full border px-2 text-[11px] transition-colors ${
                  active
                    ? "border-blue-500 bg-blue-50 text-blue-700"
                    : "bg-background text-muted-foreground hover:bg-muted/60"
                }`}
              >
                {partType.name}
              </button>
            );
          })}
          {includePartTypes.length > 0 && (
            <button
              type="button"
              onClick={() => setIncludePartTypes([])}
              className="h-6 rounded-full px-2 text-[11px] text-muted-foreground underline-offset-2 hover:underline"
            >
              清除过滤
            </button>
          )}
        </div>
      )}

      {/* 截断提示条（验收要求：truncated=true 时顶部明显提示） */}
      {truncated && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-md border border-amber-400 bg-amber-50 px-3 py-2 text-sm text-amber-900"
        >
          <AlertTriangle className="mt-0.5 size-4 shrink-0" />
          <div>
            <div className="font-medium">
              结果已截断：图谱未包含全部可达对象（达到最大跳数 / 节点上限），
              高亮路径可能不完整。请减小最大跳数或勾选 PartType 过滤后重试。
            </div>
            {(trace?.warnings ?? []).length > 0 && (
              <ul className="mt-1 list-disc pl-4 text-xs">
                {trace!.warnings.map((warning, index) => (
                  <li key={index}>{warning}</li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}

      {/* 图例（实际出现的 ItemType） */}
      {legend.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
          {legend.map((entry) => (
            <span key={entry.sid} className="inline-flex items-center gap-1">
              <span className="inline-block size-2.5 rounded-sm" style={{ backgroundColor: entry.color.solid }} />
              {entry.label}（{entry.sid}）· {entry.count}
            </span>
          ))}
        </div>
      )}

      {/* 主体：画布 + Inspector */}
      <div className="flex min-h-0 flex-1 gap-2">
        <div className="relative min-w-0 flex-1 overflow-hidden rounded-md border bg-slate-50">
          {!startItem ? (
            <div className="flex h-full items-center justify-center">
              <Empty
                title="选择一个起点对象开始追溯"
                hint="在左上角搜索并选择对象（如 HARA 事件），画布将加载其多跳追溯图。"
              />
            </div>
          ) : traceQuery.isLoading ? (
            <div className="flex h-full items-center justify-center">
              <Loading label="追溯查询…" />
            </div>
          ) : traceQuery.isError ? (
            <div className="p-4">
              <ErrorPanel
                message={traceQuery.error instanceof Error ? traceQuery.error.message : "追溯查询失败"}
                onRetry={() => void traceQuery.refetch()}
              />
            </div>
          ) : graphNodes.length === 0 ? (
            <div className="flex h-full items-center justify-center">
              <Empty title="没有可达对象" hint="该方向/过滤条件下没有可追溯的关联边，可切换方向或清除 PartType 过滤。" />
            </div>
          ) : (
            <GraphCanvas
              nodes={graphNodes}
              edges={graphEdges}
              direction="RIGHT"
              typeColors={colorMap}
              highlightNodeIds={highlight?.nodeIds ?? null}
              highlightEdgeIds={highlight?.edgeIds ?? null}
              selectedNodeId={selectedNodeId}
              onNodeClick={handleNodeClick}
              onPaneClick={() => setSelectedNodeId(null)}
            />
          )}
          {graphNodes.length > 0 && selectedNodeId && (
            <div className="pointer-events-none absolute bottom-2 left-1/2 -translate-x-1/2 rounded-full bg-foreground/80 px-3 py-1 text-[11px] text-background">
              已高亮上下游路径 · 点击空白处取消
            </div>
          )}
        </div>

        <aside className="w-80 shrink-0 overflow-hidden rounded-md border bg-background">
          <Inspector item={inspectorItem} onSelect={handleInspectorSelect} />
        </aside>
      </div>
    </div>
  );
}
