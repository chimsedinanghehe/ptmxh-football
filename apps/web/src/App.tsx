import {
  Brain,
  ChartDonut,
  CirclesThreePlus,
  MagnifyingGlass,
  Path,
  ShieldCheck,
  SoccerBall,
} from "@phosphor-icons/react";
import { lazy, Suspense, useEffect, useState, type ComponentType } from "react";
import { api } from "./api";

const OverviewPage = lazy(() =>
  import("./pages/OverviewPage").then((module) => ({ default: module.OverviewPage })),
);
const NodeExplorerPage = lazy(() =>
  import("./pages/NodeExplorerPage").then((module) => ({ default: module.NodeExplorerPage })),
);
const PathExplorerPage = lazy(() =>
  import("./pages/PathExplorerPage").then((module) => ({ default: module.PathExplorerPage })),
);
const InsightsPage = lazy(() =>
  import("./pages/InsightsPage").then((module) => ({ default: module.InsightsPage })),
);
const CommunityExplorerPage = lazy(() =>
  import("./pages/CommunityExplorerPage").then((module) => ({ default: module.CommunityExplorerPage })),
);
const QualityPage = lazy(() =>
  import("./pages/QualityPage").then((module) => ({ default: module.QualityPage })),
);

type PageId = "overview" | "nodes" | "communities" | "quality" | "paths" | "insights";

const navigation: Array<{
  id: PageId;
  label: string;
  icon: ComponentType<{ size?: number; weight?: "regular" | "fill" }>;
}> = [
  { id: "overview", label: "Tổng quan", icon: ChartDonut },
  { id: "nodes", label: "Khám phá thực thể", icon: MagnifyingGlass },
  { id: "communities", label: "Cộng đồng", icon: CirclesThreePlus },
  { id: "quality", label: "Chất lượng", icon: ShieldCheck },
  { id: "paths", label: "Đường đi", icon: Path },
  { id: "insights", label: "Hỏi đáp AI", icon: Brain },
];

export default function App() {
  const [page, setPage] = useState<PageId>("overview");
  const [health, setHealth] = useState<"checking" | "online" | "offline">("checking");

  useEffect(() => {
    const controller = new AbortController();
    api.health(controller.signal)
      .then(() => setHealth("online"))
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === "AbortError") return;
        setHealth("offline");
      });
    return () => controller.abort();
  }, []);

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <span><SoccerBall size={23} weight="fill" /></span>
          <div>
            <strong>Football KG</strong>
          </div>
        </div>
        <nav aria-label="Điều hướng chính">
          {navigation.map((item) => {
            const Icon = item.icon;
            return (
              <button
                type="button"
                className={page === item.id ? "active" : ""}
                aria-current={page === item.id ? "page" : undefined}
                key={item.id}
                onClick={() => setPage(item.id)}
              >
                <Icon size={19} weight={page === item.id ? "fill" : "regular"} />
                {item.label}
              </button>
            );
          })}
        </nav>
        <div className="sidebar-foot">
          <div className={`connection connection-${health}`}>
            <span aria-hidden="true" />
            {health === "online" ? "Đã kết nối" : health === "offline" ? "Mất kết nối" : "Đang kết nối"}
          </div>
        </div>
      </aside>

      <main>
        <Suspense fallback={<div className="state-panel">Đang mở màn hình...</div>}>
          {page === "overview" && <OverviewPage />}
          {page === "nodes" && <NodeExplorerPage />}
          {page === "communities" && <CommunityExplorerPage />}
          {page === "quality" && <QualityPage />}
          {page === "paths" && <PathExplorerPage />}
          {page === "insights" && <InsightsPage />}
        </Suspense>
      </main>
    </div>
  );
}
