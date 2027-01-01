import { useQuery } from "@tanstack/react-query";
import { Activity, Boxes, Database, FileWarning, Link2, Network } from "lucide-react";
import { Link } from "react-router-dom";

import {
  fetchCheckRuns,
  fetchMetaSummary,
  fetchWorkspace,
} from "@/api/api";
import { Empty, ErrorPanel, Loading } from "@/components/common/States";
import { useWorkspaceStore } from "@/stores/appStore";

function MetricCard({
  label,
  value,
  icon,
  hint,
}: {
  label: string;
  value: number | string;
  icon: React.ReactNode;
  hint?: string;
}) {
  return (
    <div className="rounded-xl border bg-card p-4 shadow-sm">
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium text-muted-foreground">{label}</span>
        <span className="text-muted-foreground">{icon}</span>
      </div>
      <div className="mt-1 text-2xl font-semibold tabular-nums">{value}</div>
      {hint && <div className="mt-0.5 text-[11px] text-muted-foreground/80">{hint}</div>}
    </div>
  );
}

function Distribution({
  title,
  rows,
}: {
  title: string;
  rows: { sid: string; name?: string | null; count: number }[];
}) {
  const max = Math.max(1, ...rows.map((row) => row.count));
  return (
    <div className="rounded-xl border bg-card p-4 shadow-sm">
      <h3 className="text-sm font-medium">{title}</h3>
      {rows.length === 0 ? (
        <Empty title="暂无数据" />
      ) : (
        <ul className="mt-3 space-y-1.5">
          {rows.map((row) => (
            <li key={row.sid} className="flex items-center gap-2 text-sm">
              <span className="w-28 shrink-0 truncate font-mono text-xs text-muted-foreground" title={row.name ?? row.sid}>
                {row.name || row.sid}
              </span>
              <div className="h-2 min-w-0 flex-1 overflow-hidden rounded-full bg-muted">
                <div
                  className="h-full rounded-full bg-primary/70"
                  style={{ width: `${Math.round((row.count / max) * 100)}%` }}
                />
              </div>
              <span className="w-8 text-right tabular-nums text-xs">{row.count}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function WorkspaceSection() {
  const workspaceId = useWorkspaceStore((state) => state.currentWorkspaceId);

  const workspace = useQuery({
    queryKey: ["workspace", workspaceId],
    queryFn: ({ signal }) => fetchWorkspace(workspaceId!, signal),
    enabled: workspaceId !== null,
  });
  const summary = useQuery({
    queryKey: ["meta", "summary", workspaceId],
    queryFn: ({ signal }) => fetchMetaSummary(workspaceId!, signal),
    enabled: workspaceId !== null,
  });
  const checks = useQuery({
    queryKey: ["checks", "runs", workspaceId],
    queryFn: ({ signal }) => fetchCheckRuns(workspaceId!, signal),
    enabled: workspaceId !== null,
  });

  if (!workspaceId) {
    return (
      <Empty
        title="未选择 Workspace"
        hint="请先在顶栏切换 Workspace，或点击「导入」上传 .sqlite / .xml 数据。"
      />
    );
  }
  if (workspace.isPending || summary.isPending) return <Loading />;
  if (workspace.isError) return <ErrorPanel message={String(workspace.error)} onRetry={() => workspace.refetch()} />;
  if (summary.isError) return <ErrorPanel message={String(summary.error)} onRetry={() => summary.refetch()} />;

  const ws = workspace.data;
  const meta = summary.data;
  const latestRun = checks.data?.runs[0] ?? null;

  return (
    <div className="space-y-5">
      <div>
        <h2 className="text-lg font-semibold">{ws.name}</h2>
        <p className="text-xs text-muted-foreground">
          来源 {ws.source_type} · schema v{ws.schema_version} · 建于{" "}
          {new Date(ws.created_at).toLocaleString()}
        </p>
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <MetricCard label="Items" value={ws.counts.items} icon={<Boxes className="size-4" />} hint={`${ws.counts.libraries} 个 Library`} />
        <MetricCard label="Parts（关系边）" value={ws.counts.parts} icon={<Link2 className="size-4" />} />
        <MetricCard label="类型定义" value={ws.counts.item_types + ws.counts.part_types} icon={<Network className="size-4" />} hint={`${ws.counts.item_types} ItemType / ${ws.counts.part_types} PartType`} />
        <MetricCard
          label="检查告警"
          value={
            latestRun
              ? ((latestRun.summary_json as { total_findings?: number } | null)?.total_findings ??
                latestRun.finding_count)
              : 0
          }
          icon={<FileWarning className="size-4" />}
          hint={latestRun ? `最近一次检查：${latestRun.status}` : "尚未运行检查"}
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Distribution title="Items 按类型分布" rows={meta.items_by_type ?? []} />
        <Distribution title="Parts 按 PartType 分布" rows={meta.parts_by_type ?? []} />
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <div className="rounded-xl border bg-card p-4 shadow-sm">
          <h3 className="flex items-center gap-2 text-sm font-medium">
            <Database className="size-4" /> 描述格式分布
          </h3>
          <ul className="mt-3 grid grid-cols-2 gap-2 text-sm">
            {Object.entries(meta.desc_format_counts ?? {}).map(([format, count]) => (
              <li key={format} className="flex justify-between rounded border px-2 py-1">
                <span className="font-mono text-xs text-muted-foreground">{format}</span>
                <span className="tabular-nums">{count}</span>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-[11px] text-muted-foreground">
            rvf_binary 表示仅含二进制描述的对象，Explorer 中会给出明确提示。
          </p>
        </div>

        <div className="rounded-xl border bg-card p-4 shadow-sm">
          <h3 className="flex items-center gap-2 text-sm font-medium">
            <Activity className="size-4" /> 最近一致性检查
          </h3>
          {latestRun ? (
            <div className="mt-3 text-sm">
              <div className="flex items-center justify-between">
                <span
                  className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ${
                    latestRun.status === "succeeded"
                      ? "bg-emerald-500/10 text-emerald-700"
                      : "bg-destructive/10 text-destructive"
                  }`}
                >
                  {latestRun.status}
                </span>
                <span className="text-xs text-muted-foreground">
                  {latestRun.finished_at ? new Date(latestRun.finished_at).toLocaleString() : ""}
                </span>
              </div>
              <p className="mt-2 text-muted-foreground">
                共 {latestRun.finding_count} 条发现 · 规则包 {latestRun.rule_pack_version ?? "-"}
              </p>
              <Link to="/checks" className="mt-2 inline-block text-xs font-medium text-primary hover:underline">
                查看 Checks →
              </Link>
            </div>
          ) : (
            <Empty title="尚未运行一致性检查" hint="前往 Checks 页运行预置规则包。" />
          )}
        </div>
      </div>
    </div>
  );
}

export function OverviewPage() {
  return (
    <div className="min-h-0 flex-1 overflow-auto p-6">
      <WorkspaceSection />
    </div>
  );
}
