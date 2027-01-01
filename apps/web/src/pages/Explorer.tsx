import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { fetchItemDetail, type ItemSummary } from "@/api/api";
import { Inspector } from "@/components/Inspector";
import { ItemDetail } from "@/components/ItemDetail";
import { StructureTree } from "@/components/StructureTree";
import { SplitPanes } from "@/components/layout/SplitPanes";
import { useLayoutStore, useWorkspaceStore } from "@/stores/appStore";

/** Explorer 页：左（虚拟化结构树）/ 中（动态属性详情）/ 右（Inspector 上下游引用）。 */
export function ExplorerPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const workspaceId = useWorkspaceStore((state) => state.currentWorkspaceId);
  const { treeWidth, inspectorWidth, setTreeWidth, setInspectorWidth } = useLayoutStore();
  const [selected, setSelected] = useState<ItemSummary | null>(null);

  // URL ?item=<id> 直接定位（来自 Ctrl+K 搜索）
  const urlItem = searchParams.get("item");
  const detail = useQuery({
    queryKey: ["item", "summary-lookup", workspaceId, urlItem],
    queryFn: async ({ signal }) => {
      // 详情接口返回的完整数据足够构造 ItemSummary
      const data = await fetchItemDetail(workspaceId!, urlItem!, signal);
      return {
        id: data.id,
        workspace_id: data.workspace_id,
        external_xid: data.external_xid,
        item_type_sid: data.item_type_sid,
        name: data.name,
        version_label: data.version_label,
        version_num: data.version_num,
        is_latest: data.is_latest,
        status: data.status,
        desc_format: data.desc_format,
        library_name: data.library_name ?? null,
      } satisfies ItemSummary;
    },
    enabled: workspaceId !== null && urlItem !== null,
  });

  useEffect(() => {
    if (detail.data) {
      setSelected(detail.data);
      // 清理 URL 参数，避免刷新后重复解析
      setSearchParams({}, { replace: true });
    }
  }, [detail.data, setSearchParams]);

  return (
    <SplitPanes
      leftWidth={Math.round((treeWidth / 100) * window.innerWidth)}
      rightWidth={Math.round((inspectorWidth / 100) * window.innerWidth)}
      onLeftResize={(width) => setTreeWidth((width / window.innerWidth) * 100)}
      onRightResize={(width) => setInspectorWidth((width / window.innerWidth) * 100)}
      left={<StructureTree selectedItemId={selected?.id ?? null} onSelect={setSelected} />}
      center={<ItemDetail item={selected} onSelect={setSelected} />}
      right={<Inspector item={selected} onSelect={setSelected} />}
    />
  );
}
