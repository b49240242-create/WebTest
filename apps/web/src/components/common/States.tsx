import { Loader2 } from "lucide-react";

export function Loading({ label = "加载中…", className = "" }: { label?: string; className?: string }) {
  return (
    <div className={`flex items-center justify-center gap-2 p-6 text-sm text-muted-foreground ${className}`} role="status">
      <Loader2 className="size-4 animate-spin" />
      {label}
    </div>
  );
}

export function Empty({
  title = "暂无数据",
  hint,
  action,
}: {
  title?: string;
  hint?: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 p-8 text-center">
      <div className="text-sm font-medium text-muted-foreground">{title}</div>
      {hint && <div className="max-w-sm text-xs text-muted-foreground/80">{hint}</div>}
      {action}
    </div>
  );
}

export function ErrorPanel({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="m-4 rounded-lg border border-destructive/40 bg-destructive/5 p-4">
      <div className="text-sm font-medium text-destructive">请求失败</div>
      <p className="mt-1 break-all text-sm text-muted-foreground">{message}</p>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="mt-3 rounded-md border px-3 py-1.5 text-xs font-medium hover:bg-muted"
        >
          重试
        </button>
      )}
    </div>
  );
}
