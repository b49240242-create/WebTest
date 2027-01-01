import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, FileUp, Loader2, X, XCircle } from "lucide-react";

import {
  fetchImportJob,
  subscribeImportEvents,
  uploadImport,
  type ImportAsyncResult,
  type ImportJobStatus,
  type ImportSummary,
  type XmlImportSummary,
} from "@/api/api";
import { Button } from "@/components/ui/button";

type Phase = "idle" | "uploading" | "processing" | "done" | "failed";
type AnySummary = ImportSummary | XmlImportSummary;

const KIND_OPTIONS = [
  { kind: "sqlite" as const, label: "SQLite 快照", accept: ".sqlite,.sqlite3,.db" },
  { kind: "xml" as const, label: "ModelExchange XML", accept: ".xml" },
];

function isAsyncResult(value: unknown): value is ImportAsyncResult {
  return typeof value === "object" && value !== null && "job_id" in value && "events_url" in value;
}

function isXmlSummary(value: AnySummary | null): value is XmlImportSummary {
  return typeof value === "object" && value !== null && "rvf_binary_count" in value;
}

/** 文件导入弹窗：.sqlite / .xml 上传，异步模式 + SSE 实时进度，完成后展示告警列表。 */
export function ImportModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [kind, setKind] = useState<"sqlite" | "xml">("sqlite");
  const [file, setFile] = useState<File | null>(null);
  const [workspaceName, setWorkspaceName] = useState("");
  const [phase, setPhase] = useState<Phase>("idle");
  const [progress, setProgress] = useState(0);
  const [currentTable, setCurrentTable] = useState<string | null>(null);
  const [summary, setSummary] = useState<AnySummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const unsubscribeRef = useRef<(() => void) | null>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    if (open) {
      setPhase("idle");
      setProgress(0);
      setSummary(null);
      setError(null);
      setFile(null);
      setCurrentTable(null);
    }
    return () => {
      unsubscribeRef.current?.();
      unsubscribeRef.current = null;
      if (pollRef.current) {
        clearInterval(pollRef.current);
        pollRef.current = null;
      }
    };
  }, [open]);

  const finish = (status: ImportJobStatus | null, finalSummary: AnySummary | null) => {
    unsubscribeRef.current?.();
    unsubscribeRef.current = null;
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
    setProgress(100);
    if (finalSummary) {
      setSummary(finalSummary);
      setPhase("done");
    } else {
      setPhase("failed");
      setError(status?.error_message ?? "导入失败（无详细信息）");
    }
    // 导入完成自动刷新 workspace 列表与统计
    void queryClient.invalidateQueries({ queryKey: ["workspaces"] });
    void queryClient.invalidateQueries({ queryKey: ["workspace"] });
    void queryClient.invalidateQueries({ queryKey: ["meta"] });
  };

  const watchJob = (jobId: string) => {
    setPhase("processing");
    // SSE 为主通道；轮询兜底（EventSource 连接失败时仍能拿到终态）
    let doneViaSse = false;
    unsubscribeRef.current = subscribeImportEvents(jobId, {
      onProgress: (status) => {
        setProgress(status.progress);
        const table = (status.stats_json as { current_table?: string } | null)?.current_table;
        if (table) setCurrentTable(table);
      },
      onDone: (status) => {
        doneViaSse = true;
        finish(status, (status.stats_json ?? null) as AnySummary | null);
      },
      onFailed: (status) => {
        doneViaSse = true;
        finish(status, null);
      },
    });
    pollRef.current = setInterval(async () => {
      if (doneViaSse) {
        if (pollRef.current) clearInterval(pollRef.current);
        return;
      }
      try {
        const status = await fetchImportJob(jobId);
        if (status.status === "succeeded") {
          finish(status, (status.stats_json ?? null) as AnySummary | null);
        } else if (status.status === "failed") {
          finish(status, null);
        } else {
          setProgress(status.progress);
              }
      } catch {
        /* 轮询失败等待下一轮 */
      }
    }, 1000);
  };

  const handleSubmit = async () => {
    if (!file) return;
    setError(null);
    setSummary(null);
    setProgress(0);
    setPhase("uploading");
    try {
      const result = await uploadImport(kind, file, { workspaceName: workspaceName || undefined, mode: "async" });
      if (isAsyncResult(result)) {
        setPhase("processing");
        watchJob(result.job_id);
      } else {
        // 同步模式兜底：直接拿到摘要
        setSummary(result);
        setProgress(100);
        setPhase("done");
        void queryClient.invalidateQueries({ queryKey: ["workspaces"] });
      }
    } catch (err) {
      setPhase("failed");
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  if (!open) return null;
  const warnings = summary?.warnings ?? [];
  const rvfCount = isXmlSummary(summary) ? summary.rvf_binary_count : null;
  const accept = KIND_OPTIONS.find((option) => option.kind === kind)?.accept ?? "";

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40" onClick={phase === "uploading" || phase === "processing" ? undefined : onClose} role="presentation">
      <div
        className="w-full max-w-lg rounded-xl border bg-background p-5 shadow-lg"
        onClick={(event) => event.stopPropagation()}
        role="dialog"
        aria-modal="true"
      >
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold">导入数据</h2>
          <button
            type="button"
            onClick={onClose}
            disabled={phase === "uploading" || phase === "processing"}
            className="rounded p-1 text-muted-foreground hover:bg-muted disabled:opacity-40"
            aria-label="关闭"
          >
            <X className="size-4" />
          </button>
        </div>

        {phase === "idle" && (
          <div className="mt-4 space-y-4">
            <div className="flex gap-2">
              {KIND_OPTIONS.map((option) => (
                <button
                  key={option.kind}
                  type="button"
                  onClick={() => {
                    setKind(option.kind);
                    setFile(null);
                  }}
                  className={`flex-1 rounded-lg border px-3 py-2 text-sm transition-colors ${
                    kind === option.kind ? "border-primary bg-primary/5 font-medium" : "hover:bg-muted/60"
                  }`}
                >
                  {option.label}
                </button>
              ))}
            </div>
            <label
              className="flex cursor-pointer flex-col items-center gap-2 rounded-lg border border-dashed p-6 text-sm text-muted-foreground hover:bg-muted/40"
              onDragOver={(event) => event.preventDefault()}
              onDrop={(event) => {
                event.preventDefault();
                const dropped = event.dataTransfer.files?.[0];
                if (dropped) setFile(dropped);
              }}
            >
              <FileUp className="size-6" />
              {file ? (
                <span className="text-foreground">
                  {file.name}（{(file.size / 1024).toFixed(1)} KB）
                </span>
              ) : (
                <span>点击选择或拖入文件（{accept}）</span>
              )}
              <input
                type="file"
                accept={accept}
                className="hidden"
                onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              />
            </label>
            <input
              value={workspaceName}
              onChange={(event) => setWorkspaceName(event.target.value)}
              placeholder="Workspace 名称（可选，默认取文件名）"
              className="h-9 w-full rounded-md border px-3 text-sm outline-none focus:ring-1 focus:ring-ring"
            />
            {error && <p className="rounded-md bg-destructive/10 p-2 text-sm text-destructive">{error}</p>}
            <div className="flex justify-end gap-2">
              <Button variant="outline" size="sm" onClick={onClose}>
                取消
              </Button>
              <Button size="sm" disabled={!file} onClick={handleSubmit}>
                开始导入
              </Button>
            </div>
          </div>
        )}

        {(phase === "uploading" || phase === "processing") && (
          <div className="mt-6 space-y-3 py-4">
            <div className="flex items-center gap-2 text-sm">
              <Loader2 className="size-4 animate-spin" />
              {phase === "uploading" ? "上传文件中…" : "正在解析与写入（SSE 实时进度）…"}
            </div>
            <div className="h-2 overflow-hidden rounded-full bg-muted">
              <div
                className="h-full rounded-full bg-primary transition-all duration-300"
                style={{ width: `${Math.max(progress, phase === "uploading" ? 5 : 12)}%` }}
              />
            </div>
            <div className="flex justify-between text-xs text-muted-foreground">
              <span>{currentTable ? `当前写入：${currentTable}` : "准备中…"}</span>
              <span>{progress}%</span>
            </div>
          </div>
        )}

        {phase === "done" && summary && (
          <div className="mt-4 space-y-3">
            <div className="flex items-center gap-2 text-sm font-medium text-emerald-700">
              <CheckCircle2 className="size-4" />
              导入完成{summary.idempotent ? "（幂等命中，未重复写入）" : ""}
            </div>
            <div className="grid grid-cols-2 gap-2 text-sm">
              {Object.entries(summary.table_counts ?? {})
                .filter(([, count]) => count > 0)
                .map(([table, count]) => (
                  <div key={table} className="flex justify-between rounded border px-2 py-1">
                    <span className="text-muted-foreground">{table}</span>
                    <span className="font-mono">{count}</span>
                  </div>
                ))}
            </div>
            {rvfCount !== null && rvfCount > 0 && (
              <div className="rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
                <div className="flex items-center gap-1.5 font-medium text-amber-700">
                  <AlertTriangle className="size-4" />
                  {rvfCount} 个对象仅含二进制描述（rvf_binary）
                </div>
                <p className="mt-1 text-xs text-muted-foreground">
                  这些对象的描述为二进制负载（无可用纯文本），详情页将显示原始负载引用，不显示空白误导。
                </p>
              </div>
            )}
            {warnings.length > 0 && (
              <div>
                <div className="text-xs font-medium text-muted-foreground">导入告警</div>
                <ul className="mt-1 max-h-40 space-y-1 overflow-auto rounded-md bg-muted/60 p-2 text-xs">
                  {warnings.map((warning, index) => (
                    <li key={index} className="flex gap-1.5">
                      <AlertTriangle className="mt-0.5 size-3 shrink-0 text-amber-600" />
                      <span className="break-all">{warning}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {summary.dangling_edge_count > 0 && (
              <div className="rounded-md border border-destructive/40 bg-destructive/5 p-2 text-sm">
                悬空边 {summary.dangling_edge_count} 条（目标对象缺失，已保留但未连接）
              </div>
            )}
            <div className="flex justify-end">
              <Button size="sm" onClick={onClose}>
                关闭
              </Button>
            </div>
          </div>
        )}

        {phase === "failed" && (
          <div className="mt-6 space-y-3 py-2">
            <div className="flex items-center gap-2 text-sm font-medium text-destructive">
              <XCircle className="size-4" />
              导入失败
            </div>
            <p className="break-all rounded-md bg-destructive/10 p-2 text-sm">{error}</p>
            <div className="flex justify-end gap-2">
              <Button variant="outline" size="sm" onClick={() => setPhase("idle")}>
                返回重试
              </Button>
              <Button size="sm" onClick={onClose}>
                关闭
              </Button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
