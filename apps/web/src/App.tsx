import { useQueryClient } from "@tanstack/react-query";
import { Database, Loader2, RefreshCw, Server, Tag } from "lucide-react";

import { API_BASE_URL } from "@/api/client";
import { Button } from "@/components/ui/button";
import { useHealth } from "@/hooks/useHealth";
import { useUiStore } from "@/stores/uiStore";

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border bg-background p-4">
      <div className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{label}</div>
      <div className="mt-1 break-all font-mono text-sm">{value}</div>
    </div>
  );
}

function App() {
  const queryClient = useQueryClient();
  const { data, error, isPending, isError, isFetching, dataUpdatedAt, refetch } = useHealth();
  const showRawJson = useUiStore((state) => state.showRawJson);
  const toggleShowRawJson = useUiStore((state) => state.toggleShowRawJson);

  const handleRefresh = () => {
    void queryClient.invalidateQueries({ queryKey: ["health"] });
    void refetch();
  };

  return (
    <div className="min-h-screen bg-muted/40">
      <header className="border-b bg-background">
        <div className="mx-auto flex max-w-4xl items-center justify-between px-6 py-4">
          <div>
            <h1 className="text-xl font-semibold tracking-tight">WebTest</h1>
            <p className="text-sm text-muted-foreground">
              阶段 0 · 前后端契约联调（OpenAPI → TypeScript 类型链路）
            </p>
          </div>
          <Button variant="outline" size="sm" onClick={handleRefresh} disabled={isFetching}>
            {isFetching ? <Loader2 className="size-4 animate-spin" /> : <RefreshCw className="size-4" />}
            刷新
          </Button>
        </div>
      </header>

      <main className="mx-auto max-w-4xl space-y-6 px-6 py-8">
        <section className="rounded-xl border bg-card p-6 text-card-foreground shadow-sm">
          <h2 className="text-base font-semibold">后端连通状态</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            请求 <code className="rounded bg-muted px-1 py-0.5 text-xs">GET {API_BASE_URL}/api/v1/health</code>
          </p>

          {isPending ? (
            <div className="mt-6 flex items-center gap-2 text-sm text-muted-foreground" role="status">
              <Loader2 className="size-4 animate-spin" />
              正在检查后端连通性…
            </div>
          ) : isError ? (
            <div className="mt-6 rounded-lg border border-destructive/40 bg-destructive/5 p-4">
              <div className="text-sm font-medium text-destructive">后端不可达</div>
              <p className="mt-1 text-sm text-muted-foreground">{error instanceof Error ? error.message : "未知错误"}</p>
              <Button className="mt-3" size="sm" variant="outline" onClick={handleRefresh}>
                重试
              </Button>
            </div>
          ) : (
            <>
              <div className="mt-5 flex flex-wrap items-center gap-2">
                <span
                  className={
                    data.status === "ok"
                      ? "inline-flex items-center gap-1.5 rounded-full bg-emerald-500/10 px-2.5 py-1 text-xs font-medium text-emerald-700"
                      : "inline-flex items-center gap-1.5 rounded-full bg-amber-500/10 px-2.5 py-1 text-xs font-medium text-amber-700"
                  }
                >
                  <span
                    className={
                      data.status === "ok"
                        ? "size-1.5 rounded-full bg-emerald-500"
                        : "size-1.5 rounded-full bg-amber-500"
                    }
                  />
                  {data.status === "ok" ? "服务正常" : "服务降级（数据库不可用）"}
                </span>
                {dataUpdatedAt > 0 && (
                  <span className="text-xs text-muted-foreground">
                    上次检查：{new Date(dataUpdatedAt).toLocaleTimeString()}
                  </span>
                )}
              </div>

              <div className="mt-4 grid gap-3 sm:grid-cols-2">
                <div className="flex items-center gap-3 rounded-lg border bg-background p-4">
                  <Server className="size-4 text-muted-foreground" />
                  <div>
                    <div className="text-xs text-muted-foreground">服务状态</div>
                    <div className="font-mono text-sm">{data.status}</div>
                  </div>
                </div>
                <div className="flex items-center gap-3 rounded-lg border bg-background p-4">
                  <Database className="size-4 text-muted-foreground" />
                  <div>
                    <div className="text-xs text-muted-foreground">数据库连通</div>
                    <div className="font-mono text-sm">{data.db_connected ? "true" : "false"}</div>
                  </div>
                </div>
                <Field label="数据库方言" value={data.db_dialect} />
                <div className="flex items-center gap-3 rounded-lg border bg-background p-4">
                  <Tag className="size-4 text-muted-foreground" />
                  <div>
                    <div className="text-xs text-muted-foreground">后端版本</div>
                    <div className="font-mono text-sm">{data.version}</div>
                  </div>
                </div>
              </div>

              <div className="mt-4">
                <Button variant="ghost" size="sm" onClick={toggleShowRawJson}>
                  {showRawJson ? "隐藏原始响应" : "查看原始响应"}
                </Button>
                {showRawJson && (
                  <pre className="mt-2 overflow-auto rounded-lg bg-muted p-3 text-xs">
                    {JSON.stringify(data, null, 2)}
                  </pre>
                )}
              </div>
            </>
          )}
        </section>
      </main>
    </div>
  );
}

export default App;
