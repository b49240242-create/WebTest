import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { LogIn } from "lucide-react";

import { loginApi } from "@/api/api";
import { ApiResponseError } from "@/api/api";
import { Button } from "@/components/ui/button";
import { useAuthStore } from "@/stores/authStore";

/** 登录页（TASK-018）：JWT 本地登录；首次登录自动引导管理员 admin/admin123。 */
export function LoginPage() {
  const navigate = useNavigate();
  const setAuth = useAuthStore((state) => state.setAuth);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!username.trim() || !password) {
      setError("请输入用户名与密码。");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const result = await loginApi(username.trim(), password);
      setAuth(result.access_token, result.user);
      navigate("/overview", { replace: true });
    } catch (err) {
      if (err instanceof ApiResponseError) {
        setError(err.code === "invalid_credentials" ? "用户名或密码错误。" : err.message);
      } else {
        setError(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-muted/30 p-4">
      <form
        onSubmit={handleSubmit}
        className="w-full max-w-sm rounded-xl border bg-background p-6 shadow-sm"
      >
        <div className="flex items-center gap-2">
          <span className="inline-flex size-8 items-center justify-center rounded-md bg-primary text-primary-foreground">
            <LogIn className="size-4" />
          </span>
          <div>
            <h1 className="text-base font-semibold">登录 WebTest</h1>
            <p className="text-[11px] text-muted-foreground">元模型驱动的建模与分析平台</p>
          </div>
        </div>

        <div className="mt-5 space-y-3">
          <label className="block text-xs text-muted-foreground">
            用户名
            <input
              autoFocus
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              autoComplete="username"
              placeholder="admin"
              className="mt-1 h-9 w-full rounded-md border bg-background px-2.5 text-sm text-foreground"
            />
          </label>
          <label className="block text-xs text-muted-foreground">
            密码
            <input
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              autoComplete="current-password"
              placeholder="••••••••"
              className="mt-1 h-9 w-full rounded-md border bg-background px-2.5 text-sm text-foreground"
            />
          </label>
        </div>

        {error && (
          <div className="mt-3 rounded-md border border-destructive/40 bg-destructive/10 px-2.5 py-1.5 text-xs text-destructive">
            {error}
          </div>
        )}

        <Button type="submit" size="sm" className="mt-4 h-9 w-full" disabled={submitting}>
          {submitting ? "登录中…" : "登录"}
        </Button>

        <p className="mt-3 text-center text-[11px] text-muted-foreground">
          本地开发默认管理员：<code className="rounded bg-muted px-1">admin</code> /{" "}
          <code className="rounded bg-muted px-1">admin123</code>（首次登录自动创建）
        </p>
      </form>
    </div>
  );
}
