import {
  ArrowClockwise,
  Database,
  Graph,
  LinkSimple,
  ShieldCheck,
} from "@phosphor-icons/react";
import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { ErrorBlock, LoadingBlock } from "../components/States";
import { entityTypeLabel, relationLabel, roleLabel } from "../displayLabels";
import type { OverviewResponse } from "../types";

const formatNumber = (value: number) => new Intl.NumberFormat("vi-VN").format(value);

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
      Object.entries(data?.relation_types ?? {}).sort((left, right) => right[1] - left[1]),
    [data],
  );
  const maxRelation = relations[0]?.[1] ?? 1;

  if (error && !data) return <ErrorBlock message={error} />;
  if (!data) return <LoadingBlock label="Đang tải tổng quan..." />;

  return (
    <div className="page-stack">
      <header className="page-header">
        <div>
          <h1>Tổng quan mạng quan hệ</h1>
        </div>
      </header>

      <section className="metric-grid" aria-label="Chỉ số mạng quan hệ">
        <article className="metric-card">
          <Database size={20} />
          <span>Thực thể</span>
          <strong>{formatNumber(data.nodes)}</strong>
        </article>
        <article className="metric-card">
          <LinkSimple size={20} />
          <span>Quan hệ</span>
          <strong>{formatNumber(data.edges)}</strong>
        </article>
        <article className="metric-card">
          <ShieldCheck size={20} />
          <span>Dẫn chứng</span>
          <strong>{formatNumber(data.evidence)}</strong>
        </article>
        <article className="metric-card">
          <Graph size={20} />
          <span>Thực thể có quan hệ</span>
          <strong>{formatNumber(data.participating_nodes)}</strong>
        </article>
      </section>

      <section className="overview-grid">
        <article className="panel relation-panel">
          <div className="panel-heading">
            <div>
              <h2>Phân bố quan hệ</h2>
            </div>
            <span>{relations.length} loại</span>
          </div>
          <div className="relation-bars">
            {relations.map(([name, count]) => (
              <div className="relation-row" key={name}>
                <div>
                  <span>{relationLabel(name)}</span>
                  <strong>{formatNumber(count)}</strong>
                </div>
                <div className="bar-track" aria-hidden="true">
                  <span style={{ width: `${Math.max(2, (count / maxRelation) * 100)}%` }} />
                </div>
              </div>
            ))}
          </div>
        </article>

        <div className="overview-side">
          <article className="panel">
            <div className="panel-heading">
              <div>
                <h2>Thực thể và vai trò</h2>
              </div>
            </div>
            <dl className="compact-stats">
              {Object.entries(data.entity_types).map(([name, count]) => (
                <div key={name}>
                  <dt>{entityTypeLabel(name)}</dt>
                  <dd>{formatNumber(count)}</dd>
                </div>
              ))}
              {Object.entries(data.roles).map(([name, count]) => (
                <div key={name}>
                  <dt>Vai trò: {roleLabel(name)}</dt>
                  <dd>{formatNumber(count)}</dd>
                </div>
              ))}
            </dl>
          </article>

          <article
            className={
              data.data_status.analytics.status === "ready"
                ? "panel analytics-ready-panel"
                : "panel placeholder-panel"
            }
          >
            <div className="panel-heading">
              <div>
                <h2>
                  {data.data_status.analytics.status === "ready"
                    ? "Phân tích mạng"
                    : "Phân tích mạng · Chưa tính"}
                </h2>
              </div>
              <button
                type="button"
                className="primary-button analytics-button"
                onClick={handleRunAnalytics}
                disabled={runningAnalytics}
              >
                <ArrowClockwise size={16} weight="bold" />
                {runningAnalytics ? "Đang tính..." : "Tính lại chỉ số"}
              </button>
            </div>
            {error && <p role="alert" className="analytics-run-error">{error}</p>}
            {runMessage && <p className="analytics-run-message">{runMessage}</p>}
            {data.data_status.analytics.status === "ready" ? (
              <dl className="compact-stats">
                <div>
                  <dt>Cộng đồng</dt>
                  <dd>{data.data_status.analytics.community_count}</dd>
                </div>
                <div>
                  <dt>Độ phân cụm</dt>
                  <dd>{data.data_status.analytics.modularity.toFixed(4)}</dd>
                </div>
                <div>
                  <dt>Đường đi trung bình</dt>
                  <dd>{Number(data.data_status.analytics.small_world.average_shortest_path ?? 0).toFixed(3)}</dd>
                </div>
                <div>
                  <dt>Đường kính</dt>
                  <dd>{Number(data.data_status.analytics.small_world.diameter ?? 0)}</dd>
                </div>
                <div>
                  <dt>Hệ số kết cụm</dt>
                  <dd>{Number(data.data_status.analytics.small_world.clustering_coefficient ?? 0).toFixed(4)}</dd>
                </div>
                <div>
                  <dt>
                    Đối chứng bảo toàn degree
                    {Number(data.data_status.analytics.small_world.baseline_samples ?? 1) > 1
                      ? ` · ${Number(data.data_status.analytics.small_world.baseline_samples)} mạng`
                      : ""}
                  </dt>
                  <dd className="baseline-metrics">
                    <span>L</span><span>= {Number(data.data_status.analytics.small_world.baseline_average_shortest_path ?? 0).toFixed(3)}</span>
                    <span>C</span><span>= {Number(data.data_status.analytics.small_world.baseline_clustering_coefficient ?? 0).toFixed(4)}</span>
                  </dd>
                </div>
                <div>
                  <dt>Chỉ số small-world σ</dt>
                  <dd>{Number(data.data_status.analytics.small_world.small_world_sigma ?? 0).toFixed(2)}</dd>
                </div>
                {Number(data.data_status.analytics.small_world.baseline_samples ?? 1) > 1 && (
                  <div>
                    <dt>Độ ổn định σ (trung bình ± SD)</dt>
                    <dd>
                      {Number(data.data_status.analytics.small_world.small_world_sigma_mean ?? 0).toFixed(2)}
                      {" ± "}
                      {Number(data.data_status.analytics.small_world.small_world_sigma_sd ?? 0).toFixed(2)}
                    </dd>
                  </div>
                )}
                <div>
                  <dt>Kết luận</dt>
                  <dd>{data.data_status.analytics.small_world.is_small_world ? "Có đặc tính small-world" : "Chưa đủ bằng chứng"}</dd>
                </div>
              </dl>
            ) : (
              <div className="planned-list">
                {data.data_status.analytics.planned_metrics.map((metric) => (
                  <span key={metric}>{metric === "degree_centrality" ? "Mức độ kết nối" : metric === "pagerank" ? "PageRank" : metric === "core_number" ? "Bậc lõi" : "Cộng đồng"}</span>
                ))}
              </div>
            )}
          </article>
        </div>
      </section>
    </div>
  );
}
