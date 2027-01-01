import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useVirtualizer } from "@tanstack/react-virtual";
import { ChevronDown, ChevronRight, FolderTree, Loader2, RefreshCw } from "lucide-react";

import {
  fetchItemChildren,
  fetchMetaDictionary,
  searchItems,
  type ChildGroup,
  type ItemSummary,
} from "@/api/api";
import { ErrorPanel, Loading } from "@/components/common/States";
import { useWorkspaceStore } from "@/stores/appStore";

type NodeKind = "type" | "group" | "item";

interface TreeNode {
  key: string;
  depth: number;
  kind: NodeKind;
  label: string;
  sub?: string;
  itemId?: string;
  item?: ItemSummary;
  typeSid?: string;
  expandable: boolean;
  /** group 头节点 */
  groupTotal?: number;
}

type ChildrenState = TreeNode[] | "loading" | "error";

const ROW_HEIGHT = 28;

/** 虚拟化懒加载结构树：类型 → 对象 → 关系子节点（按 PartType 分组，可无限下钻）。 */
export function StructureTree({ selectedItemId, onSelect }: { selectedItemId: string | null; onSelect: (item: ItemSummary) => void }) {
  const workspaceId = useWorkspaceStore((state) => state.currentWorkspaceId);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [childrenMap, setChildrenMap] = useState<Record<string, ChildrenState>>({});
  const scrollRef = useRef<HTMLDivElement>(null);

  const dictionary = useQuery({
    queryKey: ["meta", "dictionary", workspaceId],
    queryFn: ({ signal }) => fetchMetaDictionary(workspaceId!, signal),
    enabled: workspaceId !== null,
  });

  // 根层：ItemType 列表
  const rootNodes: TreeNode[] = useMemo(() => {
    const itemTypes = dictionary.data?.item_types ?? [];
    return itemTypes.map((it: { sid: string; name: string }) => ({
      key: `type:${it.sid}`,
      depth: 0,
      kind: "type" as const,
      label: it.name || it.sid,
      sub: it.sid,
      typeSid: it.sid,
      expandable: true,
    }));
  }, [dictionary.data]);

  const loadChildren = useCallback(
    async (node: TreeNode): Promise<TreeNode[]> => {
      if (node.kind === "type") {
        const data = await searchItems(workspaceId!, { item_type_sid: node.typeSid, limit: 200 });
        const nodes: TreeNode[] = data.items.map((item) => ({
          key: `item:${node.key}:${item.id}`,
          depth: node.depth + 1,
          kind: "item",
          label: item.name || item.external_xid,
          sub: item.external_xid,
          itemId: item.id,
          item,
          typeSid: item.item_type_sid,
          expandable: true,
        }));
        if (data.has_more) {
          nodes.push({
            key: `more:${node.key}`,
            depth: node.depth + 1,
            kind: "group",
            label: `… 共 ${data.total} 个，仅显示前 ${data.items.length} 个`,
            expandable: false,
          });
        }
        return nodes;
      }
      if (node.kind === "item") {
        const data = await fetchItemChildren(workspaceId!, node.itemId!, { limit: 50 });
        const nodes: TreeNode[] = [];
        for (const group of data.groups) {
          nodes.push({
            key: `group:${node.key}:${group.part_type_sid}`,
            depth: node.depth + 1,
            kind: "group",
            label: group.part_type_name,
            sub: `${group.total}${group.has_more ? "+" : ""}`,
            groupTotal: group.total,
            expandable: false,
          });
          for (const edge of group.edges) {
            nodes.push({
              key: `item:${node.key}:${edge.child.id}`,
              depth: node.depth + 2,
              kind: "item",
              label: edge.child.name || edge.child.external_xid,
              sub: edge.child.external_xid,
              itemId: edge.child.id,
              item: edge.child,
              typeSid: edge.child.item_type_sid,
              expandable: true,
            });
          }
        }
        if (nodes.length === 0) {
          nodes.push({
            key: `empty:${node.key}`,
            depth: node.depth + 1,
            kind: "group",
            label: "（无下游子节点）",
            expandable: false,
          });
        }
        return nodes;
      }
      return [];
    },
    [workspaceId],
  );

  const toggle = async (node: TreeNode) => {
    if (!node.expandable || workspaceId === null) return;
    const next = new Set(expanded);
    if (next.has(node.key)) {
      next.delete(node.key);
      setExpanded(next);
      return;
    }
    next.add(node.key);
    setExpanded(next);
    if (!childrenMap[node.key]) {
      setChildrenMap((prev) => ({ ...prev, [node.key]: "loading" }));
      try {
        const children = await loadChildren(node);
        setChildrenMap((prev) => ({ ...prev, [node.key]: children }));
      } catch (error) {
        console.error(error);
        setChildrenMap((prev) => ({ ...prev, [node.key]: "error" }));
      }
    }
  };

  // 展开可见树（DFS）
  const visible: TreeNode[] = useMemo(() => {
    const walk = (nodes: TreeNode[]): TreeNode[] => {
      const result: TreeNode[] = [];
      for (const node of nodes) {
        result.push(node);
        if (expanded.has(node.key)) {
          const state = childrenMap[node.key];
          if (Array.isArray(state)) result.push(...walk(state));
        }
      }
      return result;
    };
    return walk(rootNodes);
  }, [rootNodes, expanded, childrenMap]);

  const virtualizer = useVirtualizer({
    count: visible.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => ROW_HEIGHT,
    overscan: 12,
  });

  // URL/外部选中：展开包含该 item 的类型层（浅层尝试）
  useEffect(() => {
    if (!selectedItemId) return;
    // 尝试在已加载的树中找到该节点并滚动
    const index = visible.findIndex((node) => node.itemId === selectedItemId);
    if (index >= 0) virtualizer.scrollToIndex(index, { align: "center" });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedItemId]);

  if (workspaceId === null) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-2 p-6 text-sm text-muted-foreground">
        <FolderTree className="size-6" />
        请先选择 Workspace
      </div>
    );
  }
  if (dictionary.isPending) return <Loading label="加载元模型…" />;
  if (dictionary.isError) {
    return <ErrorPanel message={String(dictionary.error)} onRetry={() => dictionary.refetch()} />;
  }

  return (
    <div className="flex h-full flex-col">
      <div className="flex h-9 shrink-0 items-center justify-between border-b px-3">
        <span className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
          <FolderTree className="size-3.5" />
          结构树（{visible.length} 个可见节点）
        </span>
        <button
          type="button"
          onClick={() => {
            setExpanded(new Set());
            setChildrenMap({});
            void dictionary.refetch();
          }}
          className="rounded p-1 text-muted-foreground hover:bg-muted"
          title="折叠全部并刷新"
        >
          <RefreshCw className="size-3.5" />
        </button>
      </div>
      <div ref={scrollRef} className="min-h-0 flex-1 overflow-auto">
        <div style={{ height: virtualizer.getTotalSize(), position: "relative" }}>
          {virtualizer.getVirtualItems().map((virtualRow) => {
            const node = visible[virtualRow.index];
            const isExpanded = expanded.has(node.key);
            const childState = childrenMap[node.key];
            const selected = node.itemId === selectedItemId;
            return (
              <div
                key={node.key}
                data-index={virtualRow.index}
                ref={virtualizer.measureElement}
                style={{
                  position: "absolute",
                  top: 0,
                  left: 0,
                  width: "100%",
                  height: ROW_HEIGHT,
                  transform: `translateY(${virtualRow.start}px)`,
                }}
              >
                <button
                  type="button"
                  onClick={() => (node.kind === "item" && node.item ? onSelect(node.item) : toggle(node))}
                  className={`flex h-full w-full items-center gap-1 px-2 text-left text-sm transition-colors ${
                    selected ? "bg-primary/10 font-medium" : "hover:bg-muted/60"
                  }`}
                  style={{ paddingLeft: 8 + node.depth * 16 }}
                >
                  {node.kind === "item" ? (
                    isExpanded ? (
                      <ChevronDown className="size-3.5 shrink-0 text-muted-foreground" />
                    ) : (
                      <ChevronRight className="size-3.5 shrink-0 text-muted-foreground" />
                    )
                  ) : node.kind === "type" ? (
                    isExpanded ? (
                      <ChevronDown className="size-3.5 shrink-0 text-muted-foreground" />
                    ) : (
                      <ChevronRight className="size-3.5 shrink-0 text-muted-foreground" />
                    )
                  ) : (
                    <span className="size-3.5 shrink-0" />
                  )}
                  <span className="min-w-0 truncate">{node.label}</span>
                  {node.sub && node.kind !== "type" && (
                    <span className="ml-auto shrink-0 font-mono text-[10px] text-muted-foreground">{node.sub}</span>
                  )}
                  {node.sub && node.kind === "type" && (
                    <span className="ml-auto shrink-0 font-mono text-[10px] text-muted-foreground">{node.sub}</span>
                  )}
                  {childState === "loading" && <Loader2 className="size-3 shrink-0 animate-spin text-muted-foreground" />}
                </button>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

export type { ChildGroup };
