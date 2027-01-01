import { useQuery } from "@tanstack/react-query";
import { History, X } from "lucide-react";

import { fetchItemHistory, type AuditLogOut, type ItemWriteOut } from "@/api/api";
import { Empty, ErrorPanel, Loading } from "@/components/common/States";

interface DiffRow {
  path: string;
  before: string;
  after: string;
  kind: "changed" | "added" | "removed";
}

function display(value: unknown): string {
  if (value === undefined) return "∅";
  if (value === null) return "null";
  if (typeof value === "string") return value;
  return JSON.stringify(value);
}

/** 将 before/after 扁平化（嵌套一层，如 attributes.* 展开为 attributes.<key>）后逐键对比。 */
function diffSnapshots(
  before: Record<string, unknown> | null | undefined,
  after: Record<string, unknown> | null | undefined,
): DiffRow[] {
  const flatten = (obj: Record<string, unknown> | null | undefined): Record<string, unknown> => {
    const out: Record<string, unknown> = {};
    if (!obj) return out;
    for (const [key, value] of Object.entries(obj)) {
      if (value && typeof value === "object" && !Array.isArray(value)) {
        const nested = value as Record<string, unknown>;
        if (Object.keys(nested).length === 0) {
          out[key] = value;
        } else {
          for (const [childKey, childValue] of Object.entries(nested)) {
            out[`${key}.${childKey}`] = childValue;
          }
        }
      } else {
        out[key] = value;
      }
    }
    return out;
  };
  const flatBefore = flatten(before);
  const flatAfter = flatten(after);
  const keys = [...new Set([...Object.keys(flatBefore), ...Object.keys(flatAfter)])].sort();
  const rows: DiffRow[] = [];
  for (const key of keys) {
    const inBefore = key in flatBefore;
    const inAfter = key in flatAfter;
    if (inBefore && inAfter) {
      if (JSON.stringify(flatBefore[key]) !== JSON.stringify(flatAfter[key])) {
        rows.push({ path: key, before: display(flatBefore[key]), after: display(flatAfter[key]), kind: "changed" });
      }
    } else if (!inBefore && inAfter) {
      // 新增项统一展示「新增」；创建类动作 after 里全部字段都会落入这里
      rows.push({ path: key, before: "∅", after: display(flatAfter[key]), kind: "added" });
    } else if (inBefore && !inAfter) {
      rows.push({ path: key, before: display(flatBefore[key]), after: "∅", kind: "removed" });
    }
  }
  return rows;
}

const ACTION_LABEL: Record<string, string> = {
  create_item: "创建草稿",
  update_item: "修改属性 / 名称",
  release_item: "发布并冻结（Release）",
  create_new_version: "创建新版本",
  create_part: "创建边",
  update_part: "修改边",
  delete_part: "删除边",
  grant_acl: "授予 ACL",
  revoke_acl: "撤销 ACL",
};

/** 版本历史 + 审计差异（JSON Diff）抽屉（TASK-018）。 */
export function HistoryDrawer({
  workspaceId,
  itemId,
  onClose,
}: {
  workspaceId: string;
  itemId: string;
  onClose: () => void;
}) {
  const history = useQuery({
    queryKey: ["item", "history", workspaceId, itemId],
    queryFn: ({ signal }) => fetchItemHistory(workspaceId, itemId, signal),
  });

  return (
    <div className="fixed inset-0 z-40 flex justify-end">
      <div className="absolute inset-0 bg-black/20" onClick={onClose} />
      <aside className="relative flex h-full w-[560px] max-w-full flex-col border-l bg-background shadow-2xl">
        <header className="flex h-11 shrink-0 items-center justify-between border-b px-4">
          <div className="flex items-center gap-2 text-sm font-medium">
            <History className="size-4 text-muted-foreground" />
            版本历史与变更差异
          </div>
          <button type="button" onClick={onClose} className="rounded p-1 hover:bg-muted" title="关闭">
            <X className="size-4" />
          </button>
        </header>

        <div className="min-h-0 flex-1 overflow-auto p-4">
          {history.isPending ? (
            <Loading label="加载历史…" />
          ) : history.isError ? (
            <ErrorPanel
              message={history.error instanceof Error ? history.error.message : "历史加载失败"}
              onRetry={() => void history.refetch()}
            />
          ) : (
            <>
              <section>
                <h3 className="text-xs font-medium text-muted-foreground">
                  版本列表（同一 lineage · {history.data.versions.length}）
                </h3>
                <ul className="mt-2 space-y-1.5">
                  {history.data.versions.map((version: ItemWriteOut) => (
                    <li
                      key={version.id}
                      className={`rounded-md border px-2.5 py-2 text-xs ${
                        version.id === itemId ? "border-primary bg-primary/5" : "bg-card"
                      }`}
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-medium">v{version.version_label}</span>
                        <span className="text-muted-foreground">第 {version.version_num} 版</span>
                        <span
                          className={`rounded-full px-1.5 py-0.5 text-[10px] font-medium ${
                            version.status === "Released"
                              ? "bg-emerald-500/10 text-emerald-700"
                              : version.status === "InWork"
                                ? "bg-blue-500/10 text-blue-700"
                                : "bg-muted text-muted-foreground"
                          }`}
                        >
                          {version.status}
                        </span>
                        {version.is_latest && (
                          <span className="rounded bg-primary/10 px-1 text-[10px] text-primary">latest</span>
                        )}
                        {version.is_frozen && (
                          <span className="rounded bg-amber-500/10 px-1 text-[10px] text-amber-700">已冻结</span>
                        )}
                        {version.id === itemId && (
                          <span className="ml-auto text-[10px] text-primary">当前查看</span>
                        )}
                      </div>
                      <div className="mt-1 flex flex-wrap gap-x-3 text-[11px] text-muted-foreground">
                        <span className="font-mono">{version.external_xid}</span>
                        {version.updated_at && (
                          <span>{new Date(version.updated_at).toLocaleString()}</span>
                        )}
                      </div>
                    </li>
                  ))}
                </ul>
              </section>

              <section className="mt-5">
                <h3 className="text-xs font-medium text-muted-foreground">
                  审计日志（JSON Diff · {history.data.audit_logs.length}）
                </h3>
                {history.data.audit_logs.length === 0 ? (
                  <Empty title="暂无审计记录" hint="对对象执行编辑 / 发布 / 创建新版本后，这里会记录每次变更的 before/after 快照。" />
                ) : (
                  <ul className="mt-2 space-y-2">
                    {history.data.audit_logs.map((log: AuditLogOut) => {
                      const rows = diffSnapshots(log.before_json, log.after_json);
                      return (
                        <li key={log.id} className="rounded-md border bg-card">
                          <details open={rows.length > 0 && rows.length <= 8}>
                            <summary className="flex cursor-pointer flex-wrap items-center gap-2 px-2.5 py-2 text-xs">
                              <span className="font-medium">{ACTION_LABEL[log.action] ?? log.action}</span>
                              <span className="font-mono text-[10px] text-muted-foreground">{log.action}</span>
                              <span className="text-muted-foreground">
                                by {log.actor_username ?? "unknown"}
                              </span>
                              {log.created_at && (
                                <span className="ml-auto text-[10px] text-muted-foreground">
                                  {new Date(log.created_at).toLocaleString()}
                                </span>
                              )}
                            </summary>
                            <div className="border-t px-2.5 py-2 text-xs">
                              {log.reason && (
                                <div className="mb-1.5 text-[11px] text-muted-foreground">原因：{log.reason}</div>
                              )}
                              {rows.length === 0 ? (
                                <div className="text-[11px] text-muted-foreground/70">（无字段差异）</div>
                              ) : (
                                <table className="w-full text-left text-[11px]">
                                  <thead>
                                    <tr className="text-muted-foreground">
                                      <th className="py-1 pr-2 font-medium">字段</th>
                                      <th className="py-1 pr-2 font-medium">变更前</th>
                                      <th className="py-1 font-medium">变更后</th>
                                    </tr>
                                  </thead>
                                  <tbody>
                                    {rows.map((row) => (
                                      <tr key={row.path} className="border-t align-top">
                                        <td className="whitespace-nowrap py-1 pr-2 font-mono">{row.path}</td>
                                        <td
                                          className={`break-all py-1 pr-2 ${
                                            row.kind === "changed" ? "text-red-700" : "text-muted-foreground/60"
                                          }`}
                                        >
                                          {row.before}
                                        </td>
                                        <td
                                          className={`break-all py-1 ${
                                            row.kind === "removed" ? "text-muted-foreground/60" : "text-emerald-700"
                                          }`}
                                        >
                                          {row.after}
                                        </td>
                                      </tr>
                                    ))}
                                  </tbody>
                                </table>
                              )}
                            </div>
                          </details>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </section>
            </>
          )}
        </div>
      </aside>
    </div>
  );
}
