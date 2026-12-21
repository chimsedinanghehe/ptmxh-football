import { ArrowLeft, ArrowRight, CaretRight, ChartBar, CirclesThreePlus, Diamond, Globe, Graph, MagnifyingGlass, UsersThree } from "@phosphor-icons/react";
import { useEffect, useMemo, useRef, useState, type RefObject } from "react";
import { api } from "../api";
import { CommunityCoreView } from "../components/CommunityCore";
import { CommunityFocusView, NetworkFlowView, type OpenTarget } from "../components/CommunityInsights";
import { FlowDetailView } from "../components/FlowDetail";
import { GraphCanvas } from "../components/GraphCanvas";
import { EmptyBlock, ErrorBlock, LoadingBlock } from "../components/States";
import { entityTypeLabel, roleLabel } from "../displayLabels";
import { buildFlowNetwork } from "../lib/communityFlows";
import type { CommunitiesResponse, CommunityFlowsResponse, CommunityGraphResponse, CommunitySummary, EntitySummary } from "../types";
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
type PageData = { catalog: CommunitiesResponse; flows: CommunityFlowsResponse };

/** Where the reader is: the whole network, one community, or one flow between two communities. */
type View =
  | { level: "network" }
  | { level: "community"; id: string; tab: "insight" | "core" | "graph" }
  | { level: "flow"; source: string; target: string; via: string | null; player: EntitySummary | null };

function entityRole(entity: EntitySummary) {
  const role = entity.roles[0];
  return role ? roleLabel(role) : entityTypeLabel(entity.entity_type);
}

export function CommunityExplorerPage() {
  const [result, setResult] = useState<LoadResult<PageData> | null>(null);
  const [retry, setRetry] = useState(0);
  const [view, setView] = useState<View>({ level: "network" });
  const [query, setQuery] = useState("");
  const [nucleusOnly, setNucleusOnly] = useState(false);
  const graphCache = useRef(new Map<string, CommunityGraphResponse>());

  useEffect(() => {
    const controller = new AbortController();
    Promise.all([api.communities(controller.signal), api.communityFlows(controller.signal)])
      .then(([catalog, flows]) => {
        if (controller.signal.aborted) return;
        if (catalog.snapshot_id !== flows.snapshot_id) {
          setResult({ error: "Danh sách nhóm và bảng luồng thuộc hai snapshot khác nhau. Hãy tải lại trang." });
          return;
        }
        setResult({ data: { catalog, flows } });
      })
      .catch((cause: unknown) => {
        if (controller.signal.aborted) return;
        setResult({ error: cause instanceof Error ? cause.message : "Không thể tải cộng đồng." });
      });
    return () => controller.abort();
  }, [retry]);

  const catalog = result?.data?.catalog;
  const flows = result?.data?.flows;
  const network = useMemo(() => (catalog && flows ? buildFlowNetwork(catalog.communities, flows) : null), [catalog, flows]);
  const mainCommunities = useMemo(() => catalog?.communities.filter((item) => item.is_main) ?? [], [catalog]);
  const searchIndex = useMemo(() => mainCommunities.map((community) => ({
    community,
    text: searchText([
      community.community_id,
      community.label,
      community.description,
      communityLabel(community.community_id),
      ...community.top_nodes.flatMap((node) => [node.name, ...node.aliases]),
    ].join(" ")),
  })), [mainCommunities]);
  const terms = searchText(query.trim()).split(/\s+/).filter(Boolean);
  const visibleCommunities = searchIndex.filter((item) => terms.every((term) => item.text.includes(term)));
  const byId = (id: string | null) => catalog?.communities.find((item) => item.community_id === id);
  const activeId = view.level === "community" ? view.id : view.level === "flow" ? view.via : null;
  const go = (next: View) => {
    setView(next);
    window.scrollTo({ top: 0, behavior: "smooth" });
  };
  const open: OpenTarget = (target) => {
    if (target.kind === "community") go({ level: "community", id: target.id, tab: "insight" });
    else go({ level: "flow", source: target.source, target: target.target, via: activeId, player: null });
  };

  const summary = view.level === "community" ? byId(view.id) : undefined;
  const flowSource = view.level === "flow" ? byId(view.source) : undefined;
  const flowTarget = view.level === "flow" ? byId(view.target) : undefined;
  const via = view.level === "flow" ? byId(view.via) : undefined;

  return (
    <div className="page-stack community-page">
      <header className="page-header">
        <div>
          <h1>Cộng đồng và insight</h1>
          <p>Mạng bóng đá tự chia thành những nhóm nào, cầu thủ chảy giữa các nhóm theo hướng nào, và ai tạo nên những dòng chảy đó.</p>
        </div>
      </header>

      {!result && <LoadingBlock label="Đang tải cộng đồng và luồng di chuyển" />}
      {result?.error && (
        <div className="community-feedback">
          <ErrorBlock message={result.error} />
          <button type="button" className="community-button" onClick={() => {
            setResult(null);
            setRetry((attempt) => attempt + 1);
          }}>Tải lại</button>
        </div>
      )}
      {catalog && mainCommunities.length === 0 && (
        <EmptyBlock title="Chưa có cộng đồng" message="Dữ liệu hiện tại chưa có kết quả phân cụm." />
      )}

      {catalog && flows && network && mainCommunities.length > 0 && (
        <div className="community-layout">
          <aside className="panel community-catalog" aria-labelledby="community-catalog-title">
            <div className="community-catalog-heading">
              <div className="community-title-row">
                <h2 id="community-catalog-title">Nhóm chính</h2>
                <span title="Số nhóm chính">{number.format(catalog.main_count)}</span>
              </div>
              <label className="community-search">
                <MagnifyingGlass size={17} aria-hidden="true" />
                <input
                  type="search"
                  aria-label="Tìm theo tên CLB, quốc tịch hoặc mã nhóm"
                  placeholder="CLB, quốc tịch, mã nhóm"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                />
              </label>
            </div>

            {visibleCommunities.length > 0 ? (
              <ul className="community-list" aria-label="Các cộng đồng" tabIndex={0}>
                {!query && (
                  <li>
                    <button type="button" aria-current={view.level === "network" || undefined} onClick={() => go({ level: "network" })}>
                      <span className="community-row-heading">
                        <strong><Globe size={14} aria-hidden="true" /> Toàn mạng</strong>
                        {view.level === "network" && <ArrowRight size={15} aria-hidden="true" />}
                      </span>
                      <span className="community-row-counts">Luồng cầu thủ giữa các nhóm</span>
                    </button>
                  </li>
                )}
                {visibleCommunities.map(({ community }) => {
                  const active = community.community_id === activeId;
                  return (
                    <li key={community.community_id}>
                      <button
                        type="button"
                        aria-current={active || undefined}
                        onClick={() => open({ kind: "community", id: community.community_id })}
                      >
                        <span className="community-row-heading">
                          <strong>{community.label}</strong>
                          {active && <ArrowRight size={15} aria-hidden="true" />}
                        </span>
                        <span className="community-row-name">{community.description}</span>
                        <span className="community-row-counts">
                          {communityLabel(community.community_id)} · {number.format(community.node_count)} thực thể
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
          </aside>

          <div className="community-main">
            <nav className="community-breadcrumb" aria-label="Vị trí">
              <button type="button" onClick={() => go({ level: "network" })} aria-current={view.level === "network" ? "page" : undefined}>Toàn mạng</button>
              {(summary ?? via) && (
                <>
                  <CaretRight size={12} aria-hidden="true" />
                  <button type="button" aria-current={view.level === "community" ? "page" : undefined}
                    onClick={() => open({ kind: "community", id: (summary ?? via)!.community_id })}>
                    {(summary ?? via)!.label}
                  </button>
                </>
              )}
              {view.level === "flow" && (
                <>
                  <CaretRight size={12} aria-hidden="true" />
                  <button type="button" aria-current={view.player ? undefined : "page"} onClick={() => setView({ ...view, player: null })}>
                    Luồng {flowSource?.label ?? view.source} → {flowTarget?.label ?? view.target}
                  </button>
                  {view.player && (
                    <>
                      <CaretRight size={12} aria-hidden="true" />
                      <span aria-current="page">{view.player.name}</span>
                    </>
                  )}
                </>
              )}
            </nav>

            {view.level === "network" && (
              <NetworkFlowView flows={flows} network={network} onOpen={open} />
            )}

            {view.level === "community" && summary && (
              <>
                <div className="community-main-heading">
                  <div>
                    <h2>{summary.label}</h2>
                    <p>{summary.description}</p>
                  </div>
                  <div className="segmented-control community-mode" role="tablist" aria-label="Chế độ xem">
                    <button type="button" role="tab" className={view.tab === "insight" ? "active" : ""} aria-selected={view.tab === "insight"} onClick={() => setView({ ...view, tab: "insight" })}>
                      <ChartBar size={16} aria-hidden="true" /> Luồng và insight
                    </button>
                    <button type="button" role="tab" className={view.tab === "core" ? "active" : ""} aria-selected={view.tab === "core"} onClick={() => setView({ ...view, tab: "core" })}>
                      <UsersThree size={16} aria-hidden="true" /> Bên trong nhóm
                    </button>
                    <button type="button" role="tab" className={view.tab === "graph" ? "active" : ""} aria-selected={view.tab === "graph"} onClick={() => setView({ ...view, tab: "graph" })}>
                      <Graph size={16} aria-hidden="true" /> Đồ thị KG gốc
                    </button>
                  </div>
                </div>
                {view.tab === "insight" ? (
                  <CommunityFocusView summary={summary} network={network} onOpen={open} />
                ) : view.tab === "core" ? (
                  <CommunityCoreView key={summary.community_id} summary={summary} />
                ) : (
                  <div className="community-graph-grid">
                    <CommunityWorkspace
                      key={summary.community_id}
                      summary={summary}
                      nucleusOnly={nucleusOnly}
                      onModeChange={setNucleusOnly}
                      graphCache={graphCache}
                    />
                  </div>
                )}
              </>
            )}

            {view.level === "flow" && (
              <>
                <div className="community-main-heading">
                  <div>
                    <p>Dòng dịch chuyển</p>
                    <h2>{flowSource?.label ?? view.source} → {flowTarget?.label ?? view.target}</h2>
                    <p>Những cầu thủ nào tạo nên luồng này, họ rời CLB nào và gia nhập CLB nào?</p>
                  </div>
                  <button type="button" className="community-button" onClick={() => open({ kind: "flow", source: view.target, target: view.source })}>
                    Xem chiều ngược lại
                  </button>
                </div>
                <FlowDetailView
                  source={view.source}
                  target={view.target}
                  player={view.player?.entity_id ?? null}
                  onPlayer={(player) => setView({ ...view, player })}
                  onOpen={open}
                />
              </>
            )}
          </div>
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
              onExpand={api.expand}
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
