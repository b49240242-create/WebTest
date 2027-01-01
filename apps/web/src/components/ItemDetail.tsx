import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Binary, Link2 } from "lucide-react";

import { fetchItemDetail, type ItemSummary } from "@/api/api";
import { Empty, ErrorPanel, Loading } from "@/components/common/States";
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

/** 中栏详情：基本信息 + 动态属性（依据类型绑定渲染）+ 上下游边计数。 */
export function ItemDetail({ item }: { item: ItemSummary | null }) {
  const workspaceId = useWorkspaceStore((state) => state.currentWorkspaceId);

  const detail = useQuery({
    queryKey: ["item", "detail", workspaceId, item?.id],
    queryFn: ({ signal }) => fetchItemDetail(workspaceId!, item!.id, signal),
    enabled: workspaceId !== null && item !== null,
  });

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
      </div>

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
    </div>
  );
}
