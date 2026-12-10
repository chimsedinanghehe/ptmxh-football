import {
  Brain,
  ChartDonut,
  CirclesThreePlus,
  MagnifyingGlass,
  Moon,
  Path,
  SoccerBall,
  Sun,
} from "@phosphor-icons/react";
import { lazy, Suspense, useEffect, useState, type ComponentType } from "react";
import { api } from "./api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import {
  Sidebar,
  SidebarContent,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarInset,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
  SidebarRail,
  SidebarTrigger,
} from "@/components/ui/sidebar";
import { TooltipProvider } from "@/components/ui/tooltip";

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

type PageId = "overview" | "nodes" | "communities" | "paths" | "insights";

type NavItem = {
  id: PageId;
  label: string;
  icon: ComponentType<{ size?: number; weight?: "regular" | "fill" }>;
};

const navigationGroups: Array<{ label: string; items: NavItem[] }> = [
  {
    label: "Khám phá",
    items: [
      { id: "overview", label: "Tổng quan", icon: ChartDonut },
      { id: "nodes", label: "Khám phá thực thể", icon: MagnifyingGlass },
      { id: "paths", label: "Đường đi", icon: Path },
    ],
  },
  {
    label: "Phân tích",
    items: [
      { id: "communities", label: "Cộng đồng & insight", icon: CirclesThreePlus },
      { id: "insights", label: "Hỏi đáp AI", icon: Brain },
    ],
  },
];

const pageLabel = Object.fromEntries(
  navigationGroups.flatMap((group) => group.items.map((item) => [item.id, item.label])),
) as Record<PageId, string>;

const healthLabel = { checking: "Đang kết nối", online: "Đã kết nối", offline: "Mất kết nối" } as const;

export default function App() {
  const [page, setPage] = useState<PageId>("overview");
  const [health, setHealth] = useState<"checking" | "online" | "offline">("checking");
  const [dark, setDark] = useState(() => document.documentElement.classList.contains("dark"));

  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    localStorage.setItem("theme", dark ? "dark" : "light");
  }, [dark]);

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
    <TooltipProvider>
      <SidebarProvider>
        <Sidebar collapsible="icon" variant="inset">
          <SidebarHeader>
            <SidebarMenu>
              <SidebarMenuItem>
                <SidebarMenuButton size="lg" onClick={() => setPage("overview")}>
                  <span className="flex aspect-square size-8 items-center justify-center rounded-lg bg-sidebar-primary text-sidebar-primary-foreground">
                    <SoccerBall size={20} weight="fill" />
                  </span>
                  <span className="grid flex-1 text-left leading-tight">
                    <span className="truncate font-semibold text-foreground">Football KG</span>
                    <span className="truncate text-xs">Mạng quan hệ bóng đá</span>
                  </span>
                </SidebarMenuButton>
              </SidebarMenuItem>
            </SidebarMenu>
          </SidebarHeader>

          <SidebarContent>
            {navigationGroups.map((group) => (
              <SidebarGroup key={group.label}>
                <SidebarGroupLabel>{group.label}</SidebarGroupLabel>
                <SidebarMenu>
                  {group.items.map((item) => {
                    const Icon = item.icon;
                    const active = page === item.id;
                    return (
                      <SidebarMenuItem key={item.id}>
                        <SidebarMenuButton
                          isActive={active}
                          tooltip={item.label}
                          aria-current={active ? "page" : undefined}
                          onClick={() => setPage(item.id)}
                        >
                          <Icon weight={active ? "fill" : "regular"} />
                          <span>{item.label}</span>
                        </SidebarMenuButton>
                      </SidebarMenuItem>
                    );
                  })}
                </SidebarMenu>
              </SidebarGroup>
            ))}
          </SidebarContent>

          <SidebarRail />
        </Sidebar>

        <SidebarInset className="min-w-0">
          <header className="sticky top-0 z-20 flex h-14 shrink-0 items-center gap-2 border-b bg-background/80 px-4 backdrop-blur">
            <SidebarTrigger className="-ml-1" />
            <Separator orientation="vertical" className="mr-2 data-[orientation=vertical]:h-4" />
            <span className="text-sm text-muted-foreground">Football KG</span>
            <span className="text-sm text-muted-foreground">/</span>
            <span className="text-sm font-medium text-foreground">{pageLabel[page]}</span>
            <Badge variant="outline" className={`connection connection-${health} ml-auto gap-2`}>
              <span aria-hidden="true" />
              {healthLabel[health]}
            </Badge>
            <Button
              variant="ghost"
              size="icon"
              aria-label={dark ? "Chuyển sang giao diện sáng" : "Chuyển sang giao diện tối"}
              title={dark ? "Giao diện sáng" : "Giao diện tối"}
              onClick={() => setDark((value) => !value)}
            >
              {dark ? <Sun size={18} /> : <Moon size={18} />}
            </Button>
          </header>
          <div className="page-body">
            <Suspense fallback={<div className="state-panel">Đang mở màn hình...</div>}>
              {page === "overview" && <OverviewPage />}
              {page === "nodes" && <NodeExplorerPage />}
              {page === "communities" && <CommunityExplorerPage />}
              {page === "paths" && <PathExplorerPage />}
              {page === "insights" && <InsightsPage />}
            </Suspense>
          </div>
        </SidebarInset>
      </SidebarProvider>
    </TooltipProvider>
  );
}
