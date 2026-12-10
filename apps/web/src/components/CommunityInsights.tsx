import { ArrowRight, Bridge, CaretDown, Flag, Lightbulb, Path, ShareNetwork, Table } from "@phosphor-icons/react";
import { useMemo, useState, type ReactNode } from "react";
import { api } from "../api";
import { relationLabel } from "../displayLabels";
import {
  balanceLabel,
  balanceOf,
  focusInsights,
  focusView,
  internalShare,
  networkInsights,
  networkView,
  type CommunityNode,
  type FlowEdge,
  type FlowNetwork,
  type Insight,
  type InsightTarget,
} from "../lib/communityFlows";
import type { CommunitiesResponse, CommunityFlowsResponse, CommunityInsightsResponse, CommunitySummary, CompositionInsight, ValueCount } from "../types";
import { PlayerName, RecruitmentAgeSection, SharedPlayersSection, useApi } from "./CareerInsights";
import { FlowGraph, FlowLegend, toneColors, type FlowGraphEdge, type FlowGraphNode, type FlowTone } from "./FlowGraph";
import { useIsDarkTheme } from "./graphTheme";
import { EmptyBlock, ErrorBlock, LoadingBlock } from "./States";
import "./CareerInsights.css";
import "./CommunityInsights.css";

export type OpenTarget = (target: InsightTarget) => void;

const number = new Intl.NumberFormat("vi-VN");
const decimal = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 3 });
const age = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 1 });
const percent = (part: number, whole: number) => (whole ? Math.round((part / whole) * 100) : 0);
const ageText = (value: number | null) => (value === null ? "chưa rõ" : `${age.format(value)} tuổi`);
const signed = (value: number) => (value > 0 ? `+${number.format(value)}` : number.format(value));
const lines = (label: string) => label.split(" · ").join("\n");

const TONE_BY_BALANCE: Record<number, FlowTone> = { 2: "import2", 1: "import1", 0: "balanced", [-1]: "export1", [-2]: "export2" };
const toneOf = (node: CommunityNode) => TONE_BY_BALANCE[balanceOf(node)];

function useBalanceLegend(withDirections: boolean) {
  const colors = toneColors(useIsDarkTheme());
  return (
    <>
      <FlowLegend items={[
        { color: colors.import2, label: "Nhận ròng mạnh" },
        { color: colors.import1, label: "Nhận ròng" },
        { color: colors.balanced, label: "Gần cân bằng" },
        { color: colors.export1, label: "Xuất ròng" },
        { color: colors.export2, label: "Xuất ròng mạnh" },
        ...(withDirections ? [
          { color: colors.edge.in, label: "Luồng đến", line: true },
          { color: colors.edge.out, label: "Luồng đi", line: true },
        ] : []),
      ]} />
      <span className="graph-hint" title="Ròng = đến − đi, chia cho tổng lượt đến và đi. Mạnh: từ 30%; gần cân bằng: dưới 10%.">Màu node = (đến − đi) / (đến + đi) · độ dày cạnh = số lượt</span>
    </>
  );
}

function nodeTooltip(node: CommunityNode, hint: string) {
  return [
    node.label,
    node.description,
    `${number.format(node.size)} thực thể`,
    `Ở lại trong nhóm: ${number.format(node.internal)} lượt (${percent(node.internal, node.internal + node.movesIn + node.movesOut)}%)`,
    `Đến ${number.format(node.movesIn)} · Đi ${number.format(node.movesOut)} · Ròng ${signed(node.net)} (${balanceLabel[balanceOf(node)]})`,
    hint,
  ].filter(Boolean).join("\n");
}

function edgeTooltip(network: FlowNetwork, edge: FlowEdge) {
  const name = (id: string) => network.nodes.get(id)?.label ?? id;
  const back = network.edges.find((item) => item.source === edge.target && item.target === edge.source)?.moves ?? 0;
  return [
    `${name(edge.source)} → ${name(edge.target)}`,
    `${number.format(edge.moves)} lượt · ${number.format(edge.players)} cầu thủ`,
    `Tuổi trung vị: ${ageText(edge.medianAge)}`,
    `Chiều ngược lại: ${number.format(back)} lượt`,
    "Bấm để xem cầu thủ tạo nên luồng này",
  ].join("\n");
}

const edgeWidth = (moves: number, max: number) => 1.5 + 9 * Math.sqrt(moves / Math.max(max, 1));

function Segmented<T extends string | number>({ label, value, options, onChange }: {
  label: string;
  value: T;
  options: Array<{ value: T; label: string }>;
  onChange: (value: T) => void;
}) {
  return (
    <div className="ci-filter">
      <span>{label}</span>
      <div className="segmented-control" role="group" aria-label={label}>
        {options.map((option) => (
          <button key={String(option.value)} type="button" className={option.value === value ? "active" : ""} aria-pressed={option.value === value} onClick={() => onChange(option.value)}>
            {option.label}
          </button>
        ))}
      </div>
    </div>
  );
}

function Kpis({ items }: { items: Array<{ label: string; value: string; note?: string }> }) {
  return (
    <dl className="ci-kpis">
      {items.map((item) => (
        <div key={item.label}>
          <dt>{item.label}</dt>
          <dd>{item.value}</dd>
          {item.note && <small>{item.note}</small>}
        </div>
      ))}
    </dl>
  );
}

function Insights({ items, onOpen }: { items: Insight[]; onOpen: OpenTarget }) {
  if (!items.length) return null;
  return (
    <section className="panel pi-section">
      <h2 className="ci-section-title"><Lightbulb size={18} /> Rút ra từ dữ liệu</h2>
      <ul className="ci-insights">
        {items.map((item) => (
          <li key={item.text}>
            <button type="button" onClick={() => onOpen(item.target)}>
              <span>{item.text}</span>
              <small>{item.target.kind === "flow" ? "Xem cầu thủ" : "Xem nhóm"} <ArrowRight size={12} aria-hidden="true" /></small>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Collapsible({ title, icon, children }: { title: string; icon: ReactNode; children: ReactNode }) {
  return (
    <details className="panel ci-details">
      <summary>{icon} {title} <CaretDown size={14} className="ci-caret" aria-hidden="true" /></summary>
      <div className="ci-details-body">{children}</div>
    </details>
  );
}

function CommunityButton({ id, label, onOpen }: { id: string; label: string; onOpen: OpenTarget }) {
  return (
    <button type="button" className="ci-community-link" onClick={() => onOpen({ kind: "community", id })}>
      {label} <ArrowRight size={12} aria-hidden="true" />
    </button>
  );
}

function FlowTable({ network, edges, onOpen }: { network: FlowNetwork; edges: FlowEdge[]; onOpen: OpenTarget }) {
  const name = (id: string) => network.nodes.get(id)?.label ?? id;
  return (
    <table className="pi-table ci-flow-table">
      <thead><tr><th>Từ nhóm</th><th>Tới nhóm</th><th>Lượt</th><th>Cầu thủ</th><th>Tuổi trung vị</th><th /></tr></thead>
      <tbody>
        {edges.map((edge) => (
          <tr key={edge.id}>
            <td><CommunityButton id={edge.source} label={name(edge.source)} onOpen={onOpen} /></td>
            <td><CommunityButton id={edge.target} label={name(edge.target)} onOpen={onOpen} /></td>
            <td>{number.format(edge.moves)}</td>
            <td>{number.format(edge.players)}</td>
            <td>{ageText(edge.medianAge)}</td>
            <td>
              <button type="button" className="ci-community-link" onClick={() => onOpen({ kind: "flow", source: edge.source, target: edge.target })}>
                Cầu thủ <ArrowRight size={12} aria-hidden="true" />
              </button>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/* ---------------------------------------------------------------- Level 1 */

export function NetworkFlowView({ catalog, flows, network, onOpen }: {
  catalog: CommunitiesResponse;
  flows: CommunityFlowsResponse;
  network: FlowNetwork;
  onOpen: OpenTarget;
}) {
  const mainCount = network.main.length;
  const [limit, setLimit] = useState(mainCount);
  const [minMoves, setMinMoves] = useState(30);
  const view = useMemo(() => networkView(network, limit, minMoves), [network, limit, minMoves]);
  const insights = useMemo(() => networkInsights(network), [network]);
  const legend = useBalanceLegend(true);

  const maxSize = Math.max(1, ...network.main.map((node) => node.size));
  const maxMoves = Math.max(1, ...view.edges.map((edge) => edge.moves));
  const graphNodes = useMemo<FlowGraphNode[]>(() => view.nodes.map((node) => ({
    id: node.id,
    label: lines(node.label),
    diameter: Math.max(26, Math.round(118 * Math.sqrt(node.size / maxSize))),
    tone: toneOf(node),
    tooltip: nodeTooltip(node, "Bấm để xem nhóm"),
  })), [view.nodes, maxSize]);
  const graphEdges = useMemo<FlowGraphEdge[]>(() => view.edges.map((edge) => ({
    id: edge.id,
    source: edge.source,
    target: edge.target,
    label: number.format(edge.moves),
    width: edgeWidth(edge.moves, maxMoves),
    tone: "neutral",
    tooltip: edgeTooltip(network, edge),
  })), [view.edges, maxMoves, network]);
  const mainEdges = network.edges.filter((edge) => network.main.some((node) => node.id === edge.source) && network.main.some((node) => node.id === edge.target));

  return (
    <div className="ci-stack">
      <section className="panel pi-section">
        <div className="panel-heading">
          <div>
            <h2><Path size={18} /> Cầu thủ chảy giữa các nhóm theo hướng nào?</h2>
            <span>Mỗi node là một cộng đồng Leiden, cạnh có hướng là các lượt cầu thủ chuyển CLB từ nhóm này sang nhóm kia.</span>
          </div>
        </div>
        <Kpis items={[
          { label: "Lượt chuyển CLB (toàn mạng)", value: number.format(flows.moves_total) },
          { label: "Ở lại trong cùng nhóm", value: `${percent(flows.moves_internal, flows.moves_total)}%`, note: `${number.format(flows.moves_internal)} lượt` },
          { label: "Nhóm chính", value: `${number.format(catalog.main_count)}/${number.format(catalog.count)}`, note: `${percent(catalog.main_node_count, catalog.node_count)}% số node` },
          { label: "Modularity (toàn mạng)", value: decimal.format(catalog.modularity) },
        ]} />
        <div className="ci-filters">
          <Segmented
            label="Số nhóm"
            value={limit}
            options={[5, 10, mainCount].filter((value, index, all) => value <= mainCount && all.indexOf(value) === index)
              .map((value) => ({ value, label: value === mainCount ? `Tất cả ${mainCount}` : `Top ${value}` }))}
            onChange={setLimit}
          />
          <Segmented
            label="Luồng tối thiểu"
            value={minMoves}
            options={[10, 30, 60, 100].map((value) => ({ value, label: `≥ ${value} lượt` }))}
            onChange={setMinMoves}
          />
        </div>
        <p className="ci-scope">
          Đang hiện {view.nodes.length}/{mainCount} nhóm chính (mỗi nhóm có ít nhất 1% số node) và {view.edges.length} luồng
          từ {minMoves} lượt trở lên{view.hiddenEdges > 0 && `; ${view.hiddenEdges} luồng nhỏ hơn bị ẩn`}.
          {view.unlinked.length > 0 && ` ${view.unlinked.map((node) => node.label).join("; ")} không có luồng nào đạt ngưỡng nên đứng riêng.`}
          {" "}{number.format(catalog.count - catalog.main_count)} nhóm còn lại ({number.format(catalog.node_count - catalog.main_node_count)} node), phần lớn là node không có cạnh nào, không được vẽ.
          Các KPI phía trên luôn tính trên toàn mạng.
        </p>
      </section>

      {view.edges.length === 0 && view.nodes.length > 0 && (
        <EmptyBlock title="Không có luồng đủ lớn" message="Hạ ngưỡng số lượt tối thiểu để xem thêm luồng." />
      )}
      <FlowGraph
        nodes={graphNodes}
        edges={graphEdges}
        layout="force"
        searchable
        ariaLabel="Đồ thị luồng cầu thủ giữa các cộng đồng"
        onNodeClick={(id) => onOpen({ kind: "community", id })}
        onEdgeClick={(id) => {
          const [source, target] = id.split(">");
          onOpen({ kind: "flow", source, target });
        }}
        summary={<span><strong>{view.nodes.length}</strong> nhóm · <strong>{view.edges.length}</strong> luồng</span>}
        legend={legend}
        height={600}
      />

      <Insights items={insights} onOpen={onOpen} />

      <Collapsible title={`Bảng tất cả ${mainEdges.length} luồng giữa các nhóm chính`} icon={<Table size={17} />}>
        <FlowTable network={network} edges={mainEdges} onOpen={onOpen} />
        <p className="pi-note">{flows.method_note} Tỷ lệ ở lại trong nhóm cao chưa đủ chứng minh phân cụm tốt, vì chưa so với mạng ngẫu nhiên đối chứng.</p>
      </Collapsible>
      <Collapsible title="Cặp CLB có chung nhiều cầu thủ nhất" icon={<Bridge size={17} />}>
        <SharedPlayersSection />
      </Collapsible>
      <Collapsible title="CLB tuyển cầu thủ ở tuổi nào?" icon={<Flag size={17} />}>
        <RecruitmentAgeSection />
      </Collapsible>
    </div>
  );
}

/* ---------------------------------------------------------------- Level 2 */

/** Which relations hold the community together: Leiden groups by every relation, not only by moves. */
function RelationMix({ relations }: { relations: ValueCount[] }) {
  const total = relations.reduce((sum, item) => sum + item.count, 0);
  if (!total) return null;
  const top = relations[0].count;
  return (
    <div className="ci-composition">
      <h3>Nhóm được gắn lại bởi quan hệ nào?</h3>
      <ul>
        {relations.slice(0, 6).map((item) => (
          <li key={item.value}>
            <span>{relationLabel(item.value)}</span>
            <strong>{percent(item.count, total)}%</strong>
            <span className="pi-bar" aria-hidden="true"><span style={{ width: `${(item.count / top) * 100}%` }} /></span>
          </li>
        ))}
      </ul>
      <p className="pi-muted">
        Tính trên {number.format(total)} liên kết có cả hai đầu trong nhóm. Leiden gom nhóm theo mọi loại quan hệ, nên một nhóm
        chủ yếu gắn bởi quan hệ đồng đội có thể có rất ít lượt chuyển CLB nội bộ.
      </p>
    </div>
  );
}

function Composition({ title, unit, data }: { title: string; unit: string; data: CompositionInsight }) {
  const top = data.counts[0]?.count ?? 0;
  return (
    <div className="ci-composition">
      <h3>{title}</h3>
      {data.known === 0 ? (
        <p className="pi-muted">Không {unit} nào trong nhóm có thông tin này trong infobox.</p>
      ) : (
        <>
          <ul>
            {data.counts.map((item) => (
              <li key={item.value}>
                <span>{item.value}</span>
                <strong>{percent(item.count, data.known)}%</strong>
                <span className="pi-bar" aria-hidden="true"><span style={{ width: `${(item.count / top) * 100}%` }} /></span>
              </li>
            ))}
          </ul>
          <p className="pi-muted">Tính trên {number.format(data.known)}/{number.format(data.total)} {unit} có thông tin trong infobox.</p>
        </>
      )}
    </div>
  );
}

function focusLayout(network: FlowNetwork, center: CommunityNode, incoming: FlowEdge[], outgoing: FlowEdge[]) {
  const maxSize = Math.max(1, ...network.main.map((node) => node.size));
  const maxMoves = Math.max(1, ...incoming.map((edge) => edge.moves), ...outgoing.map((edge) => edge.moves));
  const diameter = (node: CommunityNode) => Math.max(22, Math.round(70 * Math.sqrt(node.size / maxSize)));
  const gap = 110;
  const nodes: FlowGraphNode[] = [{
    id: center.id,
    label: `${lines(center.label)}\n↻ ${number.format(center.internal)} lượt nội nhóm`,
    diameter: 96,
    tone: toneOf(center),
    tooltip: nodeTooltip(center, ""),
    position: { x: 0, y: 0 },
    ring: true,
  }];
  const edges: FlowGraphEdge[] = [];
  const side = (list: FlowEdge[], direction: "in" | "out") => {
    list.forEach((edge, index) => {
      const otherId = direction === "in" ? edge.source : edge.target;
      const other = network.nodes.get(otherId);
      if (!other) return;
      const nodeId = `${direction}|${otherId}`;
      nodes.push({
        id: nodeId,
        label: lines(other.label),
        diameter: diameter(other),
        tone: toneOf(other),
        tooltip: nodeTooltip(other, "Bấm để chuyển sang nhóm này"),
        position: { x: direction === "in" ? -420 : 420, y: (index - (list.length - 1) / 2) * gap },
      });
      edges.push({
        id: edge.id,
        source: direction === "in" ? nodeId : center.id,
        target: direction === "in" ? center.id : nodeId,
        label: number.format(edge.moves),
        width: edgeWidth(edge.moves, maxMoves),
        tone: direction,
        tooltip: edgeTooltip(network, edge),
      });
    });
  };
  side(incoming, "in");
  side(outgoing, "out");
  return { nodes, edges };
}

export function CommunityFocusView({ summary, network, onOpen }: {
  summary: CommunitySummary;
  network: FlowNetwork;
  onOpen: OpenTarget;
}) {
  const communityId = summary.community_id;
  const state = useApi<CommunityInsightsResponse>((signal) => api.communityInsights(communityId, signal), [communityId]);
  const [direction, setDirection] = useState<"all" | "in" | "out">("all");
  const [minMoves, setMinMoves] = useState(10);
  const [limit, setLimit] = useState(6);
  const center = network.nodes.get(communityId);
  const view = useMemo(() => focusView(network, communityId, direction, minMoves, limit), [network, communityId, direction, minMoves, limit]);
  const layout = useMemo(
    () => (center ? focusLayout(network, center, view.incoming, view.outgoing) : { nodes: [], edges: [] }),
    [network, center, view],
  );
  const legend = useBalanceLegend(true);

  if (!center) return <EmptyBlock title="Không có dữ liệu luồng" message="Nhóm này không có trong bảng luồng di chuyển." />;
  const totalMoves = center.internal + center.movesIn + center.movesOut;
  const insights = state.status === "ready"
    ? focusInsights(network, communityId, state.data.median_age_in, state.data.median_age_out)
    : focusInsights(network, communityId, null, null);

  return (
    <div className="ci-stack">
      <section className="panel pi-section">
        <Kpis items={[
          { label: "Thực thể", value: number.format(summary.node_count) },
          { label: "Liên kết", value: number.format(summary.edge_count) },
          { label: "Lượt nội nhóm", value: number.format(center.internal), note: `${percent(center.internal, totalMoves)}% số lượt của nhóm` },
          { label: "Đến từ nhóm khác", value: number.format(center.movesIn), note: state.status === "ready" ? `trung vị ${ageText(state.data.median_age_in)}` : undefined },
          { label: "Đi sang nhóm khác", value: number.format(center.movesOut), note: state.status === "ready" ? `trung vị ${ageText(state.data.median_age_out)}` : undefined },
          { label: "Dịch chuyển ròng", value: signed(center.net), note: balanceLabel[balanceOf(center)] },
        ]} />
        <div className="ci-filters">
          <Segmented label="Hướng" value={direction} onChange={setDirection} options={[
            { value: "all", label: "Tất cả" }, { value: "in", label: "Chỉ đến" }, { value: "out", label: "Chỉ đi" },
          ]} />
          <Segmented label="Tối thiểu" value={minMoves} onChange={setMinMoves}
            options={[1, 10, 30, 60].map((value) => ({ value, label: `≥ ${value} lượt` }))} />
          <Segmented label="Mỗi phía" value={limit} onChange={setLimit}
            options={[3, 6, 12].map((value) => ({ value, label: `${value} nhóm` }))} />
        </div>
        <p className="ci-scope">
          Bên trái là nhóm gửi cầu thủ tới, bên phải là nhóm nhận cầu thủ đi; đang hiện {view.incoming.length}/{view.totalIncoming} nguồn
          và {view.outgoing.length}/{view.totalOutgoing} đích. KPI tính trên mọi lượt của nhóm, không phụ thuộc bộ lọc.
        </p>
      </section>

      {layout.edges.length === 0 ? (
        <EmptyBlock title="Không có luồng phù hợp bộ lọc" message="Hạ ngưỡng số lượt hoặc chọn hướng khác." />
      ) : (
        <FlowGraph
          nodes={layout.nodes}
          edges={layout.edges}
          layout="preset"
          ariaLabel={`Luồng cầu thủ đến và đi của nhóm ${summary.label}`}
          onNodeClick={(id) => {
            const [, otherId] = id.split("|");
            if (otherId) onOpen({ kind: "community", id: otherId });
          }}
          onEdgeClick={(id) => {
            const [source, target] = id.split(">");
            onOpen({ kind: "flow", source, target });
          }}
          summary={<span>Nguồn <strong>{view.incoming.length}</strong> · Đích <strong>{view.outgoing.length}</strong></span>}
          legend={legend}
          height={Math.max(380, Math.max(view.incoming.length, view.outgoing.length) * 110 + 120)}
        />
      )}

      <Insights items={insights} onOpen={onOpen} />

      {state.status === "loading" && <LoadingBlock label="Đang phân tích thành phần nhóm..." />}
      {state.status === "error" && <ErrorBlock message={state.message} />}
      {state.status === "ready" && (
        <>
          <Collapsible title="Nhóm này là gì ngoài đời thực?" icon={<Flag size={17} />}>
            <p className="pi-note">
              Tên nhóm là ba CLB trung tâm nhất (PageRank cao nhất). Quốc tịch và giải đấu dưới đây chỉ mô tả thành phần,
              không phải ranh giới địa lý. {state.data.era && `Phần lớn giai đoạn thi đấu tại CLB của nhóm bắt đầu từ ${state.data.era[0]} đến ${state.data.era[2]}.`}
            </p>
            <div className="ci-composition-grid">
              <Composition title="Đội tuyển quốc gia của cầu thủ" unit="cầu thủ" data={state.data.nationalities} />
              <Composition title="Giải đấu của CLB" unit="CLB" data={state.data.leagues} />
            </div>
            <RelationMix relations={state.data.relation_types} />
          </Collapsible>
          <Collapsible title="Cầu nối theo cấu trúc mạng" icon={<ShareNetwork size={17} />}>
            <p className="pi-note">
              Thành viên có liên kết (mọi loại quan hệ, từ 10 liên kết trở lên) trải đều nhất sang các nhóm khác,
              xếp theo participation coefficient P = 1 − Σ(k<sub>c</sub>/k)²: P = 0 khi mọi liên kết ở trong một nhóm, càng gần 1 càng trải đều.
              Khác với danh sách cầu thủ đi qua nhiều nhóm bên dưới, chỉ số này không dựa vào lượt chuyển CLB.
            </p>
            {state.data.structural_bridges.length === 0 ? <p className="pi-muted">Không thành viên nào có đủ 10 liên kết.</p> : (
              <ul className="ci-bridges">
                {state.data.structural_bridges.map((bridge) => (
                  <li key={bridge.entity.entity_id}>
                    <div className="ci-flow-row">
                      <PlayerName entity={bridge.entity} />
                      <strong>P = {decimal.format(bridge.participation)} · {number.format(bridge.degree)} liên kết</strong>
                    </div>
                    <div className="ci-chips">
                      {bridge.links.map((link) => link.community.community_id === communityId
                        ? <span key={link.community.community_id} className="ci-chip current">{link.community.label}: {link.links}</span>
                        : <CommunityButton key={link.community.community_id} id={link.community.community_id} label={`${link.community.label}: ${link.links}`} onOpen={onOpen} />)}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Collapsible>
          <Collapsible title="Cặp CLB trong nhóm có chung nhiều cầu thủ" icon={<Bridge size={17} />}>
            <SharedPlayersSection communityId={communityId} />
          </Collapsible>
          <Collapsible title={`Cầu thủ từng chơi cho CLB của từ 3 nhóm trở lên (${state.data.bridges.length})`} icon={<Path size={17} />}>
            <p className="pi-note">Đếm theo lịch sử thi đấu, tính cả cho mượn: đây là cầu thủ có nhiều lượt chuyển liên nhóm, khác với cầu nối theo cấu trúc mạng ở trên.</p>
            {state.data.bridges.length === 0 ? <p className="pi-muted">Không có cầu thủ nào.</p> : (
              <ul className="ci-bridges">
                {state.data.bridges.map((bridge) => (
                  <li key={bridge.player.entity_id}>
                    <div className="ci-flow-row">
                      <PlayerName entity={bridge.player} />
                      <strong>{bridge.communities.length} nhóm</strong>
                    </div>
                    <div className="ci-chips">
                      {bridge.communities.map((item) => item.community_id === communityId
                        ? <span key={item.community_id} className="ci-chip current">{item.label}</span>
                        : <CommunityButton key={item.community_id} id={item.community_id} label={item.label} onOpen={onOpen} />)}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Collapsible>
          <Collapsible title="Bảng luồng đến và đi" icon={<Table size={17} />}>
            <FlowTable
              network={network}
              edges={network.edges.filter((edge) => edge.source === communityId || edge.target === communityId).sort((a, b) => b.moves - a.moves)}
              onOpen={onOpen}
            />
            <p className="pi-note">{state.data.method_note}</p>
          </Collapsible>
        </>
      )}
    </div>
  );
}
