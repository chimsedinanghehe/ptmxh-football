import {
  ArrowSquareOut,
  FadersHorizontal,
  LinkSimple,
  Network,
} from "@phosphor-icons/react";
import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { GraphCanvas } from "../components/GraphCanvas";
import { SearchBox } from "../components/SearchBox";
import {
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  MetricPlaceholder,
} from "../components/States";
import type {
  EdgeDetail,
  EntitySummary,
  GraphResponse,
  NodePortrait,
} from "../types";

export function NodeExplorerPage() {
  const [selected, setSelected] = useState<EntitySummary | null>(null);
  const [portrait, setPortrait] = useState<NodePortrait | null>(null);
  const [graph, setGraph] = useState<GraphResponse | null>(null);
  const [edgeDetail, setEdgeDetail] = useState<EdgeDetail | null>(null);
  const [hops, setHops] = useState(1);
  const [filters, setFilters] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const loadEntity = useCallback(async (entity: EntitySummary) => {
    setSelected(entity);
    setLoading(true);
    setError("");
    setEdgeDetail(null);
    setFilters([]);
    try {
      const [nextPortrait, nextGraph] = await Promise.all([
        api.portrait(entity.entity_id),
        api.graph(entity.entity_id, 1, []),
      ]);
      setPortrait(nextPortrait);
      setGraph(nextGraph);
      setHops(1);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Lỗi không xác định");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!selected || !portrait) return;
    const controller = new AbortController();
    setLoading(true);
    api
      .graph(selected.entity_id, hops, filters, controller.signal)
      .then(setGraph)
      .catch((cause: unknown) => {
        if (cause instanceof DOMException && cause.name === "AbortError") return;
        setError(cause instanceof Error ? cause.message : "Lỗi không xác định");
      })
      .finally(() => setLoading(false));
    return () => controller.abort();
  }, [filters, hops, portrait, selected]);

  const selectNodeFromGraph = useCallback(
    (entityId: string) => {
      const entity = graph?.nodes.find((item) => item.data.entity_id === entityId)?.data;
      if (entity && entity.entity_id !== selected?.entity_id) void loadEntity(entity);
    },
    [graph, loadEntity, selected],
  );

  const selectEdge = useCallback((edgeId: string) => {
    api.edge(edgeId).then(setEdgeDetail).catch(() => setEdgeDetail(null));
  }, []);

  return (
    <div className="page-stack">
      <header className="page-header explorer-header">
        <div>
          <span className="eyebrow">Node Explorer</span>
          <h1>Chân dung và mạng quan hệ</h1>
        </div>
        <div className="header-search">
          <SearchBox
            label="Tìm thực thể"
            selected={selected}
            onSelect={(entity) => void loadEntity(entity)}
            onClear={() => {
              setSelected(null);
              setPortrait(null);
              setGraph(null);
              setEdgeDetail(null);
            }}
          />
        </div>
      </header>

      {error && <ErrorBlock message={error} />}
      {!error && !selected && (
        <EmptyBlock
          title="Chọn một nhân vật hoặc câu lạc bộ"
          message="Chỉ accepted entities trong snapshot hiện tại xuất hiện trong tìm kiếm."
        />
      )}
      {!error && selected && loading && !portrait && (
        <LoadingBlock label="Đang dựng Node Portrait" />
      )}

      {portrait && selected && (
        <>
          <section className="profile-strip">
            <div className="profile-avatar" aria-hidden="true">
              {portrait.entity.name
                .split(" ")
                .slice(0, 2)
                .map((part) => part[0])
                .join("")}
            </div>
            <div className="profile-copy">
              <div className="profile-meta">
                <span>{portrait.entity.entity_type}</span>
                {portrait.entity.roles.map((role) => (
                  <span key={role}>{role}</span>
                ))}
              </div>
              <h2>{portrait.entity.name}</h2>
              <p>
                {portrait.description ??
                  "Mô tả chưa có trong schema nguồn. Thông tin bên dưới chỉ lấy từ graph."}
              </p>
            </div>
            {portrait.entity.wikipedia_url && (
              <a href={portrait.entity.wikipedia_url} target="_blank" rel="noreferrer">
                Nguồn Wikipedia <ArrowSquareOut size={16} />
              </a>
            )}
          </section>

          <section className="portrait-metrics">
            <article className="metric-card compact">
              <Network size={20} />
              <span>
                {portrait.analytics.status === "ready"
                  ? `Degree · centrality ${portrait.analytics.degree_centrality.toPrecision(4)}`
                  : "Direct connections"}
              </span>
              <strong>
                {portrait.analytics.status === "ready"
                  ? portrait.analytics.degree.toLocaleString("vi-VN")
                  : portrait.direct_connections.toLocaleString("vi-VN")}
              </strong>
            </article>
            {portrait.analytics.status === "ready" ? (
              <>
                <article className="metric-card compact analytics-metric">
                  <span>PageRank</span>
                  <strong>{portrait.analytics.pagerank.toPrecision(4)}</strong>
                </article>
                <article className="metric-card compact analytics-metric">
                  <span>Community</span>
                  <strong>{portrait.analytics.community_id.replace("community:", "#")}</strong>
                </article>
                <article className="metric-card compact analytics-metric">
                  <span>Core Number</span>
                  <strong>{portrait.analytics.core_number}</strong>
                </article>
              </>
            ) : (
              <>
                <MetricPlaceholder label="PageRank" />
                <MetricPlaceholder label="Community" />
                <MetricPlaceholder label="Core Number" />
              </>
            )}
          </section>

          <section className="explorer-layout">
            <article className="panel graph-panel">
              <div className="panel-heading graph-heading">
                <div>
                  <span className="section-kicker">Interactive graph</span>
                  <h2>Mạng lưới quan hệ</h2>
                </div>
                <div className="segmented-control" aria-label="Số hop">
                  {[1, 2].map((value) => (
                    <button
                      type="button"
                      className={hops === value ? "active" : ""}
                      key={value}
                      onClick={() => setHops(value)}
                    >
                      {value}-hop
                    </button>
                  ))}
                </div>
              </div>
              <div className="filter-row">
                <FadersHorizontal size={16} />
                {Object.keys(portrait.relation_distribution).map((relation) => {
                  const active = filters.includes(relation);
                  return (
                    <button
                      type="button"
                      className={active ? "filter-chip active" : "filter-chip"}
                      key={relation}
                      onClick={() =>
                        setFilters((current) =>
                          active
                            ? current.filter((item) => item !== relation)
                            : [...current, relation],
                        )
                      }
                    >
                      {relation.replaceAll("_", " ")}
                    </button>
                  );
                })}
                {filters.length > 0 && (
                  <button type="button" className="clear-filter" onClick={() => setFilters([])}>
                    Xóa lọc
                  </button>
                )}
              </div>
              {loading && graph ? <div className="graph-loading">Đang cập nhật graph...</div> : null}
              {graph && (
                <GraphCanvas
                  graph={graph}
                  onNodeSelect={selectNodeFromGraph}
                  onEdgeSelect={selectEdge}
                />
              )}
            </article>

            <aside className="detail-column">
              <article className="panel">
                <div className="panel-heading">
                  <div>
                    <span className="section-kicker">Relationship mix</span>
                    <h2>{portrait.edge_count} edge</h2>
                  </div>
                </div>
                <dl className="compact-stats">
                  {Object.entries(portrait.relation_distribution).map(([name, count]) => (
                    <div key={name}>
                      <dt>{name.replaceAll("_", " ")}</dt>
                      <dd>{count}</dd>
                    </div>
                  ))}
                </dl>
              </article>

              <article className="panel evidence-panel">
                <div className="panel-heading">
                  <div>
                    <span className="section-kicker">Edge evidence</span>
                    <h2>{edgeDetail ? edgeDetail.edge.relation_type : "Chọn một edge"}</h2>
                  </div>
                  <LinkSimple size={19} />
                </div>
                {!edgeDetail ? (
                  <p className="muted-copy">Click một đường nối để xem câu dẫn chứng và nguồn.</p>
                ) : (
                  <div className="evidence-list">
                    {edgeDetail.evidence.map((item) => (
                      <blockquote key={item.evidence_id}>
                        <p>{item.sentence}</p>
                        <a href={item.source_url} target="_blank" rel="noreferrer">
                          {item.section ?? "Wikipedia"} <ArrowSquareOut size={14} />
                        </a>
                      </blockquote>
                    ))}
                  </div>
                )}
              </article>
            </aside>
          </section>
        </>
      )}
    </div>
  );
}
