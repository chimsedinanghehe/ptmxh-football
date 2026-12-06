import { CirclesThreePlus, Crown, Graph, UsersThree } from "@phosphor-icons/react";
import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { GraphCanvas } from "../components/GraphCanvas";
import { ErrorBlock, LoadingBlock } from "../components/States";
import type { CommunitiesResponse, CommunityGraphResponse } from "../types";

export function CommunityExplorerPage() {
  const [catalog, setCatalog] = useState<CommunitiesResponse | null>(null);
  const [selectedId, setSelectedId] = useState("");
  const [graph, setGraph] = useState<CommunityGraphResponse | null>(null);
  const [nucleusOnly, setNucleusOnly] = useState(false);
  const [selectedNodeId, setSelectedNodeId] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    api.communities(controller.signal)
      .then((response) => {
        setCatalog(response);
        setSelectedId(response.communities[0]?.community_id ?? "");
      })
      .catch((cause: unknown) => {
        if (cause instanceof DOMException && cause.name === "AbortError") return;
        setError(cause instanceof Error ? cause.message : "Không thể tải cộng đồng");
      })
      .finally(() => setLoading(false));
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!selectedId) return;
    const controller = new AbortController();
    setLoading(true);
    setError("");
    setSelectedNodeId("");
    api.communityGraph(selectedId, nucleusOnly, controller.signal)
      .then(setGraph)
      .catch((cause: unknown) => {
        if (cause instanceof DOMException && cause.name === "AbortError") return;
        setError(cause instanceof Error ? cause.message : "Không thể dựng đồ thị cộng đồng");
      })
      .finally(() => setLoading(false));
    return () => controller.abort();
  }, [selectedId, nucleusOnly]);

  const summary = useMemo(
    () => catalog?.communities.find((item) => item.community_id === selectedId) ?? null,
    [catalog, selectedId],
  );
  const selectedNode = graph?.nodes.find((node) => node.data.entity_id === selectedNodeId);

  return (
    <div className="page-stack community-page">
      <header className="page-header explorer-header">
        <div>
          <span className="eyebrow">Community Explorer</span>
          <h1>Cộng đồng và hạt nhân mạng</h1>
          <p>Phân cụm Leiden và k-core cục bộ trên từng đồ thị cộng đồng.</p>
        </div>
        <label className="community-select">
          <span>Chọn cộng đồng</span>
          <select value={selectedId} onChange={(event) => setSelectedId(event.target.value)}>
            {catalog?.communities.map((community) => (
              <option key={community.community_id} value={community.community_id}>
                {community.community_id.replace("community:", "Cộng đồng #")} · {community.node_count} node
              </option>
            ))}
          </select>
        </label>
      </header>

      {error && <ErrorBlock message={error} />}
      {loading && !graph && <LoadingBlock label="Đang phân tích cộng đồng" />}

      {catalog && summary && graph && (
        <>
          <section className="community-metrics">
            <article><UsersThree size={21} /><span>Quy mô</span><strong>{summary.node_count}</strong><small>{summary.edge_count} cạnh nội bộ</small></article>
            <article><Graph size={21} /><span>Mật độ</span><strong>{summary.density.toFixed(4)}</strong><small>Modularity {catalog.modularity.toFixed(4)}</small></article>
            <article><Crown size={21} /><span>Max k-core</span><strong>{summary.max_core_number}</strong><small>Hạt nhân cộng đồng</small></article>
            <article><CirclesThreePlus size={21} /><span>Node hạt nhân</span><strong>{summary.nucleus_size}</strong><small>Trong {summary.node_count} node</small></article>
          </section>

          <section className="community-layout">
            <article className="panel graph-panel">
              <div className="panel-heading community-heading">
                <div>
                  <span className="section-kicker">Đồ thị con cảm sinh</span>
                  <h2>{selectedId.replace("community:", "Cộng đồng #")}</h2>
                </div>
                <label className="nucleus-toggle">
                  <input
                    type="checkbox"
                    checked={nucleusOnly}
                    onChange={(event) => setNucleusOnly(event.target.checked)}
                  />
                  Chỉ hiện hạt nhân
                </label>
              </div>
              <div className="community-legend">
                <span><i className="legend-person" />Cầu thủ/HLV</span>
                <span><i className="legend-club" />CLB</span>
                <span><i className="legend-core" />Max k-core</span>
              </div>
              {loading && <div className="graph-loading">Đang cập nhật graph...</div>}
              <GraphCanvas graph={graph} onNodeSelect={setSelectedNodeId} />
            </article>

            <aside className="detail-column community-detail">
              <article className="panel detail-card">
                <span className="section-kicker">Giải thích</span>
                <h3>Hạt nhân là gì?</h3>
                <p>Node màu vàng thuộc k-core cao nhất của riêng cộng đồng này. Mỗi node trong k-core có ít nhất k liên kết với các node khác trong cùng vùng lõi.</p>
              </article>
              <article className="panel detail-card">
                <span className="section-kicker">Node nổi bật</span>
                <div className="community-top-list">
                  {summary.top_nodes.map((node) => <button type="button" key={node.entity_id} onClick={() => setSelectedNodeId(node.entity_id)}>{node.name}<small>{node.entity_type}</small></button>)}
                </div>
              </article>
              {selectedNode && (
                <article className="panel detail-card selected-community-node">
                  <span className="section-kicker">Node đang chọn</span>
                  <h3>{selectedNode.data.name}</h3>
                  <dl>
                    <div><dt>Local core</dt><dd>{selectedNode.community_core_number}</dd></div>
                    <div><dt>Global core</dt><dd>{selectedNode.global_core_number}</dd></div>
                    <div><dt>PageRank</dt><dd>{selectedNode.pagerank.toPrecision(4)}</dd></div>
                    <div><dt>Vai trò</dt><dd>{selectedNode.is_nucleus ? "Hạt nhân" : "Ngoại vi"}</dd></div>
                  </dl>
                </article>
              )}
            </aside>
          </section>
        </>
      )}
    </div>
  );
}
