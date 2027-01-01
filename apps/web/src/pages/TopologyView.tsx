import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { AlertTriangle, ArrowRight, Crosshair, RefreshCw, X } from "lucide-react";

import {
  fetchItemChildren,
  fetchItemDetail,
  fetchMetaDictionary,
  searchItems,
  type ItemSummary,
} from "@/api/api";
import { Button } from "@/components/ui/button";
import { Empty, ErrorPanel, Loading } from "@/components/common/States";
import { GraphCanvas, type GraphEdgeSpec, type GraphNodeSpec } from "@/components/graph/GraphCanvas";
import { computeReachHighlight } from "@/components/graph/highlight";
import { assignTypeColors, buildLegend } from "@/components/graph/typeColors";
import { Inspector } from "@/components/Inspector";
import { useWorkspaceStore } from "@/stores/appStore";

/** 视角阶段定义：只用逻辑角色名（role_mappings 的 logical_role），不写死任何 SID。 */
interface StageDef {
  role: string;
  label: string;
}

interface PerspectiveDef {
  id: "soa" | "network";
  label: string;
  shortLabel: string;
  stages: StageDef[];
}

const PERSPECTIVES: PerspectiveDef[] = [
  {
    id: "soa",
    label: "SOA：服务定义 → 设计 → 部署",
    shortLabel: "服务定义 → 设计 → 部署",
    stages: [
      { role: "SOA_Service", label: "服务定义" },
      { role: "SOA_Interface", label: "设计" },
      { role: "SOA_Endpoint", label: "部署" },
    ],
  },
  {
    id: "network",
    label: "网络拓扑：Controller → Endpoint → VLAN → Connector",
    shortLabel: "Controller → Endpoint → VLAN → Connector",
    stages: [
      { role: "Controller", label: "Controller" },
      { role: "SOA_Endpoint", label: "Endpoint" },
      { role: "VLAN", label: "VLAN" },
      { role: "Connector", label: "Connector" },
    ],
  },
];

interface ResolvedStage extends StageDef {
  targetSid: string | null;
  targetName: string | null;
  status: "ok" | "unmapped" | "invalid_target";
}

interface TopologyData {
  items: ItemSummary[];
  edges: GraphEdgeSpec[];
  /** 各阶段类型在库中的对象总数（统计范围） */
  totals: Record<string, number>;
  warnings: string[];
}

const MAX_ITEMS = 250;

/** 角色驱动的 Topology & SOA 专题视图（TASK-017）。 */
export function TopologyViewPage() {
  const workspaceId = useWorkspaceStore((state) => state.currentWorkspaceId);
  const [searchParams, setSearchParams] = useSearchParams();

  const [perspectiveId, setPerspectiveId] = useState<"soa" | "network">("soa");
  const [allowPartial, setAllowPartial] = useState(false);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [inspectorItem, setInspectorItem] = useState<ItemSummary | null>(null);

  // 来自 Checks 的定位参数：?item=<itemId>
  const focusItemId = searchParams.get("item");
  const [pendingFocusId, setPendingFocusId] = useState<string | null>(null);
  const [dismissedFocus, setDismissedFocus] = useState(false);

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

  const roleMap = useMemo(() => {
    const map = new Map<
      string,
      { target_sid: string; target_exists: boolean; target_kind?: string | null; target_name?: string | null }
    >();
    for (const role of metaQuery.data?.role_mappings.roles ?? []) {
      map.set(role.logical_role, role);
    }
    return map;
  }, [metaQuery.data]);

  const perspective = PERSPECTIVES.find((p) => p.id === perspectiveId) ?? PERSPECTIVES[0];

  // 解析当前视角每个阶段 → 角色映射 → 目标 ItemType SID
  const resolvedStages = useMemo<ResolvedStage[]>(() => {
    return perspective.stages.map((stage) => {
      const mapping = roleMap.get(stage.role);
      if (!mapping) {
        return { ...stage, targetSid: null, targetName: null, status: "unmapped" as const };
      }
      const valid = mapping.target_exists && mapping.target_kind === "item_type";
      return {
        ...stage,
        targetSid: valid ? mapping.target_sid : null,
        targetName: mapping.target_name ?? typeNames[mapping.target_sid] ?? mapping.target_sid,
        status: valid ? ("ok" as const) : ("invalid_target" as const),
      };
    });
  }, [perspective, roleMap, typeNames]);

  const missingStages = resolvedStages.filter((s) => s.status !== "ok");
  const validStages = resolvedStages.filter((s) => s.status === "ok");
  const validSids = useMemo(() => [...new Set(validStages.map((s) => s.targetSid!))].sort(), [validStages]);

  // 需要引导面板：存在未配置角色，且用户没有选择“仅查看已配置角色”
  const needsGuide = missingStages.length > 0 && !(allowPartial && validStages.length > 0);
  const canRenderGraph = !needsGuide && validSids.length > 0;

  // 来自检查报告的定位对象详情（用于判断它属于哪个视角）
  const focusDetail = useQuery({
    queryKey: ["topology", "focus-detail", workspaceId, focusItemId],
    queryFn: ({ signal }) => fetchItemDetail(workspaceId!, focusItemId!, signal),
    enabled: !!workspaceId && !!focusItemId,
  });

  // 定位对象是否被某个视角覆盖（其类型 == 某视角某阶段映射到的 SID）
  const focusTypeSid = focusDetail.data?.item_type_sid ?? null;
  const matchedPerspective = useMemo(() => {
    if (!focusTypeSid) return null;
    return (
      PERSPECTIVES.find((p) =>
        p.stages.some((stage) => {
          const mapping = roleMap.get(stage.role);
          return mapping?.target_exists && mapping.target_kind === "item_type" && mapping.target_sid === focusTypeSid;
        }),
      ) ?? null
    );
  }, [focusTypeSid, roleMap]);

  // 自动切到能覆盖定位对象的视角 + 记录待定位节点
  useEffect(() => {
    if (!focusDetail.data) return;
    if (!matchedPerspective) {
      setPendingFocusId(null);
      setDismissedFocus(false);
      return;
    }
    if (matchedPerspective.id !== perspectiveId) {
      setPerspectiveId(matchedPerspective.id);
      setAllowPartial(false);
    }
    setPendingFocusId(focusItemId);
    setDismissedFocus(false);
  }, [focusDetail.data, matchedPerspective, perspectiveId, focusItemId]);

  // 数据加载：按阶段类型取对象（每类最多 200），再取每对象的 children 组装阶段内/跨阶段边
  const dataQuery = useQuery<TopologyData>({
    queryKey: ["topology", "data", workspaceId, validSids.join(",")],
    enabled: !!workspaceId && validSids.length > 0 && canRenderGraph,
    queryFn: async ({ signal }) => {
      const sidSet = new Set(validSids);
      const searchResults = await Promise.all(
        validSids.map((sid) => searchItems(workspaceId!, { item_type_sid: sid, limit: 200 }, signal)),
      );
      const warnings: string[] = [];
      const totals: Record<string, number> = {};
      const itemMap = new Map<string, ItemSummary>();
      validSids.forEach((sid, index) => {
        const result = searchResults[index];
        totals[sid] = result.total;
        if (result.total > result.items.length) {
          warnings.push(`类型 ${sid} 共 ${result.total} 个对象，仅加载前 ${result.items.length} 个。`);
        }
        for (const item of result.items) {
          if (!itemMap.has(item.id)) itemMap.set(item.id, item);
        }
      });

      let items = [...itemMap.values()];
      if (items.length > MAX_ITEMS) {
        warnings.push(`对象总数 ${items.length} 超过上限 ${MAX_ITEMS}，仅加载前 ${MAX_ITEMS} 个。`);
        items = items.slice(0, MAX_ITEMS);
      }
      const loadedIds = new Set(items.map((i) => i.id));

      // 边：owner 的 children 中，child 也属于本视图对象集合；同时 child 类型须在阶段 SID 集合内
      const edgeMap = new Map<string, GraphEdgeSpec>();
      await Promise.all(
        items.map(async (owner) => {
          try {
            const children = await fetchItemChildren(workspaceId!, owner.id, { limit: 200 }, signal);
            for (const group of children.groups) {
              if (group.has_more) {
                warnings.push(`对象 ${owner.external_xid} 的 ${group.part_type_name} 子节点超过 200 条，仅加载部分连线。`);
              }
              for (const edge of group.edges) {
                const child = edge.child;
                if (loadedIds.has(child.id) && sidSet.has(child.item_type_sid)) {
                  edgeMap.set(edge.part.id, {
                    id: edge.part.id,
                    source: owner.id,
                    target: child.id,
                  });
                }
              }
            }
          } catch {
            // 单个对象 children 失败不阻塞整图
          }
        }),
      );

      return { items, edges: [...edgeMap.values()], totals, warnings };
    },
  });

  // 定位对象应用：数据就绪后选中并高亮
  useEffect(() => {
    if (!pendingFocusId || !dataQuery.data) return;
    const hit = dataQuery.data.items.find((i) => i.id === pendingFocusId);
    if (hit) {
      setSelectedNodeId(hit.id);
      setInspectorItem(hit);
      setPendingFocusId(null);
    }
  }, [pendingFocusId, dataQuery.data]);

  const items = dataQuery.data?.items ?? [];
  const edges = dataQuery.data?.edges ?? [];

  const graphNodes = useMemo<GraphNodeSpec[]>(
    () =>
      items.map((item) => ({
        id: item.id,
        label: item.name || item.external_xid,
        sublabel: item.external_xid,
        typeSid: item.item_type_sid,
        typeLabel: typeNames[item.item_type_sid] ?? item.item_type_sid,
      })),
    [items, typeNames],
  );

  const colorMap = useMemo(() => {
    const sids = (metaQuery.data?.item_types ?? []).map((t) => t.sid);
    if (sids.length === 0) sids.push(...items.map((i) => i.item_type_sid));
    return assignTypeColors(sids);
  }, [metaQuery.data, items]);

  const legend = useMemo(
    () => buildLegend(graphNodes.map((n) => n.typeSid), typeNames, colorMap),
    [graphNodes, typeNames, colorMap],
  );

  const highlight = useMemo(() => {
    if (!selectedNodeId) return null;
    return computeReachHighlight(selectedNodeId, edges);
  }, [selectedNodeId, edges]);

  const handleNodeClick = (nodeId: string) => {
    if (selectedNodeId === nodeId) {
      setSelectedNodeId(null);
      return;
    }
    setSelectedNodeId(nodeId);
    const item = items.find((i) => i.id === nodeId);
    if (item) setInspectorItem(item);
  };

  const handleInspectorSelect = (item: ItemSummary) => {
    setInspectorItem(item);
    if (items.some((i) => i.id === item.id)) setSelectedNodeId(item.id);
  };

  const selectPerspective = (id: "soa" | "network") => {
    setPerspectiveId(id);
    setAllowPartial(false);
    setSelectedNodeId(null);
    setInspectorItem(null);
  };

  const dismissFocus = () => {
    setDismissedFocus(true);
    setPendingFocusId(null);
    if (focusItemId) setSearchParams({}, { replace: true });
  };

  if (!workspaceId) {
    return <Empty title="未选择 Workspace" hint="请先在顶部工具栏选择一个 Workspace。" />;
  }

  if (metaQuery.isPending) return <Loading label="加载元模型与角色映射…" />;
  if (metaQuery.isError) {
    return <ErrorPanel message={metaQuery.error instanceof Error ? metaQuery.error.message : "元模型加载失败"} onRetry={() => void metaQuery.refetch()} />;
  }

  // 定位对象存在，但不在任何拓扑视角的角色范围内（例如安全链对象 FSR/ECU）
  if (focusDetail.data && matchedPerspective === null && !dismissedFocus) {
    const fd = focusDetail.data;
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 p-6">
        <div className="max-w-lg rounded-xl border bg-card p-6 text-center shadow-sm">
          <Crosshair className="mx-auto size-6 text-muted-foreground" />
          <h3 className="mt-2 text-base font-medium">该对象不在 Topology &amp; SOA 视角范围内</h3>
          <p className="mt-1 text-sm text-muted-foreground">
            检查发现的目标对象「{fd.name || fd.external_xid}」（类型{" "}
            <span className="font-mono">{typeNames[fd.item_type_sid] ?? fd.item_type_sid}</span>）不属于当前
            Workspace 角色映射里的 SOA / 网络拓扑角色，无法在此高亮。
            可在追溯图谱中以它为起点查看上下游路径。
          </p>
          <div className="mt-4 flex justify-center gap-2">
            <Link to={`/trace?start=${fd.id}`}>
              <Button size="sm" className="gap-1.5">
                在追溯图谱中查看 <ArrowRight className="size-3.5" />
              </Button>
            </Link>
            <Button size="sm" variant="outline" onClick={dismissFocus}>
              留在拓扑视图
            </Button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col gap-2 overflow-hidden p-3">
      {/* 视角切换 + 状态 */}
      <div className="flex flex-wrap items-center gap-2">
        <div className="inline-flex rounded-md border bg-background p-0.5">
          {PERSPECTIVES.map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() => selectPerspective(p.id)}
              className={`h-7 rounded px-3 text-xs font-medium transition-colors ${
                perspectiveId === p.id ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted/60"
              }`}
              title={p.label}
            >
              {p.shortLabel}
            </button>
          ))}
        </div>

        {/* 阶段 → 映射 状态条 */}
        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
          {resolvedStages.map((stage, index) => (
            <span key={`${stage.role}-${index}`} className="inline-flex items-center gap-1">
              {index > 0 && <ArrowRight className="size-3 text-muted-foreground" />}
              <span
                className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 ${
                  stage.status === "ok"
                    ? "border-transparent bg-muted text-foreground"
                    : "border-amber-400 bg-amber-50 text-amber-800"
                }`}
                title={
                  stage.status === "ok"
                    ? `${stage.role} → ${stage.targetSid}`
                    : `${stage.role}：${stage.status === "unmapped" ? "未配置映射" : "映射目标无效"}`
                }
              >
                {stage.label}
                <span className="font-mono text-[10px] text-muted-foreground">
                  {stage.status === "ok" ? stage.targetSid : stage.role}
                </span>
              </span>
            </span>
          ))}
        </div>

        {canRenderGraph && (
          <div className="ml-auto flex items-center gap-2">
            {dataQuery.data && (
              <span className="text-xs text-muted-foreground">
                {items.length} 节点 · {edges.length} 边
                {selectedNodeId && highlight && ` · 高亮 ${highlight.nodeIds.size} 节点 / ${highlight.edgeIds.size} 边`}
              </span>
            )}
            <Button
              variant="outline"
              size="sm"
              className="h-7 gap-1.5 text-xs"
              onClick={() => void dataQuery.refetch()}
              disabled={dataQuery.isFetching}
            >
              <RefreshCw className={`size-3 ${dataQuery.isFetching ? "animate-spin" : ""}`} />
              刷新
            </Button>
          </div>
        )}
      </div>

      {/* 定位来源提示 */}
      {dismissedFocus === false && focusDetail.data && matchedPerspective && (
        <div className="flex items-center gap-2 rounded-md border border-blue-300 bg-blue-50 px-3 py-1.5 text-xs text-blue-800">
          <Crosshair className="size-3.5 shrink-0" />
          <span>
            已从一致性检查报告定位对象：<strong>{focusDetail.data.name || focusDetail.data.external_xid}</strong>
            <span className="ml-1 font-mono text-[10px]">{focusDetail.data.external_xid}</span>
            <span className="ml-2 text-blue-600">（自动切换到视角「{matchedPerspective.shortLabel}」）</span>
          </span>
          <button type="button" onClick={dismissFocus} className="ml-auto rounded p-0.5 hover:bg-blue-100" title="关闭定位">
            <X className="size-3.5" />
          </button>
        </div>
      )}

      {/* 未配置角色 → 引导面板 */}
      {needsGuide ? (
        <RoleMappingGuide
          workspaceId={workspaceId}
          perspective={perspective}
          resolvedStages={resolvedStages}
          canPartial={validStages.length > 0}
          onPartial={() => setAllowPartial(true)}
        />
      ) : dataQuery.isLoading ? (
        <Loading label="加载拓扑对象与连线…" />
      ) : dataQuery.isError ? (
        <ErrorPanel
          message={dataQuery.error instanceof Error ? dataQuery.error.message : "拓扑数据加载失败"}
          onRetry={() => void dataQuery.refetch()}
        />
      ) : items.length === 0 ? (
        <Empty
          title="当前视角下没有对象"
          hint="角色映射的目标类型在库中没有对象；请检查角色映射或先导入数据。"
        />
      ) : (
        <>
          {(dataQuery.data?.warnings.length ?? 0) > 0 && (
            <div className="flex items-start gap-1.5 rounded-md border border-amber-300 bg-amber-50 px-2.5 py-1.5 text-[11px] text-amber-900">
              <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
              <span>{dataQuery.data!.warnings.join(" ")}</span>
            </div>
          )}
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
          <div className="flex min-h-0 flex-1 gap-2">
            <div className="relative min-w-0 flex-1 overflow-hidden rounded-md border bg-slate-50">
              <GraphCanvas
                nodes={graphNodes}
                edges={edges}
                direction="RIGHT"
                typeColors={colorMap}
                highlightNodeIds={highlight?.nodeIds ?? null}
                highlightEdgeIds={highlight?.edgeIds ?? null}
                selectedNodeId={selectedNodeId}
                onNodeClick={handleNodeClick}
                onPaneClick={() => setSelectedNodeId(null)}
              />
              {selectedNodeId && (
                <div className="pointer-events-none absolute bottom-2 left-1/2 -translate-x-1/2 rounded-full bg-foreground/80 px-3 py-1 text-[11px] text-background">
                  已高亮上下游路径 · 点击空白处取消
                </div>
              )}
            </div>
            <aside className="w-80 shrink-0 overflow-hidden rounded-md border bg-background">
              <Inspector item={inspectorItem} onSelect={handleInspectorSelect} />
            </aside>
          </div>
        </>
      )}
    </div>
  );
}

/** 任意必需角色未配置映射时的引导配置面板。 */
function RoleMappingGuide({
  workspaceId,
  perspective,
  resolvedStages,
  canPartial,
  onPartial,
}: {
  workspaceId: string;
  perspective: PerspectiveDef;
  resolvedStages: ResolvedStage[];
  canPartial: boolean;
  onPartial: () => void;
}) {
  const missing = resolvedStages.filter((s) => s.status !== "ok");
  const exampleMissing = missing.map((s) => ({
    logical_role: s.role,
    target_sid: `<${s.label} 对应的 ItemType SID>`,
    description: `${s.label}（${s.role}）映射，示例占位，请替换为实际 ItemType SID`,
  }));

  return (
    <div className="min-h-0 flex-1 overflow-auto">
      <div className="mx-auto max-w-2xl rounded-xl border bg-card p-6 shadow-sm">
        <div className="flex items-start gap-3">
          <span className="mt-0.5 inline-flex size-8 shrink-0 items-center justify-center rounded-full bg-amber-100 text-amber-700">
            <AlertTriangle className="size-4" />
          </span>
          <div>
            <h3 className="text-base font-semibold">视角「{perspective.shortLabel}」需要补充角色映射</h3>
            <p className="mt-1 text-sm text-muted-foreground">
              该视图不写死任何 SID，完全依据当前 Workspace 的 <code className="rounded bg-muted px-1">role_mappings</code>{" "}
              解析各阶段对象类型。以下逻辑角色尚未映射到有效的 ItemType：
            </p>
          </div>
        </div>

        <table className="mt-4 w-full text-left text-xs">
          <thead>
            <tr className="border-b text-muted-foreground">
              <th className="py-1.5 pr-2">阶段</th>
              <th className="py-1.5 pr-2">逻辑角色（logical_role）</th>
              <th className="py-1.5">映射状态</th>
            </tr>
          </thead>
          <tbody>
            {resolvedStages.map((stage, index) => (
              <tr key={`${stage.role}-${index}`} className="border-b last:border-0">
                <td className="py-1.5 pr-2">{stage.label}</td>
                <td className="py-1.5 pr-2 font-mono">{stage.role}</td>
                <td className="py-1.5">
                  {stage.status === "ok" ? (
                    <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] text-emerald-800">
                      已映射 → {stage.targetName}（{stage.targetSid}）
                    </span>
                  ) : stage.status === "unmapped" ? (
                    <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] text-amber-800">未配置映射</span>
                  ) : (
                    <span className="rounded-full bg-red-100 px-2 py-0.5 text-[10px] text-red-800">
                      目标不是有效的 ItemType
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>

        <div className="mt-4 rounded-lg border bg-muted/30 p-3">
          <div className="text-xs font-medium">配置方法（二选一）</div>
          <ol className="mt-1.5 list-decimal space-y-1 pl-4 text-xs text-muted-foreground">
            <li>
              在「数据结构 → 角色映射」页面（或调用 <code className="rounded bg-muted px-1">PUT /api/v1/workspaces/{"{workspace_id}"}/meta/role-mappings</code>）
              补全映射 —— 请求体与 <code className="rounded bg-muted px-1">roles.json</code> 同构：
            </li>
            <li>
              或上传完整 <code className="rounded bg-muted px-1">roles.json</code>：{" "}
              <code className="rounded bg-muted px-1">POST /api/v1/workspaces/{"{workspace_id}"}/meta/role-mappings/import</code>
            </li>
          </ol>
          <pre className="mt-2 max-h-56 overflow-auto rounded bg-slate-900 p-2.5 font-mono text-[11px] leading-relaxed text-slate-100">
{JSON.stringify(
  {
    workspace_id: workspaceId,
    roles: [
      "…保留现有映射…",
      ...exampleMissing,
    ],
  },
  null,
  2,
)}
          </pre>
        </div>

        <div className="mt-4 flex items-center justify-end gap-2">
          {canPartial && (
            <Button variant="outline" size="sm" onClick={onPartial}>
              忽略缺失角色，仅查看已配置阶段（{resolvedStages.length - missing.length}/{resolvedStages.length}）
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}
