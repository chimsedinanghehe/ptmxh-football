import {
  ArrowRight,
  ArrowsLeftRight,
  LinkSimple,
  Path,
} from "@phosphor-icons/react";
import { useCallback, useMemo, useState } from "react";
import { api } from "../api";
import { GraphCanvas } from "../components/GraphCanvas";
import { SearchBox } from "../components/SearchBox";
import { EmptyBlock, ErrorBlock, LoadingBlock } from "../components/States";
import type {
  EdgeDetail,
  EntitySummary,
  GraphResponse,
  PathResult,
  PathsResponse,
} from "../types";

function pathToGraph(path: PathResult, sourceId: string): GraphResponse {
  return {
    center_id: sourceId,
    hops: path.hops,
    nodes: path.nodes.map((entity) => ({
      data: entity,
      is_center: entity.entity_id === sourceId,
    })),
    edges: path.edges,
    truncated: false,
  };
}

export function PathExplorerPage() {
  const [source, setSource] = useState<EntitySummary | null>(null);
  const [target, setTarget] = useState<EntitySummary | null>(null);
  const [maxHops, setMaxHops] = useState(3);
  const [direction, setDirection] = useState<"both" | "outgoing">("both");
  const [result, setResult] = useState<PathsResponse | null>(null);
  const [selectedPath, setSelectedPath] = useState(0);
  const [edgeDetail, setEdgeDetail] = useState<EdgeDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const activePath = result?.paths[selectedPath] ?? null;
  const graph = useMemo(
    () => (activePath && source ? pathToGraph(activePath, source.entity_id) : null),
    [activePath, source],
  );

  const findPaths = async () => {
    if (!source || !target) return;
    setLoading(true);
    setError("");
    setEdgeDetail(null);
    try {
      const response = await api.paths(
        source.entity_id,
        target.entity_id,
        maxHops,
        direction,
      );
      setResult(response);
      setSelectedPath(0);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Lỗi không xác định");
      setResult(null);
    } finally {
      setLoading(false);
    }
  };

  const selectEdge = useCallback((edgeId: string) => {
    api.edge(edgeId).then(setEdgeDetail).catch(() => setEdgeDetail(null));
  }, []);

  const resetResult = () => {
    setResult(null);
    setEdgeDetail(null);
    setError("");
  };

  return (
    <div className="page-stack">
      <header className="page-header">
        <div>
          <span className="eyebrow">Multi-hop Explorer</span>
          <h1>Tìm đường nối giữa hai thực thể</h1>
          <p>Khám phá tối đa 4 hop trên accepted graph, không suy diễn thêm quan hệ.</p>
        </div>
      </header>

      <section className="path-controls panel">
        <SearchBox
          label="Điểm bắt đầu"
          placeholder="Tìm cầu thủ, HLV hoặc CLB"
          selected={source}
          onSelect={(entity) => {
            setSource(entity);
            resetResult();
          }}
          onClear={() => {
            setSource(null);
            resetResult();
          }}
        />
        <div className="path-direction-mark" aria-hidden="true">
          <ArrowsLeftRight size={20} />
        </div>
        <SearchBox
          label="Điểm kết thúc"
          placeholder="Tìm thực thể đích"
          selected={target}
          onSelect={(entity) => {
            setTarget(entity);
            resetResult();
          }}
          onClear={() => {
            setTarget(null);
            resetResult();
          }}
        />
        <label className="select-control">
          Số hop tối đa
          <select value={maxHops} onChange={(event) => setMaxHops(Number(event.target.value))}>
            <option value={2}>2 hop</option>
            <option value={3}>3 hop</option>
            <option value={4}>4 hop</option>
          </select>
        </label>
        <label className="select-control">
          Chiều quan hệ
          <select
            value={direction}
            onChange={(event) => setDirection(event.target.value as "both" | "outgoing")}
          >
            <option value="both">Hai chiều</option>
            <option value="outgoing">Theo chiều edge</option>
          </select>
        </label>
        <button
          type="button"
          className="primary-button"
          disabled={!source || !target || loading || source.entity_id === target.entity_id}
          onClick={() => void findPaths()}
        >
          <Path size={18} /> Tìm đường nối
        </button>
      </section>

      {error && <ErrorBlock message={error} />}
      {loading && <LoadingBlock label="Đang duyệt accepted graph" />}
      {!error && !loading && !result && (
        <EmptyBlock
          title="Chọn hai thực thể để bắt đầu"
          message="Kết quả chỉ chứa đường đi tồn tại trong snapshot hiện tại."
        />
      )}
      {!loading && result && result.paths.length === 0 && (
        <EmptyBlock
          title={`Không có đường đi trong ${result.max_hops} hop`}
          message="Hãy thử tăng giới hạn hop hoặc chuyển sang chế độ hai chiều."
        />
      )}

      {result && graph && activePath && (
        <section className="path-layout">
          <article className="panel graph-panel">
            <div className="panel-heading graph-heading">
              <div>
                <span className="section-kicker">Path {selectedPath + 1}</span>
                <h2>{activePath.hops} hop</h2>
              </div>
              <span>{result.paths.length} đường tìm thấy</span>
            </div>
            <div className="path-chain" aria-label="Chuỗi thực thể trên đường đi">
              {activePath.nodes.map((node, index) => (
                <span key={node.entity_id}>
                  <strong>{node.name}</strong>
                  {index < activePath.nodes.length - 1 && <ArrowRight size={15} />}
                </span>
              ))}
            </div>
            <GraphCanvas graph={graph} onEdgeSelect={selectEdge} />
          </article>

          <aside className="detail-column">
            <article className="panel">
              <div className="panel-heading">
                <div>
                  <span className="section-kicker">Các đường thay thế</span>
                  <h2>Chọn kết quả</h2>
                </div>
              </div>
              <div className="path-result-list">
                {result.paths.map((path, index) => (
                  <button
                    type="button"
                    className={selectedPath === index ? "active" : ""}
                    key={`${path.nodes.map((node) => node.entity_id).join(":")}-${index}`}
                    onClick={() => {
                      setSelectedPath(index);
                      setEdgeDetail(null);
                    }}
                  >
                    <span>Path {index + 1}</span>
                    <strong>{path.hops} hop</strong>
                    <small>{path.nodes.map((node) => node.name).join(" → ")}</small>
                  </button>
                ))}
              </div>
            </article>

            <article className="panel evidence-panel">
              <div className="panel-heading">
                <div>
                  <span className="section-kicker">Edge evidence</span>
                  <h2>{edgeDetail?.edge.relation_type ?? "Chọn một edge"}</h2>
                </div>
                <LinkSimple size={19} />
              </div>
              {!edgeDetail ? (
                <p className="muted-copy">Chọn một đường nối trên graph để xem bằng chứng nguồn.</p>
              ) : (
                <div className="evidence-list">
                  {edgeDetail.evidence.map((item) => (
                    <blockquote key={item.evidence_id}>
                      <p>{item.sentence}</p>
                      <a href={item.source_url} target="_blank" rel="noreferrer">
                        {item.section ?? "Wikipedia"}
                      </a>
                    </blockquote>
                  ))}
                </div>
              )}
            </article>
          </aside>
        </section>
      )}
    </div>
  );
}
