import {
  ArrowSquareOut,
  FadersHorizontal,
  LinkSimple,
  Network,
} from "@phosphor-icons/react";
import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { GraphCanvas } from "../components/GraphCanvas";
import { ProfileFacts } from "../components/ProfileFacts";
import { SearchBox } from "../components/SearchBox";
import { entityTypeLabel, relationLabel, roleLabel } from "../displayLabels";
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
  // `selected` is the graph's root (chosen in search) and its portrait fills the top of the page.
  // Clicking a node only changes `focusId`, whose details go in the side column: the area above the
  // graph must not change height on a click, or the graph would jump away from the pointer.
  const [selected, setSelected] = useState<EntitySummary | null>(null);
  const [portrait, setPortrait] = useState<NodePortrait | null>(null);
  const [focusId, setFocusId] = useState<string | null>(null);
  const [focusPortrait, setFocusPortrait] = useState<NodePortrait | null>(null);
  const [graph, setGraph] = useState<GraphResponse | null>(null);
  const [edgeDetail, setEdgeDetail] = useState<EdgeDetail | null>(null);
  const [filters, setFilters] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const loadEntity = useCallback((entity: EntitySummary) => {
    setSelected(entity);
    setFocusId(entity.entity_id);
    setPortrait(null);
    setGraph(null);
    setEdgeDetail(null);
    setFilters([]);
    setError("");
  }, []);

  useEffect(() => {
    if (!selected) return;
    const controller = new AbortController();
    api
      .portrait(selected.entity_id, controller.signal)
      .then(setPortrait)
      .catch((cause: unknown) => {
        if (cause instanceof DOMException && cause.name === "AbortError") return;
        setError(cause instanceof Error ? cause.message : "Lỗi không xác định");
      });
    return () => controller.abort();
  }, [selected]);

  useEffect(() => {
    if (!focusId || focusId === selected?.entity_id) return;
    const controller = new AbortController();
    api
      .portrait(focusId, controller.signal)
      .then(setFocusPortrait)
      .catch(() => undefined);
    return () => controller.abort();
  }, [focusId, selected]);

  useEffect(() => {
    if (!selected) return;
    const controller = new AbortController();
    setLoading(true);
    api
      .graph(selected.entity_id, filters, controller.signal)
      .then(setGraph)
      .catch((cause: unknown) => {
        if (cause instanceof DOMException && cause.name === "AbortError") return;
        setError(cause instanceof Error ? cause.message : "Lỗi không xác định");
      })
      .finally(() => setLoading(false));
    return () => controller.abort();
  }, [filters, selected]);

  const expandNode = useCallback(
    (entityId: string, knownIds: string[]) => api.expand(entityId, knownIds, filters),
    [filters],
  );

  const selectEdge = useCallback((edgeId: string) => {
    api.edge(edgeId).then(setEdgeDetail).catch(() => setEdgeDetail(null));
  }, []);

  const focusIsRoot = !focusId || focusId === selected?.entity_id;
  const focused = focusIsRoot
    ? portrait
    : focusPortrait?.entity.entity_id === focusId ? focusPortrait : null;

  return (
    <div className="page-stack">
      <header className="page-header explorer-header">
        <div>
          <h1>Khám phá thực thể</h1>
        </div>
        <div className="header-search">
          <SearchBox
            label="Tìm thực thể"
            selected={selected}
            onSelect={loadEntity}
            onClear={() => {
              setSelected(null);
              setFocusId(null);
              setPortrait(null);
              setFocusPortrait(null);
              setGraph(null);
              setEdgeDetail(null);
            }}
          />
        </div>
      </header>

      {error && <ErrorBlock message={error} />}
      {!error && !selected && (
        <EmptyBlock
          title="Tìm cầu thủ, huấn luyện viên hoặc câu lạc bộ"
          message="Chọn một kết quả để xem các mối quan hệ."
        />
      )}
      {!error && selected && !portrait && (
        <LoadingBlock label="Đang tải thông tin..." />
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
                <span>{entityTypeLabel(portrait.entity.entity_type)}</span>
                {portrait.entity.roles.map((role) => (
                  <span key={role}>{roleLabel(role)}</span>
                ))}
              </div>
              <h2>{portrait.entity.name}</h2>
              <p>
                {portrait.description ??
                  "Chưa có mô tả."}
              </p>
            </div>
            {portrait.entity.wikipedia_url && (
              <a href={portrait.entity.wikipedia_url} target="_blank" rel="noreferrer">
                Nguồn Wikipedia <ArrowSquareOut size={16} />
              </a>
            )}
          </section>

          {portrait.profile && <ProfileFacts profile={portrait.profile} />}

          <section className="portrait-metrics">
            <article className="metric-card compact">
              <Network size={20} />
              <span>
                Số kết nối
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
                  <span>Cộng đồng</span>
                  <strong>{portrait.analytics.community_id.replace("community:", "#")}</strong>
                </article>
                <article className="metric-card compact analytics-metric">
                  <span>Bậc lõi</span>
                  <strong>{portrait.analytics.core_number}</strong>
                </article>
              </>
            ) : (
              <>
                <MetricPlaceholder label="PageRank" />
                <MetricPlaceholder label="Cộng đồng" />
                <MetricPlaceholder label="Bậc lõi" />
              </>
            )}
          </section>

          <section className="explorer-layout">
            <article className="panel graph-panel">
              <div className="panel-heading graph-heading">
                <div>
                  <h2>Mạng quan hệ</h2>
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
                      {relationLabel(relation)}
                    </button>
                  );
                })}
                {filters.length > 0 && (
                  <button type="button" className="clear-filter" onClick={() => setFilters([])}>
                    Xóa lọc
                  </button>
                )}
              </div>
              {loading && graph ? <div className="graph-loading">Đang cập nhật đồ thị...</div> : null}
              {graph && (
                <GraphCanvas
                  graph={graph}
                  onNodeSelect={setFocusId}
                  onEdgeSelect={selectEdge}
                  onExpand={expandNode}
                />
              )}
            </article>

            <aside className="detail-column">
              <article className="panel focus-panel">
                {!focused ? (
                  <p className="muted-copy">Đang tải thông tin node...</p>
                ) : (
                  <>
                    <div className="panel-heading">
                      <div>
                        <span className="section-kicker">{focusIsRoot ? "Node gốc" : "Node đang chọn"}</span>
                        <h2>{focused.entity.name}</h2>
                      </div>
                      {focused.entity.wikipedia_url && (
                        <a href={focused.entity.wikipedia_url} target="_blank" rel="noreferrer" aria-label="Nguồn Wikipedia">
                          <ArrowSquareOut size={18} />
                        </a>
                      )}
                    </div>
                    <div className="profile-meta">
                      <span>{entityTypeLabel(focused.entity.entity_type)}</span>
                      {focused.entity.roles.map((role) => (
                        <span key={role}>{roleLabel(role)}</span>
                      ))}
                    </div>
                    <dl className="compact-stats">
                      <div>
                        <dt>Số kết nối</dt>
                        <dd>{focused.direct_connections.toLocaleString("vi-VN")}</dd>
                      </div>
                      {focused.analytics.status === "ready" && (
                        <div>
                          <dt>PageRank</dt>
                          <dd>{focused.analytics.pagerank.toPrecision(4)}</dd>
                        </div>
                      )}
                      {Object.entries(focused.relation_distribution).map(([name, count]) => (
                        <div key={name}>
                          <dt>{relationLabel(name)}</dt>
                          <dd>{count}</dd>
                        </div>
                      ))}
                    </dl>
                    {!focusIsRoot && (
                      <div className="focus-actions">
                        <button type="button" onClick={() => loadEntity(focused.entity)}>
                          Đặt làm trung tâm
                        </button>
                      </div>
                    )}
                  </>
                )}
              </article>

              <article className="panel evidence-panel">
                <div className="panel-heading">
                  <div>
                    <h2>{edgeDetail ? relationLabel(edgeDetail.edge.relation_type) : "Dẫn chứng"}</h2>
                  </div>
                  <LinkSimple size={19} />
                </div>
                {!edgeDetail ? (
                  <p className="muted-copy">Chọn đường nối để xem nguồn.</p>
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
