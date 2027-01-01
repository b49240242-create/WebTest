import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Binary, History, Link2, Pencil, Rocket } from "lucide-react";

import {
  ApiResponseError,
  fetchItemDetail,
  newItemVersion,
  releaseItem,
  type ItemDetailOut,
  type ItemSummary,
  type ItemWriteOut,
  type NextActionDetails,
} from "@/api/api";
import { Button } from "@/components/ui/button";
import { Empty, ErrorPanel, Loading } from "@/components/common/States";
import { HistoryDrawer } from "@/components/HistoryDrawer";
import { ItemEditDrawer } from "@/components/ItemEditDrawer";
import { useWorkspaceStore } from "@/stores/appStore";

const STATUS_BADGE: Record<string, string> = {
  Released: "bg-emerald-500/10 text-emerald-700",
  InWork: "bg-blue-500/10 text-blue-700",
  InReview: "bg-amber-500/10 text-amber-700",
  Deprecated: "bg-gray-500/10 text-gray-600",
};

function formatAttributeValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (Array.isArray(value)) return value.map((v) => String(v)).join(", ");
  if (typeof value === "boolean") return value ? "true" : "false";
  return String(value);
}

function summaryFromWrite(updated: ItemWriteOut, libraryName: string | null): ItemSummary {
  return {
    id: updated.id,
    workspace_id: updated.workspace_id,
    external_xid: updated.external_xid,
    item_type_sid: updated.item_type_sid,
    name: updated.name,
    version_label: updated.version_label,
    version_num: updated.version_num,
    is_latest: updated.is_latest,
    status: updated.status,
    desc_format: "none",
    library_name: libraryName,
  };
}

/** 中栏详情：基本信息 + 动态属性（依据类型绑定渲染）+ 上下游边计数 + 编辑/发布/历史（TASK-018）。 */
export function ItemDetail({
  item,
  onSelect,
}: {
  item: ItemSummary | null;
  onSelect?: (item: ItemSummary) => void;
}) {
  const workspaceId = useWorkspaceStore((state) => state.currentWorkspaceId);
  const queryClient = useQueryClient();
  const [editOpen, setEditOpen] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [releasing, setReleasing] = useState(false);
  const [banner, setBanner] = useState<{
    kind: "ok" | "err";
    text: string;
    frozenDetails?: NextActionDetails;
  } | null>(null);

  const detail = useQuery({
    queryKey: ["item", "detail", workspaceId, item?.id],
    queryFn: ({ signal }) => fetchItemDetail(workspaceId!, item!.id, signal),
    enabled: workspaceId !== null && item !== null,
  });

  const invalidateItems = () => {
    void queryClient.invalidateQueries({ queryKey: ["item"] });
    void queryClient.invalidateQueries({ queryKey: ["items"] });
  };

  if (!item) {
    return (
      <div className="flex h-full items-center justify-center">
        <Empty title="未选择对象" hint="在左侧结构树或右侧引用列表中点击任意对象查看详情。" />
      </div>
    );
  }
  if (detail.isPending) return <Loading />;
  if (detail.isError) return <ErrorPanel message={String(detail.error)} onRetry={() => detail.refetch()} />;

  const data = detail.data;
  const attrs = data.attributes ?? {};
  const defined = new Set(data.attribute_definitions.map((def) => def.attribute_type_sid));
  const extraKeys = Object.keys(attrs).filter((key) => !defined.has(key));

  const handleRelease = async (data: ItemDetailOut) => {
    if (!workspaceId) return;
    setReleasing(true);
    setBanner(null);
    try {
      const released = await releaseItem(workspaceId, data.id);
      invalidateItems();
      setBanner({
        kind: "ok",
        text: `已发布并冻结：v${released.version_label}（is_frozen=true），此后原地修改将被拒绝（409 Create New Version）。`,
      });
    } catch (err) {
      if (err instanceof ApiResponseError && err.status === 409 && err.code === "item_frozen") {
        setBanner({
          kind: "err",
          text: err.message,
          frozenDetails: (err.details ?? {}) as NextActionDetails,
        });
      } else if (err instanceof ApiResponseError && err.status === 403) {
        setBanner({ kind: "err", text: `无 release 权限：${err.message}` });
      } else {
        setBanner({ kind: "err", text: err instanceof Error ? err.message : String(err) });
      }
    } finally {
      setReleasing(false);
    }
  };

  const handleCreateNewVersion = async (data: ItemDetailOut) => {
    if (!workspaceId) return;
    setReleasing(true);
    setBanner(null);
    try {
      const created = await newItemVersion(workspaceId, data.id, "基于已发布版本创建新草稿");
      invalidateItems();
      setEditOpen(false);
      setBanner({
        kind: "ok",
        text: `已创建新版本 v${created.version_label}（${created.external_xid}，草稿 InWork），可继续编辑。`,
      });
      if (onSelect) onSelect(summaryFromWrite(created, data.library_name ?? null));
    } catch (err) {
      if (err instanceof ApiResponseError && err.status === 403) {
        setBanner({ kind: "err", text: `无写入权限：${err.message}` });
      } else {
        setBanner({ kind: "err", text: err instanceof Error ? err.message : String(err) });
      }
    } finally {
      setReleasing(false);
    }
  };

  const handleSaved = (updated: ItemWriteOut, data: ItemDetailOut) => {
    invalidateItems();
    setEditOpen(false);
    setBanner({ kind: "ok", text: `已保存修改（审计日志已记录 JSON Diff）。` });
    if (onSelect) onSelect(summaryFromWrite(updated, data.library_name ?? null));
  };

  return (
    <div className="min-h-0 flex-1 overflow-auto p-5">
      {/* 头部 */}
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h2 className="text-lg font-semibold">{data.name || data.external_xid}</h2>
        <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-[11px] text-muted-foreground">
          {data.item_type_sid}
          {data.item_type_name ? ` · ${data.item_type_name}` : ""}
        </span>
        <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${STATUS_BADGE[data.status] ?? "bg-muted"}`}>
          {data.status}
        </span>
        <span className="font-mono text-xs text-muted-foreground">{data.external_xid}</span>
        <span className="text-xs text-muted-foreground">
          v{data.version_label}（第 {data.version_num} 版{data.is_latest ? " · latest" : ""}）
        </span>
        {data.library_name && <span className="text-xs text-muted-foreground">Library: {data.library_name}</span>}

        <div className="ml-auto flex items-center gap-1.5">
          <Button size="sm" variant="outline" className="h-7 gap-1 text-xs" onClick={() => setEditOpen(true)}>
            <Pencil className="size-3" /> 编辑
          </Button>
          <Button
            size="sm"
            variant="outline"
            className="h-7 gap-1 text-xs"
            onClick={() => void handleRelease(data)}
            disabled={releasing}
            title="Release 发布并冻结版本"
          >
            <Rocket className="size-3" /> 发布
          </Button>
          <Button
            size="sm"
            variant="outline"
            className="h-7 gap-1 text-xs"
            onClick={() => setHistoryOpen(true)}
            title="版本历史与变更差异"
          >
            <History className="size-3" /> 历史
          </Button>
        </div>
      </div>

      {banner && (
        <div
          className={`mt-3 flex flex-wrap items-center gap-2 rounded-md border px-3 py-2 text-xs ${
            banner.kind === "ok"
              ? "border-emerald-300 bg-emerald-50 text-emerald-800"
              : "border-amber-400 bg-amber-50 text-amber-900"
          }`}
        >
          <span className="min-w-0 flex-1">{banner.text}</span>
          {banner.frozenDetails?.next_action === "create_new_version" && (
            <Button
              size="sm"
              className="h-7 text-xs"
              onClick={() => void handleCreateNewVersion(data)}
              disabled={releasing}
            >
              创建新版本（Create New Version）
            </Button>
          )}
        </div>
      )}

      {/* 描述与 RVF 提示 */}
      <section className="mt-4">
        <h3 className="text-sm font-medium text-muted-foreground">描述</h3>
        {data.desc_format === "rvf_binary" ? (
          <div className="mt-2 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3">
            <div className="flex items-center gap-1.5 text-sm font-medium text-amber-700">
              <Binary className="size-4" />
              二进制描述（rvf_binary）
            </div>
            <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
              该对象的描述以二进制负载存储，当前视图不解析二进制内容——这不是空数据，而是有意提示。
              原始负载已保存，可使用专用查看器打开。
            </p>
            {data.desc_raw_ref && (
              <p className="mt-2 break-all font-mono text-[11px] text-muted-foreground/80">
                原始负载引用：{data.desc_raw_ref}
              </p>
            )}
          </div>
        ) : data.desc_format === "plain" && data.desc_plain ? (
          <pre className="mt-2 whitespace-pre-wrap rounded-lg border bg-card p-3 text-sm">{data.desc_plain}</pre>
        ) : data.desc_format === "html" ? (
          <div className="mt-2 rounded-lg border bg-card p-3 text-sm">
            <span className="text-xs text-muted-foreground">（HTML 描述，按纯文本显示）</span>
            <pre className="mt-1 whitespace-pre-wrap font-sans">{data.desc_plain ?? ""}</pre>
          </div>
        ) : (
          <p className="mt-2 text-sm text-muted-foreground">（无描述）</p>
        )}
      </section>

      {/* 动态属性：依据 meta 绑定定义渲染 */}
      <section className="mt-5">
        <h3 className="text-sm font-medium text-muted-foreground">
          属性（按 {data.item_type_sid} 类型绑定渲染）
        </h3>
        {data.attribute_definitions.length === 0 ? (
          <p className="mt-2 text-sm text-muted-foreground">该类型未绑定任何属性定义。</p>
        ) : (
          <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm md:grid-cols-[auto_1fr_auto_1fr]">
            {data.attribute_definitions.map((def) => {
              const value = attrs[def.attribute_type_sid];
              const invalid =
                def.data_type === "enum" &&
                def.enum_values &&
                value !== undefined &&
                value !== null &&
                !def.enum_values.includes(value);
              return (
                <div key={def.attribute_type_sid} className="col-span-2 grid grid-cols-subgrid items-baseline md:col-span-2">
                  <dt className="font-mono text-xs text-muted-foreground">
                    {def.name}
                    {def.is_required && <span className="ml-1 text-destructive">*</span>}
                    {def.unit && <span className="ml-1 text-muted-foreground/70">[{def.unit}]</span>}
                  </dt>
                  <dd className="min-w-0 break-all">
                    <span className={invalid ? "rounded bg-destructive/10 px-1 text-destructive" : ""}>
                      {formatAttributeValue(value)}
                    </span>
                    {value === undefined && (
                      <span className="ml-1 text-[11px] text-muted-foreground/70">
                        （未设置{def.is_required ? "，必填缺失" : ""}）
                      </span>
                    )}
                    {invalid && <span className="ml-1 text-[11px] text-destructive">枚举值非法</span>}
                  </dd>
                </div>
              );
            })}
          </dl>
        )}
        {extraKeys.length > 0 && (
          <details className="mt-2 text-xs text-muted-foreground">
            <summary className="cursor-pointer">额外属性（未在类型绑定中声明）</summary>
            <ul className="mt-1 space-y-1">
              {extraKeys.map((key) => (
                <li key={key} className="flex gap-2">
                  <span className="font-mono">{key}</span>
                  <span className="break-all">{formatAttributeValue(attrs[key])}</span>
                </li>
              ))}
            </ul>
          </details>
        )}
      </section>

      {/* 上下游边计数 */}
      <section className="mt-5 grid gap-3 md:grid-cols-2">
        {[
          { title: "下游子节点", rows: data.outgoing_counts, total: data.outgoing_total },
          { title: "上游引用", rows: data.incoming_counts, total: data.incoming_total },
        ].map((block) => (
          <div key={block.title} className="rounded-lg border bg-card p-3">
            <h4 className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
              <Link2 className="size-3.5" /> {block.title}（{block.total}）
            </h4>
            {block.rows.length === 0 ? (
              <p className="mt-1.5 text-xs text-muted-foreground/70">无</p>
            ) : (
              <ul className="mt-1.5 space-y-1 text-xs">
                {block.rows.map((row) => (
                  <li key={row.part_type_sid} className="flex justify-between">
                    <span>{row.part_type_name}</span>
                    <span className="tabular-nums text-muted-foreground">{row.count}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        ))}
      </section>

      <p className="mt-4 flex items-center gap-1 text-[11px] text-muted-foreground/70">
        <AlertTriangle className="size-3" />
        枚举非法 / 必填缺失会在 Checks 页一致性检查中详细列出。
      </p>

      {editOpen && workspaceId && (
        <ItemEditDrawer
          workspaceId={workspaceId}
          detail={data}
          onClose={() => setEditOpen(false)}
          onSaved={(updated) => handleSaved(updated, data)}
          onVersionCreated={(created) => {
            invalidateItems();
            setEditOpen(false);
            setBanner({
              kind: "ok",
              text: `已创建新版本 v${created.version_label}（${created.external_xid}，草稿 InWork），可继续编辑。`,
            });
            if (onSelect) onSelect(summaryFromWrite(created, data.library_name ?? null));
          }}
        />
      )}
      {historyOpen && workspaceId && (
        <HistoryDrawer workspaceId={workspaceId} itemId={data.id} onClose={() => setHistoryOpen(false)} />
      )}
    </div>
  );
}
