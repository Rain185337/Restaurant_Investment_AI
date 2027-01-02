import { useEffect, useState, type JSX } from "react";
import TopNav from "@/components/layout/TopNav";
import Footer from "@/components/layout/Footer";
import ToastProvider from "@/components/ui/ToastProvider";
import { api } from "@/api/client";
import { useWorkspace, WorkspaceProvider } from "@/store/workspace";
import type { MetaResponse, ViewKey } from "@/types/api";
import DialogueView from "@/views/dialogue";
import LocationView from "@/views/location";
import CalcView from "@/views/calc";
import ReportView from "@/views/report";
import HistoryView from "@/views/history";

const VIEWS: Record<ViewKey, () => JSX.Element> = {
  dialogue: DialogueView,
  location: LocationView,
  calc: CalcView,
  report: ReportView,
  history: HistoryView,
};

function Shell() {
  const { state, dispatch } = useWorkspace();
  const [metaError, setMetaError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    api
      .get<MetaResponse>("/meta")
      .then((meta) => {
        if (!alive) return;
        dispatch({ type: "SET_META", meta });
        dispatch({
          type: "SET_PROVIDER_MODE",
          mode: meta.default_provider_mode === "mcp" ? "mcp" : "mock",
        });
        dispatch({ type: "SET_DATA_MONTH", month: meta.default_month || "202609" });
      })
      .catch((err: unknown) => {
        if (!alive) return;
        setMetaError(err instanceof Error ? err.message : "加载元数据失败");
      });
    return () => {
      alive = false;
    };
  }, [dispatch]);

  const ActiveView = VIEWS[state.activeView] || DialogueView;

  return (
    <div className="app-shell">
      <TopNav />
      {metaError ? (
        <div className="wrap" style={{ paddingTop: 12 }}>
          <div className="banner warn" role="alert">
            元数据加载失败：{metaError}。可确认后端服务已启动后刷新页面。
          </div>
        </div>
      ) : null}
      <main className="wrap app-main">
        <div className="view-stage" key={state.activeView} data-view={state.activeView}>
          <ActiveView />
        </div>
      </main>
      <Footer />
    </div>
  );
}

export default function App() {
  return (
    <WorkspaceProvider>
      <ToastProvider>
        <Shell />
      </ToastProvider>
    </WorkspaceProvider>
  );
}
