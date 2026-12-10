import {
  ArrowClockwise,
  Database,
  Graph,
  LinkSimple,
  ShieldCheck,
  type Icon,
} from "@phosphor-icons/react";
import { useEffect, useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, LabelList, XAxis, YAxis } from "recharts";
import { api } from "../api";
import { ErrorBlock, LoadingBlock } from "../components/States";
import { entityTypeLabel, relationLabel, roleLabel } from "../displayLabels";
import type { OverviewResponse } from "../types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart";

const formatNumber = (value: number) => new Intl.NumberFormat("vi-VN").format(value);
const formatPercent = (value: number) =>
  new Intl.NumberFormat("vi-VN", { style: "percent", maximumFractionDigits: 1 }).format(value);

const roleColor: Record<string, string> = {
  player: "var(--chart-1)",
  coach: "var(--chart-2)",
  agent: "var(--chart-3)",
  club: "var(--chart-4)",
};

const relationChartConfig = {
  count: { label: "Số quan hệ", color: "var(--chart-1)" },
} satisfies ChartConfig;

const plannedMetricLabel: Record<string, string> = {
  degree_centrality: "Mức độ kết nối",
  pagerank: "PageRank",
  core_number: "Bậc lõi",
};

function MetricCard({ label, value, icon: MetricIcon, footer }: { label: string; value: number; icon: Icon; footer: string }) {
  return (
    <Card className="gap-3">
      <CardHeader>
        <CardDescription>{label}</CardDescription>
        <CardTitle className="text-3xl font-semibold tabular-nums tracking-tight">{formatNumber(value)}</CardTitle>
        <CardAction>
          <span className="flex size-9 items-center justify-center rounded-lg bg-primary/10 text-primary">
            <MetricIcon size={18} />
          </span>
        </CardAction>
      </CardHeader>
      <CardFooter className="text-xs text-muted-foreground">{footer}</CardFooter>
    </Card>
  );
}

export function OverviewPage() {
  const [data, setData] = useState<OverviewResponse | null>(null);
  const [error, setError] = useState("");
  const [runningAnalytics, setRunningAnalytics] = useState(false);
  const [runMessage, setRunMessage] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    api
      .overview(controller.signal)
      .then(setData)
      .catch((cause: unknown) => {
        if (cause instanceof DOMException && cause.name === "AbortError") return;
        setError(cause instanceof Error ? cause.message : "Lỗi không xác định");
      });
    return () => controller.abort();
  }, []);

  const handleRunAnalytics = async () => {
    setRunningAnalytics(true);
    setRunMessage("");
    setError("");
    try {
      await api.runAnalytics();
      const refreshed = await api.overview();
      setData(refreshed);
      setRunMessage("Đã cập nhật chỉ số.");
    } catch (cause: unknown) {
      setError(cause instanceof Error ? cause.message : "Không thể tính lại chỉ số");
    } finally {
      setRunningAnalytics(false);
    }
  };

  const relations = useMemo(
    () =>
      Object.entries(data?.relation_types ?? {})
        .sort((left, right) => right[1] - left[1])
        .map(([name, count]) => ({ name: relationLabel(name), count })),
    [data],
  );

  if (error && !data) return <ErrorBlock message={error} />;
  if (!data) return <LoadingBlock label="Đang tải tổng quan..." />;

  const analytics = data.data_status.analytics;
  const roleTotal = Object.values(data.roles).reduce((sum, count) => sum + count, 0) || 1;

  return (
    <div className="mx-auto grid max-w-[1440px] gap-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div className="grid gap-1">
          <h1 className="text-3xl font-semibold tracking-tight text-foreground">Tổng quan mạng quan hệ</h1>
          <p className="text-sm text-muted-foreground">
            Snapshot {data.data_status.snapshot_id} · cập nhật {new Date(data.data_status.loaded_at).toLocaleString("vi-VN")}
          </p>
        </div>
        <Button onClick={handleRunAnalytics} disabled={runningAnalytics}>
          <ArrowClockwise weight="bold" className={runningAnalytics ? "animate-spin" : undefined} />
          {runningAnalytics ? "Đang tính..." : "Tính lại chỉ số"}
        </Button>
      </header>

      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {runMessage && <p className="text-sm text-primary">{runMessage}</p>}

      <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4" aria-label="Chỉ số mạng quan hệ">
        <MetricCard label="Thực thể" value={data.nodes} icon={Database} footer={`${Object.keys(data.entity_types).length} loại thực thể`} />
        <MetricCard label="Quan hệ" value={data.edges} icon={LinkSimple} footer={`${relations.length} loại quan hệ`} />
        <MetricCard
          label="Dẫn chứng"
          value={data.evidence}
          icon={ShieldCheck}
          footer={`Trung bình ${new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 1 }).format(data.evidence / Math.max(1, data.edges))} dẫn chứng mỗi quan hệ`}
        />
        <MetricCard
          label="Thực thể có quan hệ"
          value={data.participating_nodes}
          icon={Graph}
          footer={`${formatPercent(data.participating_nodes / Math.max(1, data.nodes))} tổng số thực thể`}
        />
      </section>

      <section className="grid items-start gap-4 lg:grid-cols-[minmax(0,1.6fr)_minmax(300px,1fr)]">
        <Card>
          <CardHeader>
            <CardTitle>Phân bố quan hệ</CardTitle>
            <CardDescription>Số quan hệ theo từng loại, sắp xếp giảm dần</CardDescription>
            <CardAction>
              <Badge variant="secondary">{relations.length} loại</Badge>
            </CardAction>
          </CardHeader>
          <CardContent>
            <ChartContainer config={relationChartConfig} className="w-full" style={{ height: Math.max(240, relations.length * 36) }}>
              <BarChart data={relations} layout="vertical" margin={{ left: 8, right: 56 }}>
                <CartesianGrid horizontal={false} />
                <XAxis type="number" dataKey="count" hide />
                <YAxis type="category" dataKey="name" width={190} tickLine={false} axisLine={false} />
                <ChartTooltip cursor={false} content={<ChartTooltipContent hideLabel={false} />} />
                <Bar dataKey="count" fill="var(--color-count)" radius={6} barSize={20}>
                  <LabelList
                    dataKey="count"
                    position="right"
                    className="fill-foreground"
                    fontSize={12}
                    formatter={(value) => formatNumber(Number(value))}
                  />
                </Bar>
              </BarChart>
            </ChartContainer>
          </CardContent>
        </Card>

        <div className="grid gap-4">
          <Card>
            <CardHeader>
              <CardTitle>Thực thể và vai trò</CardTitle>
              <CardDescription>Cơ cấu các nút trong đồ thị</CardDescription>
            </CardHeader>
            <CardContent className="grid gap-4">
              <dl className="grid grid-cols-2 gap-3">
                {Object.entries(data.entity_types).map(([name, count]) => (
                  <div key={name} className="rounded-lg border bg-muted/40 p-3">
                    <dt className="text-xs text-muted-foreground">{entityTypeLabel(name)}</dt>
                    <dd className="text-xl font-semibold tabular-nums text-foreground">{formatNumber(count)}</dd>
                  </div>
                ))}
              </dl>
              <div className="grid gap-3">
                {Object.entries(data.roles).map(([name, count]) => (
                  <div key={name} className="grid gap-1.5">
                    <div className="flex items-center justify-between text-sm">
                      <span className="flex items-center gap-2 text-muted-foreground">
                        <span className="size-2.5 rounded-full" style={{ background: roleColor[name] ?? "var(--chart-5)" }} />
                        {roleLabel(name)}
                      </span>
                      <span className="font-medium tabular-nums text-foreground">{formatNumber(count)}</span>
                    </div>
                    <div className="h-1.5 overflow-hidden rounded-full bg-muted">
                      <div
                        className="h-full rounded-full"
                        style={{ width: `${(count / roleTotal) * 100}%`, background: roleColor[name] ?? "var(--chart-5)" }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Phân tích mạng</CardTitle>
              <CardDescription>Cộng đồng và đặc tính small-world</CardDescription>
              <CardAction>
                {analytics.status === "ready" ? <Badge>Đã tính</Badge> : <Badge variant="outline">Chưa tính</Badge>}
              </CardAction>
            </CardHeader>
            <CardContent>
              {analytics.status === "ready" ? (
                <div className="grid gap-4">
                  <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
                    {[
                      ["Cộng đồng", String(analytics.community_count)],
                      ["Độ phân cụm", analytics.modularity.toFixed(4)],
                      ["Đường đi trung bình", Number(analytics.small_world.average_shortest_path ?? 0).toFixed(3)],
                      ["Đường kính", String(Number(analytics.small_world.diameter ?? 0))],
                      ["Hệ số kết cụm", Number(analytics.small_world.clustering_coefficient ?? 0).toFixed(4)],
                      ["Chỉ số small-world σ", Number(analytics.small_world.small_world_sigma ?? 0).toFixed(2)],
                    ].map(([label, value]) => (
                      <div key={label} className="grid gap-0.5">
                        <dt className="text-xs text-muted-foreground">{label}</dt>
                        <dd className="font-semibold tabular-nums text-foreground">{value}</dd>
                      </div>
                    ))}
                  </dl>
                  <div className="rounded-lg border border-primary/30 bg-primary/10 px-3 py-2 text-sm text-foreground">
                    {analytics.small_world.is_small_world ? "Mạng có đặc tính small-world" : "Chưa đủ bằng chứng về small-world"}
                  </div>
                </div>
              ) : (
                <div className="flex flex-wrap gap-2">
                  {analytics.planned_metrics.map((metric) => (
                    <Badge key={metric} variant="outline">{plannedMetricLabel[metric] ?? "Cộng đồng"}</Badge>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      </section>
    </div>
  );
}
