import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { CornerDownLeft, Loader2, Search } from "lucide-react";

import { searchItems, type ItemSummary } from "@/api/api";
import { useWorkspaceStore } from "@/stores/appStore";

/** 全局模糊搜索弹窗（Ctrl+K）：名称 / external_xid 模糊匹配 + 类型过滤。 */
export function SearchDialog({
  open,
  onClose,
  onSelect,
}: {
  open: boolean;
  onClose: () => void;
  onSelect: (item: ItemSummary) => void;
}) {
  const workspaceId = useWorkspaceStore((state) => state.currentWorkspaceId);
  const [query, setQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState("");
  const [cursor, setCursor] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  const enabled = open && workspaceId !== null;
  const { data, isFetching } = useQuery({
    queryKey: ["search", workspaceId, query, typeFilter],
    queryFn: ({ signal }) =>
      searchItems(
        workspaceId!,
        { q: query || undefined, item_type_sid: typeFilter || undefined, limit: 20 },
        signal,
      ),
    enabled,
    staleTime: 5_000,
  });

  useEffect(() => {
    if (open) {
      setQuery("");
      setCursor(0);
      setTimeout(() => inputRef.current?.focus(), 30);
    }
  }, [open]);

  if (!open) return null;
  const items = data?.items ?? [];

  const handleKeyDown = (event: React.KeyboardEvent) => {
    if (event.key === "Escape") {
      onClose();
    } else if (event.key === "ArrowDown") {
      event.preventDefault();
      setCursor((c) => Math.min(c + 1, items.length - 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setCursor((c) => Math.max(c - 1, 0));
    } else if (event.key === "Enter" && items[cursor]) {
      onSelect(items[cursor]);
      onClose();
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/40 pt-[12vh]"
      onClick={onClose}
      role="presentation"
    >
      <div
        className="w-full max-w-xl overflow-hidden rounded-xl border bg-background shadow-lg"
        onClick={(event) => event.stopPropagation()}
        role="dialog"
        aria-modal="true"
      >
        <div className="flex items-center gap-2 border-b px-3">
          <Search className="size-4 text-muted-foreground" />
          <input
            ref={inputRef}
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setCursor(0);
            }}
            onKeyDown={handleKeyDown}
            placeholder={workspaceId ? "搜索名称 / external_xid…" : "请先在顶栏选择 Workspace"}
            className="h-11 flex-1 bg-transparent text-sm outline-none"
          />
          {isFetching && <Loader2 className="size-4 animate-spin text-muted-foreground" />}
          <input
            value={typeFilter}
            onChange={(event) => setTypeFilter(event.target.value.toUpperCase())}
            placeholder="类型过滤"
            className="h-7 w-28 rounded border bg-muted/50 px-2 text-xs outline-none"
          />
        </div>
        <ul className="max-h-80 overflow-auto py-1">
          {items.length === 0 && (
            <li className="px-4 py-6 text-center text-sm text-muted-foreground">
              {workspaceId ? (query ? "无匹配结果" : "输入关键词开始搜索") : "未选择 Workspace"}
            </li>
          )}
          {items.map((item, index) => (
            <li key={item.id}>
              <button
                type="button"
                onClick={() => {
                  onSelect(item);
                  onClose();
                }}
                className={`flex w-full items-center justify-between px-4 py-2 text-left text-sm ${
                  index === cursor ? "bg-muted" : "hover:bg-muted/60"
                }`}
              >
                <span className="min-w-0 truncate">
                  <span className="font-medium">{item.name || item.external_xid}</span>
                  <span className="ml-2 rounded bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground">
                    {item.item_type_sid}
                  </span>
                </span>
                <span className="ml-3 shrink-0 font-mono text-xs text-muted-foreground">{item.external_xid}</span>
              </button>
            </li>
          ))}
        </ul>
        <div className="flex items-center gap-3 border-t px-4 py-2 text-[11px] text-muted-foreground">
          <span className="flex items-center gap-1">
            <CornerDownLeft className="size-3" /> 打开
          </span>
          <span>↑↓ 切换</span>
          <span>Esc 关闭</span>
        </div>
      </div>
    </div>
  );
}
