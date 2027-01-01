import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Crosshair, PlayCircle } from "lucide-react";
import { useNavigate } from "react-router-dom";

import { fetchCheckRun, fetchCheckRules, fetchCheckRuns, runChecks } from "@/api/api";
import { Empty, ErrorPanel, Loading } from "@/components/common/States";
import { Button } from "@/components/ui/button";
import { useWorkspaceStore } from "@/stores/appStore";

const DEFAULT_CONFIG = JSON.stringify(
  {
    trace_chain_broken: {
      chains: [
        { name: "safety", steps: ["HARA", "SG", "FSC", "FSR", "ECU"] },
        { name: "soa", steps: ["SVC", "IFC", "EP", "VLAN", "CTRL"] },
      ],
    },
    topology_unbound: {
      must_connect: [{ item_type_sid: "EP", part_type_sid: "PT_EP_VLAN", direction: "out" }],
    },
  },
  null,
  2,
);

const SEVERITY_BADGE: Record<string, string> = {
  error: "bg-destructive/10 text-destructive",
  warning: "bg-amber-500/10 text-amber-700",
  info: "bg-blue-500/10 text-blue-700",
};

function ChecksSection() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const workspaceId = useWorkspaceStore((state) => state.currentWorkspaceId);
  const [configText, setConfigText] = useState(DEFAULT_CONFIG);
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);

  const runs = useQuery({
    queryKey: ["checks", "runs", workspaceId],
    queryFn: ({ signal }) => fetchCheckRuns(workspaceId!, signal),
    enabled: workspaceId !== null,
  });
  const rules = useQuery({
    queryKey: ["checks", "rules", workspaceId],
    queryFn: ({ signal }) => fetchCheckRules(workspaceId!, signal),
    enabled: workspaceId !== null,
  });
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const activeRunId = selectedRunId ?? runs.data?.runs[0]?.id ?? null;
  const runDetail = useQuery({
    queryKey: ["checks", "run", workspaceId, activeRunId],
    queryFn: ({ signal }) => fetchCheckRun(workspaceId!, activeRunId!, signal),
    enabled: workspaceId !== null && activeRunId !== null,
  });

  if (!workspaceId) return <Empty title="未选择 Workspace" hint="请先在顶栏切换 Workspace。" />;
  if (runs.isPending || !runs.data) return <Loading />;

  const handleRun = async () => {
    setRunning(true);
    setRunError(null);
    try {
      let ruleConfig: Record<string, Record<string, unknown>> | undefined;
      if (configText.trim()) {
        ruleConfig = JSON.parse(configText) as Record<string, Record<string, unknown>>;
      }
      await runChecks(workspaceId, { rule_config: ruleConfig });
      await queryClient.invalidateQueries({ queryKey: ["checks"] });
    } catch (error) {
      setRunError(error instanceof Error ? error.message : String(error));
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">一致性检查</h2>
          <p className="text-xs text-muted-foreground">
            预置规则包 {rules.data?.rule_pack_version ?? "…"}：
            {rules.data?.rules.map((rule) => rule.rule_id).join(" · ")}
          </p>
        </div>
        <Button size="sm" onClick={handleRun} disabled={running}>
          <PlayCircle className="mr-1 size-4" />
          {running ? "检查中…" : "运行全部规则"}
        </Button>
      </div>

      <details className="rounded-lg border bg-card p-3 text-sm">
        <summary className="cursor-pointer text-xs font-medium text-muted-foreground">
          规则配置（JSON，可编辑：追溯链与拓扑绑定）
        </summary>
        <textarea
          value={configText}
          onChange={(event) => setConfigText(event.target.value)}
          rows={14}
          spellCheck={false}
          className="mt-2 w-full rounded-md border bg-muted/40 p-2 font-mono text-xs outline-none"
        />
      </details>

      {runError && <ErrorPanel message={runError} />}

      <div className="grid gap-4 lg:grid-cols-[280px_1fr]">
        {/* Run 列表 */}
        <div className="rounded-xl border bg-card p-3 shadow-sm">
          <h3 className="text-sm font-medium">执行记录（{runs.data.total}）</h3>
          <ul className="mt-2 max-h-72 space-y-1 overflow-auto">
            {runs.data.runs.length === 0 && <Empty title="尚未运行" />}
            {runs.data.runs.map((run) => (
              <li key={run.id}>
                <button
                  type="button"
                  onClick={() => setSelectedRunId(run.id)}
                  className={`flex w-full items-center justify-between rounded border px-2 py-1.5 text-left text-xs ${
                    run.id === activeRunId ? "border-primary bg-primary/5" : "hover:bg-muted/60"
                  }`}
                >
                  <span
                    className={`rounded-full px-1.5 py-0.5 text-[10px] font-medium ${
                      run.status === "succeeded" ? "bg-emerald-500/10 text-emerald-700" : "bg-destructive/10 text-destructive"
                    }`}
                  >
                    {run.status}
                  </span>
                  <span className="ml-2 tabular-nums text-muted-foreground">{run.finding_count} 条</span>
                  <span className="ml-2 truncate text-[10px] text-muted-foreground">
                    {run.finished_at ? new Date(run.finished_at).toLocaleTimeString() : run.id.slice(0, 8)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>

        {/* Findings 表 */}
        <div className="rounded-xl border bg-card p-3 shadow-sm">
          <h3 className="text-sm font-medium">发现项</h3>
          {runDetail.isPending ? (
            <Loading className="p-4" />
          ) : runDetail.isError ? (
            <ErrorPanel message={String(runDetail.error)} onRetry={() => runDetail.refetch()} />
          ) : runDetail.data.findings.length === 0 ? (
            <Empty title="该次检查无发现" hint="所有预置规则均通过。" />
          ) : (
            <div className="mt-2 max-h-96 overflow-auto">
              <table className="w-full text-left text-xs">
                <thead className="sticky top-0 bg-card">
                  <tr className="border-b text-muted-foreground">
                    <th className="px-2 py-1.5">规则</th>
                    <th className="px-2 py-1.5">级别</th>
                    <th className="px-2 py-1.5">对象</th>
                    <th className="px-2 py-1.5">说明</th>
                    <th className="px-2 py-1.5">定位</th>
                  </tr>
                </thead>
                <tbody>
                  {runDetail.data.findings.map((finding) => (
                    <tr key={finding.id} className="border-b last:border-0 hover:bg-muted/40">
                      <td className="px-2 py-1.5 font-mono">{finding.rule_id}</td>
                      <td className="px-2 py-1.5">
                        <span className={`rounded-full px-1.5 py-0.5 text-[10px] font-medium ${SEVERITY_BADGE[finding.severity] ?? "bg-muted"}`}>
                          {finding.severity}
                        </span>
                      </td>
                      <td className="px-2 py-1.5 font-mono text-muted-foreground">
                        {finding.target_external_xid ?? finding.target_id?.slice(0, 8) ?? "—"}
                      </td>
                      <td className="px-2 py-1.5">
                        <div className="max-w-md break-all">{finding.message}</div>
                        {finding.suggestion && (
                          <div className="mt-0.5 text-[11px] text-muted-foreground/80">建议：{finding.suggestion}</div>
                        )}
                      </td>
                      <td className="px-2 py-1.5">
                        {finding.target_type === "item" && finding.target_id ? (
                          <button
                            type="button"
                            onClick={() => navigate(`/topology?item=${finding.target_id}`)}
                            title="在 Topology & SOA 视角中高亮该问题节点"
                            className="inline-flex items-center gap-1 whitespace-nowrap rounded border px-1.5 py-0.5 text-[11px] text-primary hover:bg-primary/5"
                          >
                            <Crosshair className="size-3" />
                            图谱定位
                          </button>
                        ) : (
                          <span className="text-[10px] text-muted-foreground/60" title="边级发现（没有对应的对象节点）">
                            —
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {runDetail.data.findings_has_more && (
                <p className="py-1 text-center text-[11px] text-muted-foreground">
                  仅显示前 {runDetail.data.findings.length} 条 / 共 {runDetail.data.findings_total} 条
                </p>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export function ChecksPage() {
  return (
    <div className="min-h-0 flex-1 overflow-auto p-6">
      <ChecksSection />
    </div>
  );
}
