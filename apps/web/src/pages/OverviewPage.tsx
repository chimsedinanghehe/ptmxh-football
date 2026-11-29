import {
  CheckCircle,
  Database,
  Graph,
  LinkSimple,
  ShieldCheck,
} from "@phosphor-icons/react";
import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { ErrorBlock, LoadingBlock } from "../components/States";
import type { OverviewResponse } from "../types";

const formatNumber = (value: number) => new Intl.NumberFormat("vi-VN").format(value);

export function OverviewPage() {
  const [data, setData] = useState<OverviewResponse | null>(null);
  const [error, setError] = useState("");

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

  const relations = useMemo(
    () =>
      Object.entries(data?.relation_types ?? {}).sort((left, right) => right[1] - left[1]),
    [data],
  );
  const maxRelation = relations[0]?.[1] ?? 1;

  if (error) return <ErrorBlock message={error} />;
  if (!data) return <LoadingBlock label="Đang đọc snapshot accepted graph" />;

  return (
    <div className="page-stack">
      <header className="page-header">
        <div>
          <span className="eyebrow">Tổng quan dữ liệu</span>
          <h1>Mạng quan hệ bóng đá đã kiểm định</h1>
          <p>Số liệu dưới đây được đọc trực tiếp từ snapshot Parquet đang phục vụ API.</p>
        </div>
        <div className="snapshot-chip">
          <CheckCircle size={17} weight="fill" /> Snapshot {data.data_status.snapshot_id}
        </div>
      </header>

      <section className="metric-grid" aria-label="Chỉ số snapshot">
        <article className="metric-card">
          <Database size={20} />
          <span>Accepted nodes</span>
          <strong>{formatNumber(data.nodes)}</strong>
        </article>
        <article className="metric-card">
          <LinkSimple size={20} />
          <span>Accepted edges</span>
          <strong>{formatNumber(data.edges)}</strong>
        </article>
        <article className="metric-card">
          <ShieldCheck size={20} />
          <span>Evidence được dùng</span>
          <strong>{formatNumber(data.evidence)}</strong>
        </article>
        <article className="metric-card">
          <Graph size={20} />
          <span>Node tham gia graph</span>
          <strong>{formatNumber(data.participating_nodes)}</strong>
        </article>
      </section>

      <section className="overview-grid">
        <article className="panel relation-panel">
          <div className="panel-heading">
            <div>
              <span className="section-kicker">Relation coverage</span>
              <h2>Phân bố quan hệ</h2>
            </div>
            <span>{relations.length} loại</span>
          </div>
          <div className="relation-bars">
            {relations.map(([name, count]) => (
              <div className="relation-row" key={name}>
                <div>
                  <span>{name.replaceAll("_", " ")}</span>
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
                <span className="section-kicker">Entity mix</span>
                <h2>Thực thể và vai trò</h2>
              </div>
            </div>
            <dl className="compact-stats">
              {Object.entries(data.entity_types).map(([name, count]) => (
                <div key={name}>
                  <dt>{name}</dt>
                  <dd>{formatNumber(count)}</dd>
                </div>
              ))}
              {Object.entries(data.roles).map(([name, count]) => (
                <div key={name}>
                  <dt>Role: {name}</dt>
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
            <span className="section-kicker">Analytics cache</span>
            <h2>
              {data.data_status.analytics.status === "ready"
                ? "Batch analytics sẵn sàng"
                : "Chưa có batch analytics"}
            </h2>
            <p>{data.data_status.analytics.message}</p>
            {data.data_status.analytics.status === "ready" ? (
              <dl className="compact-stats">
                <div>
                  <dt>Communities</dt>
                  <dd>{data.data_status.analytics.community_count}</dd>
                </div>
                <div>
                  <dt>Modularity</dt>
                  <dd>{data.data_status.analytics.modularity.toFixed(4)}</dd>
                </div>
                <div>
                  <dt>Avg. shortest path</dt>
                  <dd>{Number(data.data_status.analytics.small_world.average_shortest_path ?? 0).toFixed(3)}</dd>
                </div>
                <div>
                  <dt>Diameter</dt>
                  <dd>{Number(data.data_status.analytics.small_world.diameter ?? 0)}</dd>
                </div>
                <div>
                  <dt>Clustering</dt>
                  <dd>{Number(data.data_status.analytics.small_world.clustering_coefficient ?? 0).toFixed(4)}</dd>
                </div>
                <div>
                  <dt>Small-world σ</dt>
                  <dd>{Number(data.data_status.analytics.small_world.small_world_sigma ?? 0).toFixed(2)}</dd>
                </div>
                <div>
                  <dt>Kết luận</dt>
                  <dd>{data.data_status.analytics.small_world.is_small_world ? "Small-world" : "Chưa đủ bằng chứng"}</dd>
                </div>
              </dl>
            ) : (
              <div className="planned-list">
                {data.data_status.analytics.planned_metrics.map((metric) => (
                  <span key={metric}>{metric.replaceAll("_", " ")}</span>
                ))}
              </div>
            )}
          </article>
        </div>
      </section>
    </div>
  );
}
