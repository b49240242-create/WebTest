import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type SortingState,
} from "@tanstack/react-table";
import { ChevronDown, ChevronUp, Columns3, Download, Save, Trash2 } from "lucide-react";

import {
  createViewConfig,
  deleteViewConfig,
  exportGridExcel,
  fetchMetaDictionary,
  fetchViewConfigs,
  searchItems,
  type ExportColumnSpec,
  type ItemSummary,
  type ViewConfigOut,
} from "@/api/api";
import { Button } from "@/components/ui/button";
import { Empty, ErrorPanel, Loading } from "@/components/common/States";
import { useWorkspaceStore } from "@/stores/appStore";

type ColumnKind = "field" | "attribute" | "count";

interface GridColumnConfig {
  kind: ColumnKind;
  key: string;
  header: string;
}

const FIELD_COLUMNS: GridColumnConfig[] = [
  { kind: "field", key: "external_xid", header: "External ID" },
  { kind: "field", key: "name", header: "Name" },
  { kind: "field", key: "item_type_sid", header: "Item Type" },
  { kind: "field", key: "status", header: "Status" },
  { kind: "field", key: "version_label", header: "Version" },
  { kind: "field", key: "library_name", header: "Library" },
];

const COUNT_COLUMNS: GridColumnConfig[] = [
  { kind: "count", key: "outgoing_total", header: "下游边数" },
  { kind: "count", key: "incoming_total", header: "上游边数" },
];

const STATUS_OPTIONS = ["InWork", "InReview", "Released", "Deprecated"];

function cellText(item: ItemSummary, col: GridColumnConfig): string {
  if (col.kind === "count") {
    const value = col.key === "outgoing_total" ? item.outgoing_total : item.incoming_total;
    return value === null || value === undefined ? "" : String(value);
  }
  if (col.kind === "attribute") {
    const value = item.attributes?.[col.key];
    return value === null || value === undefined ? "" : String(value);
  }
  const record = item as unknown as Record<string, unknown>;
  const value = record[col.key];
  if (value === null || value === undefined) return "";
  return String(value);
}

/** Grid 矩阵视图（TASK-015）：可配置列 / 排序 / 筛选 / 视图配置保存 / Excel 导出。 */
export function GridViewPage() {
  const { currentWorkspaceId } = useWorkspaceStore();
  const queryClient = useQueryClient();

  const [itemTypeSid, setItemTypeSid] = useState("");
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [sorting, setSorting] = useState<SortingState>([]);
  const [hiddenKeys, setHiddenKeys] = useState<Set<string>>(new Set());
  const [showColumnPanel, setShowColumnPanel] = useState(false);
  const [viewName, setViewName] = useState("");
  const [activeViewId, setActiveViewId] = useState<string>("");
  const [message, setMessage] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  const metaQuery = useQuery({
    queryKey: ["meta-dictionary", currentWorkspaceId],
    queryFn: ({ signal }) => fetchMetaDictionary(currentWorkspaceId!, signal),
    enabled: !!currentWorkspaceId,
    staleTime: 60_000,
  });

  const viewsQuery = useQuery({
    queryKey: ["view-configs", currentWorkspaceId],
    queryFn: ({ signal }) => fetchViewConfigs(currentWorkspaceId!, { view_type: "grid" }, signal),
    enabled: !!currentWorkspaceId,
  });

  const itemsQuery = useQuery({
    queryKey: ["grid-items", currentWorkspaceId, itemTypeSid, status, q],
    queryFn: ({ signal }) =>
      searchItems(
        currentWorkspaceId!,
        {
          item_type_sid: itemTypeSid || undefined,
          status: status || undefined,
          q: q || undefined,
          limit: 200,
          include_counts: true,
        },
        signal,
      ),
    enabled: !!currentWorkspaceId,
  });

  // 属性列：选中类型时用元模型绑定属性；未选类型时取当前行集的属性键并集
  const attributeColumns = useMemo<GridColumnConfig[]>(() => {
    if (itemTypeSid) {
      const def = metaQuery.data?.item_types.find((t) => t.sid === itemTypeSid);
      return (def?.attributes ?? []).map((a) => ({
        kind: "attribute" as const,
        key: a.sid,
        header: a.name,
      }));
    }
    const keys = new Set<string>();
    for (const item of itemsQuery.data?.items ?? []) {
      Object.keys(item.attributes ?? {}).forEach((k) => keys.add(k));
    }
    return [...keys].sort().map((k) => ({ kind: "attribute", key: k, header: k }));
  }, [itemTypeSid, metaQuery.data, itemsQuery.data]);

  const allColumns = useMemo(
    () => [...FIELD_COLUMNS, ...attributeColumns, ...COUNT_COLUMNS],
    [attributeColumns],
  );
  const visibleColumns = useMemo(
    () => allColumns.filter((c) => !hiddenKeys.has(`${c.kind}:${c.key}`)),
    [allColumns, hiddenKeys],
  );

  const rows = itemsQuery.data?.items ?? [];

  const tableColumns = useMemo<ColumnDef<ItemSummary, unknown>[]>(
    () =>
      visibleColumns.map((col) => ({
        id: `${col.kind}:${col.key}`,
        header: col.header,
        accessorFn: (item) => cellText(item, col),
        cell: (info) => <span className="truncate">{String(info.getValue() ?? "")}</span>,
      })),
    [visibleColumns],
  );

  const table = useReactTable({
    data: rows,
    columns: tableColumns,
    state: { sorting },
    onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
  });

  // ----- 导出 -----
  const exportMutation = useMutation({
    mutationFn: async () => {
      const columns: ExportColumnSpec[] = visibleColumns.map((c) => ({
        kind: c.kind,
        key: c.key,
        header: c.header,
      }));
      return exportGridExcel(currentWorkspaceId!, {
        q: q || null,
        item_type_sid: itemTypeSid || null,
        status: status || null,
        title: viewName || "Grid Export",
        columns,
      });
    },
    onSuccess: ({ filename, blob }) => {
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename;
      anchor.click();
      URL.revokeObjectURL(url);
      setMessage({ kind: "ok", text: `已导出 ${filename}（${rows.length} 行 × ${visibleColumns.length} 列）` });
    },
    onError: (error: Error) => setMessage({ kind: "err", text: error.message }),
  });

  // ----- 视图配置 -----
  const saveViewMutation = useMutation({
    mutationFn: () => {
      const config = {
        columns: visibleColumns.map((c) => ({ kind: c.kind, key: c.key, header: c.header })),
        hidden: [...hiddenKeys],
        filters: { item_type_sid: itemTypeSid || null, status: status || null, q: q || null },
        sort: sorting,
      };
      return createViewConfig(currentWorkspaceId!, {
        name: viewName.trim() || `Grid 视图 ${new Date().toLocaleString()}`,
        view_type: "grid",
        config: config as Record<string, unknown>,
        is_shared: true,
      });
    },
    onSuccess: (created) => {
      setActiveViewId(created.id);
      setViewName(created.name);
      setMessage({ kind: "ok", text: `视图配置「${created.name}」已保存` });
      void queryClient.invalidateQueries({ queryKey: ["view-configs", currentWorkspaceId] });
    },
    onError: (error: Error) => setMessage({ kind: "err", text: error.message }),
  });

  const deleteViewMutation = useMutation({
    mutationFn: () => deleteViewConfig(currentWorkspaceId!, activeViewId),
    onSuccess: () => {
      setActiveViewId("");
      setViewName("");
      setMessage({ kind: "ok", text: "视图配置已删除" });
      void queryClient.invalidateQueries({ queryKey: ["view-configs", currentWorkspaceId] });
    },
    onError: (error: Error) => setMessage({ kind: "err", text: error.message }),
  });

  const applyView = (view: ViewConfigOut) => {
    const config = view.config as {
      hidden?: string[];
      filters?: { item_type_sid?: string | null; status?: string | null; q?: string | null };
      sort?: SortingState;
    };
    setActiveViewId(view.id);
    setViewName(view.name);
    setItemTypeSid(config.filters?.item_type_sid ?? "");
    setStatus(config.filters?.status ?? "");
    setQ(config.filters?.q ?? "");
    setHiddenKeys(new Set(config.hidden ?? []));
    setSorting(config.sort ?? []);
    setMessage({ kind: "ok", text: `已加载视图「${view.name}」` });
  };

  if (!currentWorkspaceId) {
    return <Empty title="未选择 Workspace" hint="请先在顶部工具栏选择一个 Workspace。" />;
  }

  return (
    <div className="flex h-full flex-col gap-3 overflow-auto p-4">
      {/* 工具栏 */}
      <div className="flex flex-wrap items-center gap-2">
        <select
          aria-label="按类型筛选"
          value={itemTypeSid}
          onChange={(e) => setItemTypeSid(e.target.value)}
          className="h-8 rounded-md border bg-background px-2 text-sm hover:bg-muted/60"
        >
          <option value="">全部类型</option>
          {(metaQuery.data?.item_types ?? []).map((t) => (
            <option key={t.sid} value={t.sid}>
              {t.name}（{t.sid}）
            </option>
          ))}
        </select>

        <select
          aria-label="按状态筛选"
          value={status}
          onChange={(e) => setStatus(e.target.value)}
          className="h-8 rounded-md border bg-background px-2 text-sm hover:bg-muted/60"
        >
          <option value="">全部状态</option>
          {STATUS_OPTIONS.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </select>

        <input
          aria-label="名称搜索"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="搜索名称 / ID…"
          className="h-8 w-52 rounded-md border bg-background px-2 text-sm"
        />

        <span className="mx-1 h-5 w-px bg-border" />

        {/* 已保存视图 */}
        <select
          aria-label="加载已保存视图"
          value={activeViewId}
          onChange={(e) => {
            const view = (viewsQuery.data?.items ?? []).find((v) => v.id === e.target.value);
            if (view) applyView(view);
          }}
          className="h-8 max-w-48 rounded-md border bg-background px-2 text-sm hover:bg-muted/60"
        >
          <option value="">已保存视图…</option>
          {(viewsQuery.data?.items ?? []).map((v) => (
            <option key={v.id} value={v.id}>
              {v.name}
            </option>
          ))}
        </select>

        <input
          aria-label="视图名称"
          value={viewName}
          onChange={(e) => setViewName(e.target.value)}
          placeholder="视图名称"
          className="h-8 w-36 rounded-md border bg-background px-2 text-sm"
        />
        <Button variant="outline" size="sm" className="h-8 gap-1.5" onClick={() => saveViewMutation.mutate()} disabled={saveViewMutation.isPending}>
          <Save className="size-3.5" /> 保存视图
        </Button>
        {activeViewId && (
          <Button
            variant="ghost"
            size="sm"
            className="h-8 gap-1.5 text-destructive"
            onClick={() => deleteViewMutation.mutate()}
            disabled={deleteViewMutation.isPending}
          >
            <Trash2 className="size-3.5" /> 删除
          </Button>
        )}

        <span className="mx-1 h-5 w-px bg-border" />

        {/* 列配置 */}
        <div className="relative">
          <Button variant="outline" size="sm" className="h-8 gap-1.5" onClick={() => setShowColumnPanel((v) => !v)}>
            <Columns3 className="size-3.5" /> 列（{visibleColumns.length}/{allColumns.length}）
            <ChevronDown className="size-3" />
          </Button>
          {showColumnPanel && (
            <div className="absolute left-0 top-9 z-20 max-h-72 w-64 overflow-auto rounded-md border bg-background p-2 shadow-lg">
              {allColumns.map((col) => {
                const id = `${col.kind}:${col.key}`;
                const checked = !hiddenKeys.has(id);
                return (
                  <label key={id} className="flex cursor-pointer items-center gap-2 rounded px-2 py-1 text-sm hover:bg-muted/60">
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => {
                        setHiddenKeys((prev) => {
                          const next = new Set(prev);
                          if (checked) next.add(id);
                          else next.delete(id);
                          return next;
                        });
                      }}
                    />
                    <span className="truncate">{col.header}</span>
                    <span className="ml-auto text-[10px] text-muted-foreground">{col.kind}</span>
                  </label>
                );
              })}
            </div>
          )}
        </div>

        <Button size="sm" className="h-8 gap-1.5" onClick={() => exportMutation.mutate()} disabled={exportMutation.isPending}>
          <Download className="size-3.5" /> 导出 Excel
        </Button>

        <span className="ml-auto text-xs text-muted-foreground">
          {itemsQuery.data ? `${rows.length} / ${itemsQuery.data.total} 行` : ""}
        </span>
      </div>

      {message && (
        <div
          className={`rounded-md border px-3 py-1.5 text-sm ${
            message.kind === "ok"
              ? "border-emerald-300 bg-emerald-50 text-emerald-800"
              : "border-destructive/40 bg-destructive/10 text-destructive"
          }`}
        >
          {message.text}
        </div>
      )}

      {/* 数据区 */}
      {itemsQuery.isLoading ? (
        <Loading label="加载矩阵数据…" />
      ) : itemsQuery.isError ? (
        <ErrorPanel
          message={itemsQuery.error instanceof Error ? itemsQuery.error.message : "加载失败"}
          onRetry={() => void itemsQuery.refetch()}
        />
      ) : rows.length === 0 ? (
        <Empty title="没有匹配的对象" hint="调整筛选条件后重试。" />
      ) : (
        <div className="min-w-0 flex-1 overflow-auto rounded-md border">
          <table className="w-full border-collapse text-sm">
            <thead className="sticky top-0 z-10 bg-muted">
              {table.getHeaderGroups().map((headerGroup) => (
                <tr key={headerGroup.id}>
                  {headerGroup.headers.map((header) => {
                    const sorted = header.column.getIsSorted();
                    return (
                      <th
                        key={header.id}
                        className="cursor-pointer select-none whitespace-nowrap border-b px-3 py-2 text-left font-medium"
                        onClick={header.column.getToggleSortingHandler()}
                        title="点击排序"
                      >
                        <span className="inline-flex items-center gap-1">
                          {flexRender(header.column.columnDef.header, header.getContext())}
                          {sorted === "asc" && <ChevronUp className="size-3" />}
                          {sorted === "desc" && <ChevronDown className="size-3" />}
                        </span>
                      </th>
                    );
                  })}
                </tr>
              ))}
            </thead>
            <tbody>
              {table.getRowModel().rows.map((row) => (
                <tr key={row.id} className="hover:bg-muted/40">
                  {row.getVisibleCells().map((cell) => (
                    <td key={cell.id} className="max-w-80 border-b px-3 py-1.5">
                      {flexRender(cell.column.columnDef.cell, cell.getContext())}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
