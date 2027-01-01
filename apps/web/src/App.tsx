import { lazy, Suspense, type ReactNode } from "react";
import { HashRouter, Navigate, Route, Routes } from "react-router-dom";

import { ErrorBoundary } from "@/components/ErrorBoundary";
import { Loading } from "@/components/common/States";
import { AppShell } from "@/components/layout/AppShell";
import { ChecksPage } from "@/pages/Checks";
import { ExplorerPage } from "@/pages/Explorer";
import { LoginPage } from "@/pages/Login";
import { OverviewPage } from "@/pages/Overview";
import { useAuthStore } from "@/stores/authStore";
import { GridViewPage } from "@/pages/GridView";

// 图谱页依赖 ELK 布局引擎（体积大），按路由懒加载，避免拖慢其余页面首屏
const TraceGraphPage = lazy(() =>
  import("@/pages/TraceGraph").then((module) => ({ default: module.TraceGraphPage })),
);
const TopologyViewPage = lazy(() =>
  import("@/pages/TopologyView").then((module) => ({ default: module.TopologyViewPage })),
);

function RequireAuth({ children }: { children: ReactNode }) {
  const token = useAuthStore((state) => state.token);
  if (!token) return <Navigate to="/login" replace />;
  return <>{children}</>;
}

function App() {
  return (
    <ErrorBoundary>
      <HashRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route
            element={
              <RequireAuth>
                <AppShell />
              </RequireAuth>
            }
          >
            <Route index element={<Navigate to="/overview" replace />} />
            <Route path="/overview" element={<OverviewPage />} />
            <Route path="/explorer" element={<ExplorerPage />} />
            <Route path="/grid" element={<GridViewPage />} />
            <Route
              path="/trace"
              element={
                <Suspense fallback={<Loading label="加载图谱引擎…" className="h-full" />}>
                  <TraceGraphPage />
                </Suspense>
              }
            />
            <Route
              path="/topology"
              element={
                <Suspense fallback={<Loading label="加载拓扑视图…" className="h-full" />}>
                  <TopologyViewPage />
                </Suspense>
              }
            />
            <Route path="/checks" element={<ChecksPage />} />
            <Route path="*" element={<Navigate to="/overview" replace />} />
          </Route>
        </Routes>
      </HashRouter>
    </ErrorBoundary>
  );
}

export default App;
