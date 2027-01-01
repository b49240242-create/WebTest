import { lazy, Suspense } from "react";
import { HashRouter, Navigate, Route, Routes } from "react-router-dom";

import { ErrorBoundary } from "@/components/ErrorBoundary";
import { Loading } from "@/components/common/States";
import { AppShell } from "@/components/layout/AppShell";
import { ChecksPage } from "@/pages/Checks";
import { ExplorerPage } from "@/pages/Explorer";
import { OverviewPage } from "@/pages/Overview";

// 图谱页依赖 ELK 布局引擎（体积大），按路由懒加载，避免拖慢其余页面首屏
const TraceGraphPage = lazy(() =>
  import("@/pages/TraceGraph").then((module) => ({ default: module.TraceGraphPage })),
);
const TopologyViewPage = lazy(() =>
  import("@/pages/TopologyView").then((module) => ({ default: module.TopologyViewPage })),
);

function App() {
  return (
    <ErrorBoundary>
      <HashRouter>
        <Routes>
          <Route element={<AppShell />}>
            <Route index element={<Navigate to="/overview" replace />} />
            <Route path="/overview" element={<OverviewPage />} />
            <Route path="/explorer" element={<ExplorerPage />} />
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
