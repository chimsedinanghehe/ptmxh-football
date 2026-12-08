import { ArrowLeft, ArrowRight, CirclesThreePlus, Diamond, MagnifyingGlass } from "@phosphor-icons/react";
import { useEffect, useMemo, useRef, useState, type RefObject } from "react";
import { api } from "../api";
import { GraphCanvas } from "../components/GraphCanvas";
import { EmptyBlock, ErrorBlock, LoadingBlock } from "../components/States";
import { entityTypeLabel, roleLabel } from "../displayLabels";
import type { CommunitiesResponse, CommunityGraphResponse, CommunitySummary, EntitySummary } from "../types";
import "./CommunityExplorerPage.css";

const number = new Intl.NumberFormat("vi-VN");
const decimal = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 4 });
const PREVIEW_LIMIT = 100;
const EXPANDED_LIMIT = 300;
const GRAPH_CACHE_SIZE = 8;
const communityLabel = (id: string) => id.replace(/^community:/, "Cộng đồng #");
const searchText = (value: string) => value
  .normalize("NFD")
  .replace(/\p{M}/gu, "")
  .toLowerCase()
  .replace(/đ/g, "d");

type LoadResult<T> = { data: T; error?: never } | { data?: never; error: string };

function entityRole(entity: EntitySummary) {
  const role = entity.roles[0];
  return role ? roleLabel(role) : entityTypeLabel(entity.entity_type);
}

export function CommunityExplorerPage() {
  const [catalogResult, setCatalogResult] = useState<LoadResult<CommunitiesResponse> | null>(null);
  const [catalogRetry, setCatalogRetry] = useState(0);
  const [selectedId, setSelectedId] = useState("");
  const [query, setQuery] = useState("");
  const [nucleusOnly, setNucleusOnly] = useState(false);
  const graphCache = useRef(new Map<string, CommunityGraphResponse>());

  useEffect(() => {
    const controller = new AbortController();
    api.communities(controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setCatalogResult({ data });
      })
      .catch((cause: unknown) => {
        if (controller.signal.aborted) return;
        setCatalogResult({ error: cause instanceof Error ? cause.message : "Không thể tải cộng đồng." });
      });
    return () => controller.abort();
  }, [catalogRetry]);

  const catalog = catalogResult?.data;
  const searchIndex = useMemo(() => catalog?.communities.map((community) => ({
    community,
    text: searchText([
      community.community_id,
      communityLabel(community.community_id),
      ...community.top_nodes.flatMap((node) => [node.name, ...node.aliases]),
    ].join(" ")),
  })) ?? [], [catalog]);
  const terms = searchText(query.trim()).split(/\s+/).filter(Boolean);
  const visibleCommunities = searchIndex.filter((item) => terms.every((term) => item.text.includes(term)));
  const summary = catalog?.communities.find((item) => item.community_id === selectedId) ?? catalog?.communities[0];

  return (
    <div className="page-stack community-page">
      <header className="page-header">
        <div>
          <h1>Khám phá cộng đồng</h1>
          <p>Tìm các nhóm cầu thủ, CLB và xem những liên kết tạo nên hạt nhân của mỗi nhóm.</p>
        </div>
      </header>

      {!catalogResult && <LoadingBlock label="Đang tải danh sách cộng đồng" />}
      {catalogResult?.error && (
        <div className="community-feedback">
          <ErrorBlock message={catalogResult.error} />
          <button type="button" className="community-button" onClick={() => {
            setCatalogResult(null);
            setCatalogRetry((attempt) => attempt + 1);
          }}>Tải lại danh sách</button>
        </div>
      )}
      {catalog && !summary && (
        <EmptyBlock title="Chưa có cộng đồng" message="Dữ liệu hiện tại chưa có kết quả phân cụm." />
      )}

      {catalog && summary && (
        <div className="community-layout">
          <aside className="panel community-catalog" aria-labelledby="community-catalog-title">
            <div className="community-catalog-heading">
              <div className="community-title-row">
                <h2 id="community-catalog-title">Danh sách nhóm</h2>
                <span title="Tổng số cộng đồng">{number.format(catalog.count)}</span>
              </div>
              <label className="community-search">
                <MagnifyingGlass size={17} aria-hidden="true" />
                <input
                  type="search"
                  aria-label="Tìm theo mã nhóm hoặc tên thực thể nổi bật"
                  placeholder="Mã nhóm hoặc tên"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                />
              </label>
            </div>

            {visibleCommunities.length > 0 ? (
              <ul className="community-list" aria-label="Các cộng đồng" tabIndex={0}>
                {visibleCommunities.map(({ community }) => {
                  const active = community.community_id === summary.community_id;
                  return (
                    <li key={community.community_id}>
                      <button
                        type="button"
                        aria-current={active || undefined}
                        onClick={() => setSelectedId(community.community_id)}
                      >
                        <span className="community-row-heading">
                          <strong>{communityLabel(community.community_id)}</strong>
                          {active && <ArrowRight size={15} aria-hidden="true" />}
                        </span>
                        {community.top_nodes[0] && <span className="community-row-name">{community.top_nodes[0].name}</span>}
                        <span className="community-row-counts">
                          {number.format(community.node_count)} thực thể · {number.format(community.edge_count)} liên kết
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <div className="community-search-empty" role="status">
                Không tìm thấy nhóm phù hợp.
                <button type="button" className="community-button" onClick={() => setQuery("")}>Xóa tìm kiếm</button>
              </div>
            )}
            <div className="community-catalog-footer">
              <span>Modularity toàn mạng</span>
              <strong>{decimal.format(catalog.modularity)}</strong>
            </div>
          </aside>

          <CommunityWorkspace
            key={summary.community_id}
            summary={summary}
            nucleusOnly={nucleusOnly}
            onModeChange={setNucleusOnly}
            graphCache={graphCache}
          />
        </div>
      )}
    </div>
  );
}

function CommunityWorkspace({
  summary, nucleusOnly, onModeChange, graphCache,
}: {
  summary: CommunitySummary;
  nucleusOnly: boolean;
  onModeChange: (nucleusOnly: boolean) => void;
  graphCache: RefObject<Map<string, CommunityGraphResponse>>;
}) {
  const [graphLoad, setGraphLoad] = useState<{
    key: string;
    result: LoadResult<CommunityGraphResponse>;
  } | null>(null);
  const [graphRetry, setGraphRetry] = useState(0);
  const [expanded, setExpanded] = useState(false);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const communityId = summary.community_id;
  const limit = nucleusOnly || expanded ? EXPANDED_LIMIT : PREVIEW_LIMIT;
  const requestKey = `${communityId}:${nucleusOnly}:${limit}`;

  useEffect(() => {
    const cache = graphCache.current;
    const cached = cache.get(requestKey);
    if (cached) {
      cache.delete(requestKey);
      cache.set(requestKey, cached);
      setGraphLoad({ key: requestKey, result: { data: cached } });
      return;
    }

    const controller = new AbortController();
    api.communityGraph(communityId, nucleusOnly, controller.signal, limit)
      .then((data) => {
        if (controller.signal.aborted) return;
        cache.set(requestKey, data);
        if (cache.size > GRAPH_CACHE_SIZE) {
          const oldestKey = cache.keys().next().value;
          if (oldestKey !== undefined) cache.delete(oldestKey);
        }
        setGraphLoad({ key: requestKey, result: { data } });
      })
      .catch((cause: unknown) => {
        if (controller.signal.aborted) return;
        const error = cause instanceof Error ? cause.message : "Không thể tải đồ thị.";
        setGraphLoad({ key: requestKey, result: { error } });
      });
    return () => controller.abort();
  }, [communityId, nucleusOnly, limit, requestKey, graphCache, graphRetry]);

  const graphResult = graphLoad?.key === requestKey ? graphLoad.result : undefined;
  const graph = graphResult?.data;
  const selectedNode = graph?.nodes.find((node) => node.data.entity_id === selectedNodeId);
  const changeMode = (nextNucleusOnly: boolean) => {
    if (nextNucleusOnly === nucleusOnly) return;
    setGraphLoad(null);
    setSelectedNodeId(null);
    onModeChange(nextNucleusOnly);
  };
  const changeGraphLimit = () => {
    setGraphLoad(null);
    setExpanded((current) => !current);
  };

  return (
    <>
      <section className="panel graph-panel community-graph" aria-labelledby="community-graph-title">
        <div className="community-graph-heading">
          <div>
            <p>Đồ thị quan hệ</p>
            <h2 id="community-graph-title">{communityLabel(communityId)}</h2>
          </div>
          <div className="segmented-control community-mode" role="group" aria-label="Phạm vi đồ thị">
            <button type="button" className={nucleusOnly ? "" : "active"} aria-pressed={!nucleusOnly} onClick={() => changeMode(false)}>
              <CirclesThreePlus size={16} aria-hidden="true" /> Toàn nhóm
            </button>
            <button type="button" className={nucleusOnly ? "active" : ""} aria-pressed={nucleusOnly} onClick={() => changeMode(true)}>
              <Diamond size={15} aria-hidden="true" /> Chỉ hạt nhân
            </button>
          </div>
        </div>

        <div className="community-graph-content" aria-busy={!graphResult}>
          {!graphResult && <LoadingBlock label="Đang tải đồ thị cộng đồng" />}
          {graphResult?.error && (
            <div className="community-feedback">
              <ErrorBlock message={graphResult.error} />
              <button type="button" className="community-button" onClick={() => {
                setGraphLoad(null);
                setGraphRetry((attempt) => attempt + 1);
              }}>Tải lại đồ thị</button>
            </div>
          )}
          {graph && (graph.nodes.length > 0 ? (
            <GraphCanvas
              graph={graph}
              onNodeSelect={setSelectedNodeId}
              selectedNodeId={selectedNode?.data.entity_id ?? null}
              footerAction={!nucleusOnly && (expanded || graph.truncated) && (
                <button type="button" className="community-button" onClick={changeGraphLimit}>
                  {expanded ? "Thu gọn đồ thị" : "Xem thêm thực thể"}
                </button>
              )}
            />
          ) : (
            <EmptyBlock title="Chưa có thực thể để hiển thị" message="Phạm vi đang chọn không có dữ liệu đồ thị." />
          ))}
        </div>
      </section>

      <aside className="panel community-inspector" aria-labelledby="community-inspector-title">
        <div className="community-inspector-section" aria-live="polite">
          {selectedNode ? (
            <>
              <button type="button" className="community-back" onClick={() => setSelectedNodeId(null)}>
                <ArrowLeft size={15} aria-hidden="true" /> Về thông tin nhóm
              </button>
              <h2 id="community-inspector-title">{selectedNode.data.name}</h2>
              <p className="community-entity-role">{entityRole(selectedNode.data)}</p>
              {selectedNode.is_nucleus && (
                <span className="community-core-label"><Diamond size={14} weight="fill" aria-hidden="true" /> Thuộc hạt nhân</span>
              )}
              <dl className="compact-stats community-node-stats">
                <div><dt>Core trong nhóm</dt><dd>{number.format(selectedNode.community_core_number)}</dd></div>
                <div><dt>Core toàn mạng</dt><dd>{number.format(selectedNode.global_core_number)}</dd></div>
                <div><dt>PageRank</dt><dd>{selectedNode.pagerank.toPrecision(4)}</dd></div>
              </dl>
            </>
          ) : (
            <>
              <h2 id="community-inspector-title">Thông tin nhóm</h2>
              <dl className="community-metrics">
                <div><dt>Thực thể</dt><dd>{number.format(summary.node_count)}</dd></div>
                <div><dt>Liên kết</dt><dd>{number.format(summary.edge_count)}</dd></div>
                <div><dt>Mật độ</dt><dd>{decimal.format(summary.density)}</dd></div>
                <div><dt>k-core cao nhất</dt><dd>{number.format(summary.max_core_number)}</dd></div>
              </dl>
              <div className="community-core-note">
                <span className="community-core-label">
                  <Diamond size={15} weight="fill" aria-hidden="true" /> {number.format(summary.nucleus_size)} thực thể hạt nhân
                </span>
                <p>Mỗi thực thể trong hạt nhân kết nối với ít nhất {number.format(summary.max_core_number)} thực thể khác trong cùng hạt nhân.</p>
              </div>
            </>
          )}
        </div>

        {summary.top_nodes.length > 0 && (
          <div className="community-inspector-section community-featured">
            <h3>Thực thể nổi bật</h3>
            <ul>
              {summary.top_nodes.map((node) => {
                const onGraph = graph?.nodes.some((item) => item.data.entity_id === node.entity_id);
                return (
                  <li key={node.entity_id}>
                    <button
                      type="button"
                      disabled={!onGraph}
                      aria-pressed={selectedNodeId === node.entity_id}
                      onClick={() => setSelectedNodeId(node.entity_id)}
                    >
                      <span>
                        <strong>{node.name}</strong>
                        <small>{graph && !onGraph ? "Ngoài phạm vi hiển thị" : entityRole(node)}</small>
                      </span>
                      <ArrowRight size={14} aria-hidden="true" />
                    </button>
                  </li>
                );
              })}
            </ul>
          </div>
        )}
      </aside>
    </>
  );
}
