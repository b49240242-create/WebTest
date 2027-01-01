import { useQuery } from "@tanstack/react-query";
import { ArrowDownRight, ArrowUpLeft } from "lucide-react";

import { fetchItemChildren, fetchItemReferences, type ItemSummary } from "@/api/api";
import { Empty, ErrorPanel, Loading } from "@/components/common/States";
import { useWorkspaceStore } from "@/stores/appStore";

/** 右侧 Inspector：当前对象的上下游引用列表（点击联动切换详情）。 */
export function Inspector({
  item,
  onSelect,
}: {
  item: ItemSummary | null;
  onSelect: (item: ItemSummary) => void;
}) {
  const workspaceId = useWorkspaceStore((state) => state.currentWorkspaceId);

  const references = useQuery({
    queryKey: ["item", "references", workspaceId, item?.id],
    queryFn: ({ signal }) => fetchItemReferences(workspaceId!, item!.id, { limit: 50 }, signal),
    enabled: workspaceId !== null && item !== null,
  });
  const children = useQuery({
    queryKey: ["item", "children", workspaceId, item?.id],
    queryFn: ({ signal }) => fetchItemChildren(workspaceId!, item!.id, { limit: 50 }, signal),
    enabled: workspaceId !== null && item !== null,
  });

  if (!item) {
    return (
      <div className="flex h-full items-center justify-center p-4">
        <Empty title="Inspector" hint="选中对象后展示上下游引用。" />
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      <div className="flex h-9 shrink-0 items-center border-b px-3">
        <span className="text-xs font-medium text-muted-foreground">Inspector · {item.name || item.external_xid}</span>
      </div>
      <div className="min-h-0 flex-1 overflow-auto p-3">
        {/* 上游引用（Where Used） */}
        <section>
          <h4 className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
            <ArrowUpLeft className="size-3.5" />
            被引用（Where Used）
            {references.data && <span className="tabular-nums">· {references.data.total}</span>}
          </h4>
          {references.isPending ? (
            <Loading className="p-3" />
          ) : references.isError ? (
            <ErrorPanel message={String(references.error)} onRetry={() => references.refetch()} />
          ) : references.data.references.length === 0 ? (
            <p className="mt-1 text-xs text-muted-foreground/70">无上游引用</p>
          ) : (
            <ul className="mt-1.5 space-y-1">
              {references.data.references.map((reference) => (
                <li key={reference.part.id}>
                  <button
                    type="button"
                    onClick={() => onSelect(reference.owner)}
                    className="flex w-full items-center justify-between rounded border px-2 py-1 text-left text-xs hover:bg-muted/60"
                  >
                    <span className="min-w-0 truncate">{reference.owner.name || reference.owner.external_xid}</span>
                    <span className="ml-2 shrink-0 rounded bg-muted px-1 font-mono text-[10px] text-muted-foreground">
                      {reference.part.part_type_sid}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>

        {/* 下游子节点 */}
        <section className="mt-4">
          <h4 className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
            <ArrowDownRight className="size-3.5" />
            下游子节点
            {children.data && <span className="tabular-nums">· {children.data.total_edges}</span>}
          </h4>
          {children.isPending ? (
            <Loading className="p-3" />
          ) : children.isError ? (
            <ErrorPanel message={String(children.error)} onRetry={() => children.refetch()} />
          ) : children.data.groups.length === 0 ? (
            <p className="mt-1 text-xs text-muted-foreground/70">无下游子节点</p>
          ) : (
            <ul className="mt-1.5 space-y-2">
              {children.data.groups.map((group) => (
                <li key={group.part_type_sid}>
                  <div className="flex items-center justify-between text-[11px] text-muted-foreground">
                    <span>{group.part_type_name}</span>
                    <span className="tabular-nums">{group.total}</span>
                  </div>
                  <ul className="mt-1 space-y-1">
                    {group.edges.map((edge) => (
                      <li key={edge.part.id}>
                        <button
                          type="button"
                          onClick={() => onSelect(edge.child)}
                          className="flex w-full items-center justify-between rounded border px-2 py-1 text-left text-xs hover:bg-muted/60"
                        >
                          <span className="min-w-0 truncate">{edge.child.name || edge.child.external_xid}</span>
                          <span className="ml-2 shrink-0 rounded bg-muted px-1 font-mono text-[10px] text-muted-foreground">
                            {edge.child.item_type_sid}
                          </span>
                        </button>
                      </li>
                    ))}
                    {group.has_more && (
                      <li className="px-2 text-[11px] text-muted-foreground/70">
                        … 共 {group.total} 个（更多请在详情页查看）
                      </li>
                    )}
                  </ul>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}
