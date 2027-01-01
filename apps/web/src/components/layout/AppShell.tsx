import { useState } from "react";
import { Outlet, useNavigate } from "react-router-dom";

import { ImportModal } from "@/components/ImportModal";
import { SearchDialog } from "@/components/SearchDialog";
import { TopBar } from "@/components/layout/TopBar";
import type { ItemSummary } from "@/api/api";
import { useWorkspaceStore } from "@/stores/appStore";

/** 应用壳体：顶栏 + 内容区 + 全局搜索/导入弹窗。 */
export function AppShell() {
  const navigate = useNavigate();
  const [searchOpen, setSearchOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const setCurrentWorkspace = useWorkspaceStore((state) => state.setCurrentWorkspace);

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-muted/40">
      <TopBar onOpenSearch={() => setSearchOpen(true)} onOpenImport={() => setImportOpen(true)} />
      <main className="flex min-h-0 flex-1 flex-col">
        <Outlet />
      </main>
      <SearchDialog
        open={searchOpen}
        onClose={() => setSearchOpen(false)}
        onSelect={(item: ItemSummary) => {
          // 选中搜索结果：确保当前 workspace 一致并跳转 Explorer 详情
          setCurrentWorkspace(item.workspace_id);
          navigate(`/explorer?item=${item.id}`);
        }}
      />
      <ImportModal open={importOpen} onClose={() => setImportOpen(false)} />
    </div>
  );
}
