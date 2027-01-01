import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, Search } from "lucide-react";
import { Link, useLocation } from "react-router-dom";

import {
  fetchWorkspaces,
  type WorkspaceSummary,
} from "@/api/api";
import { Button } from "@/components/ui/button";
import { useWorkspaceStore } from "@/stores/appStore";

const NAV_ITEMS = [
  { to: "/overview", label: "Overview", hint: "概览仪表盘" },
  { to: "/explorer", label: "Explorer", hint: "结构树与详情" },
  { to: "/trace", label: "Trace", hint: "端到端追溯图谱" },
  { to: "/topology", label: "Topology", hint: "SOA 与网络拓扑全链路" },
  { to: "/checks", label: "Checks", hint: "一致性检查" },
];

/** 顶部工具栏：品牌 / Workspace 切换 / 全局搜索（Ctrl+K）/ 导入按钮 / 左侧导航。 */
export function TopBar({ onOpenSearch, onOpenImport }: { onOpenSearch: () => void; onOpenImport: () => void }) {
  const location = useLocation();
  const { currentWorkspaceId, setCurrentWorkspace } = useWorkspaceStore();

  const { data } = useQuery({
    queryKey: ["workspaces", "topbar"],
    queryFn: ({ signal }) => fetchWorkspaces({ limit: 200 }, signal),
    staleTime: 5_000,
  });

  const workspaces: WorkspaceSummary[] = data?.items ?? [];

  // Ctrl+K 全局搜索快捷键
  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        onOpenSearch();
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [onOpenSearch]);

  return (
    <header className="flex h-12 shrink-0 items-center gap-3 border-b bg-background px-4">
      <Link to="/overview" className="text-sm font-semibold tracking-tight">
        WebTest
      </Link>

      <nav className="ml-2 flex items-center gap-1">
        {NAV_ITEMS.map((item) => {
          const active = location.pathname.startsWith(item.to);
          return (
            <Link
              key={item.to}
              to={item.to}
              title={item.hint}
              className={`rounded-md px-3 py-1.5 text-sm transition-colors ${
                active ? "bg-muted font-medium text-foreground" : "text-muted-foreground hover:bg-muted/60"
              }`}
            >
              {item.label}
            </Link>
          );
        })}
      </nav>

      <div className="mx-auto" />

      {/* Workspace 切换 */}
      <div className="relative flex items-center">
        <select
          aria-label="切换 Workspace"
          value={currentWorkspaceId ?? ""}
          onChange={(event) => setCurrentWorkspace(event.target.value || null)}
          className="h-8 max-w-56 appearance-none rounded-md border bg-background pl-2 pr-8 text-sm hover:bg-muted/60"
        >
          <option value="">未选择 workspace</option>
          {workspaces.map((ws) => (
            <option key={ws.id} value={ws.id}>
              {ws.name}（{ws.source_type} · {ws.counts?.items ?? 0} items）
            </option>
          ))}
        </select>
        <ChevronDown className="pointer-events-none absolute right-2 size-3.5 text-muted-foreground" />
      </div>

      <Button
        variant="outline"
        size="sm"
        className="h-8 gap-2 text-muted-foreground"
        onClick={onOpenSearch}
      >
        <Search className="size-3.5" />
        搜索
        <kbd className="rounded border bg-muted px-1.5 font-mono text-[10px]">Ctrl+K</kbd>
      </Button>

      <Button size="sm" className="h-8" onClick={onOpenImport}>
        导入
      </Button>
    </header>
  );
}
