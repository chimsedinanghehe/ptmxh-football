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
import { relationLabel } from "../displayLabels";
import { EmptyBlock, ErrorBlock, LoadingBlock } from "../components/States";
import type {
  EdgeDetail,
  EntitySummary,
  GraphResponse,
  PathResult,
  PathsResponse,
} from "../types";

function pathsToGraph(paths: PathResult[], sourceId: string): GraphResponse {
  const nodes = new Map(paths.flatMap((path) => path.nodes.map((entity) => [entity.entity_id, entity] as const)));
  const edges = new Map(paths.flatMap((path) => path.edges.map((edge) => [edge.edge_id, edge] as const)));
  return {
    center_id: sourceId,
    hops: Math.max(...paths.map((path) => path.hops)),
    nodes: [...nodes.values()].map((entity) => ({
      data: entity,
      is_center: entity.entity_id === sourceId,
    })),
    edges: [...edges.values()],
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
    () => (result?.paths.length && source ? pathsToGraph(result.paths, source.entity_id) : null),
    [result, source],
  );
  const activePathNodeIds = useMemo(() => activePath?.nodes.map((node) => node.entity_id) ?? [], [activePath]);
  const activePathEdgeIds = useMemo(() => activePath?.edges.map((edge) => edge.edge_id) ?? [], [activePath]);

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
          <h1>Tìm đường đi</h1>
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
          Số bước tối đa
          <select value={maxHops} onChange={(event) => setMaxHops(Number(event.target.value))}>
            <option value={2}>2 bước</option>
            <option value={3}>3 bước</option>
            <option value={4}>4 bước</option>
          </select>
        </label>
        <label className="select-control">
          Chiều quan hệ
          <select
            value={direction}
            onChange={(event) => setDirection(event.target.value as "both" | "outgoing")}
          >
            <option value="both">Hai chiều</option>
            <option value="outgoing">Theo chiều quan hệ</option>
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
      {loading && <LoadingBlock label="Đang tìm đường đi..." />}
      {!error && !loading && !result && (
        <EmptyBlock
          title="Chọn hai thực thể"
          message="Sau đó nhấn Tìm đường nối."
        />
      )}
      {!loading && result && result.paths.length === 0 && (
        <EmptyBlock
          title={`Không có đường đi trong ${result.max_hops} bước`}
          message="Thử tăng số bước hoặc chọn hai chiều."
        />
      )}

      {result && graph && activePath && (
        <section className="path-layout">
          <article className="panel graph-panel">
            <div className="panel-heading graph-heading">
              <div>
                <h2>Đường {selectedPath + 1} · {activePath.hops} bước</h2>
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
            <GraphCanvas
              graph={graph}
              onEdgeSelect={selectEdge}
              onExpand={api.expand}
              activePathNodeIds={activePathNodeIds}
              activePathEdgeIds={activePathEdgeIds}
            />
          </article>

          <aside className="detail-column">
            <article className="panel">
              <div className="panel-heading">
                <div>
                  <h2>Các đường tìm thấy</h2>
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
                    <span>Đường {index + 1}</span>
                    <strong>{path.hops} bước</strong>
                    <small>{path.nodes.map((node) => node.name).join(" → ")}</small>
                  </button>
                ))}
              </div>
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
