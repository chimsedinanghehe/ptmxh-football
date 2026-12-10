import { ArrowRight, ArrowSquareOut, CaretLeft, CaretRight, Info, UserCircle, X } from "@phosphor-icons/react";
import { useMemo, useState } from "react";
import { api } from "../api";
import type { CareerStint, CommunityFlowDetailResponse, EntitySummary, FlowMove } from "../types";
import { PlayerName, useApi } from "./CareerInsights";
import type { OpenTarget } from "./CommunityInsights";
import { FlowGraph, FlowLegend, toneColors, type FlowGraphEdge, type FlowGraphNode } from "./FlowGraph";
import { useIsDarkTheme } from "./graphTheme";
import { EmptyBlock, ErrorBlock, LoadingBlock } from "./States";
import "./CareerInsights.css";
import "./CommunityInsights.css";

const PAGE_SIZE = 20;
// Same rule as the backend's short_club_name: drop "football club" affixes in any language.
const CLUB_AFFIXES = new Set(["FC", "AFC", "CF", "SC", "SL", "CP", "FK", "SK"]);
const isAffix = (word: string) => CLUB_AFFIXES.has(word.replaceAll(".", "").toUpperCase());
function shortClubName(name: string) {
  const words = name.split(/\s+/);
  while (words.length > 1 && isAffix(words[words.length - 1])) words.pop();
  while (words.length > 1 && isAffix(words[0])) words.shift();
  return words.join(" ");
}
const number = new Intl.NumberFormat("vi-VN");
const age = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 1 });
const ageText = (value: number | null) => (value === null ? "chưa rõ" : `${age.format(value)} tuổi`);

function years(stint: CareerStint) {
  if (!stint.start_year) return "chưa rõ năm";
  return stint.end_year && stint.end_year !== stint.start_year ? `${stint.start_year}–${stint.end_year}` : `${stint.start_year}–`;
}

function SourceLink({ stint }: { stint: CareerStint }) {
  return stint.source_url
    ? <a href={stint.source_url} target="_blank" rel="noreferrer" title="Mở trang nguồn"><ArrowSquareOut size={12} aria-hidden="true" /> nguồn</a>
    : <span className="pi-muted">không có nguồn</span>;
}

/** Club → player → club, left to right, for the moves on the current page. */
function detailLayout(moves: FlowMove[]) {
  const rowGap = 46;
  const nodes = new Map<string, FlowGraphNode>();
  const rows = new Map<string, number[]>();
  const edges: FlowGraphEdge[] = [];
  moves.forEach((move, index) => {
    const y = (index - (moves.length - 1) / 2) * rowGap;
    const playerId = `p|${move.player.entity_id}|${index}`;
    nodes.set(playerId, {
      id: playerId,
      label: move.player.name,
      diameter: 16,
      tone: "player",
      tooltip: `${move.player.name}\n${move.from_club.name} → ${move.to_club.name}, ${move.year}`
        + `${move.age !== null ? ` (${move.age} tuổi)` : ""}\nBấm để xem lịch sử thi đấu`,
      position: { x: 0, y },
    });
    for (const [side, club] of [["from", move.from_club], ["to", move.to_club]] as const) {
      const clubId = `${side}|${club.entity_id}`;
      rows.set(clubId, [...(rows.get(clubId) ?? []), y]);
      if (!nodes.has(clubId)) {
        nodes.set(clubId, { id: clubId, label: shortClubName(club.name), diameter: 24, tone: "club", tooltip: club.name, position: { x: side === "from" ? -380 : 380, y } });
      }
    }
    edges.push(
      { id: `l|${index}`, source: `from|${move.from_club.entity_id}`, target: playerId, width: 1.5, tone: "out", tooltip: `Rời ${move.from_club.name} (${years(move.left)})` },
      { id: `j|${index}`, source: playerId, target: `to|${move.to_club.entity_id}`, width: 1.5, tone: "in", tooltip: `Gia nhập ${move.to_club.name} năm ${move.year}` },
    );
  });
  // A club serving several players sits near the middle of their rows, then clubs in one column
  // are pushed apart so that no two overlap.
  for (const side of ["from", "to"]) {
    const column = [...rows]
      .filter(([clubId]) => clubId.startsWith(`${side}|`))
      .map(([clubId, ys]) => ({ node: nodes.get(clubId)!, y: ys.reduce((sum, value) => sum + value, 0) / ys.length }))
      .sort((a, b) => a.y - b.y);
    let previous = -Infinity;
    for (const item of column) {
      const y = Math.max(item.y, previous + rowGap);
      item.node.position = { x: item.node.position!.x, y };
      previous = y;
    }
  }
  return { nodes: [...nodes.values()], edges };
}

function Career({ data, playerId, onClose, onOpen }: {
  data: CommunityFlowDetailResponse;
  playerId: string;
  onClose: () => void;
  onOpen: OpenTarget;
}) {
  const move = data.moves.find((item) => item.player.entity_id === playerId);
  const steps = data.careers[playerId] ?? [];
  if (!move) return null;
  return (
    <section className="panel pi-section ci-career" aria-live="polite">
      <div className="ci-career-heading">
        <h3><UserCircle size={18} /> <PlayerName entity={move.player} /></h3>
        <button type="button" className="ci-icon-button" aria-label="Đóng lịch sử thi đấu" onClick={onClose}><X size={15} /></button>
      </div>
      <p className="pi-muted">Lịch sử thi đấu theo infobox và trang CLB. Hai dòng được tô là lượt chuyển đang xem.</p>
      <ol className="ci-career-list">
        {steps.map((step) => {
          const inMove = step.stint.edge_id === move.left.edge_id || step.stint.edge_id === move.joined.edge_id;
          return (
            <li key={step.stint.edge_id} className={inMove ? "is-move" : undefined}>
              <span className="ci-career-years">{years(step.stint)}</span>
              <span>
                <strong>{step.club.name}</strong>
                {step.stint.relation_type === "LOANED_TO" && <em> · cho mượn</em>}
                <br />
                {step.community
                  ? <button type="button" className="ci-community-link" onClick={() => onOpen({ kind: "community", id: step.community!.community_id })}>{step.community.label}</button>
                  : <span className="pi-muted">không thuộc nhóm nào</span>}
              </span>
              <SourceLink stint={step.stint} />
            </li>
          );
        })}
      </ol>
    </section>
  );
}

export function FlowDetailView({ source, target, player, onPlayer, onOpen }: {
  source: string;
  target: string;
  player: string | null;
  onPlayer: (player: EntitySummary | null) => void;
  onOpen: OpenTarget;
}) {
  const [page, setPage] = useState({ key: `${source}>${target}`, offset: 0 });
  const offset = page.key === `${source}>${target}` ? page.offset : 0;
  const state = useApi<CommunityFlowDetailResponse>(
    (signal) => api.communityFlowDetail(source, target, offset, PAGE_SIZE, signal),
    [source, target, offset],
  );
  const colors = toneColors(useIsDarkTheme());
  const data = state.status === "ready" ? state.data : null;
  const layout = useMemo(() => (data ? detailLayout(data.moves) : { nodes: [], edges: [] }), [data]);
  const goTo = (next: number) => {
    onPlayer(null);
    setPage({ key: `${source}>${target}`, offset: next });
  };

  if (state.status === "loading") return <LoadingBlock label="Đang tìm cầu thủ của luồng..." />;
  if (state.status === "error") return <ErrorBlock message={state.message} />;
  const detail = state.data;
  if (detail.moves_total === 0) return <EmptyBlock title="Không có lượt nào" message="Chưa ghi nhận cầu thủ nào chuyển theo hướng này." />;
  const last = Math.min(detail.offset + detail.moves.length, detail.moves_total);

  return (
    <div className="ci-stack">
      <section className="panel pi-section">
        <dl className="ci-kpis">
          <div><dt>Lượt chuyển</dt><dd>{number.format(detail.moves_total)}</dd><small>{number.format(detail.players_total)} cầu thủ khác nhau</small></div>
          <div><dt>Tuổi trung vị</dt><dd>{ageText(detail.median_age)}</dd></div>
          <div><dt>Chiều ngược lại</dt><dd>{number.format(detail.reverse_moves)}</dd><small>trung vị {ageText(detail.reverse_median_age)}</small></div>
        </dl>
        <div className="ci-club-pairs">
          <h3>Cặp CLB đóng góp nhiều lượt nhất</h3>
          <ul>
            {detail.club_pairs.map((pair) => (
              <li key={`${pair.from_club.entity_id}>${pair.to_club.entity_id}`}>
                <span>{pair.from_club.name} <ArrowRight size={11} aria-hidden="true" /> {pair.to_club.name}</span>
                <strong>{number.format(pair.moves)}</strong>
              </li>
            ))}
          </ul>
        </div>
        <p className="ci-scope">
          <Info size={14} aria-hidden="true" /> Mũi tên trong đồ thị này là hướng chuyển: CLB cũ → cầu thủ → CLB mới.
          Trong Knowledge Graph, cả hai quan hệ đều là PLAYED_FOR hướng từ cầu thủ tới CLB.
        </p>
      </section>

      <FlowGraph
        nodes={layout.nodes}
        edges={layout.edges}
        layout="preset"
        ariaLabel={`Cầu thủ chuyển từ ${detail.source.label} sang ${detail.target.label}`}
        onNodeClick={(id) => {
          const [kind, entityId] = id.split("|");
          const move = detail.moves.find((item) => item.player.entity_id === entityId);
          if (kind === "p" && move) onPlayer(move.player);
        }}
        summary={<span>Lượt <strong>{detail.offset + 1}–{last}</strong> / {number.format(detail.moves_total)}, mới nhất trước</span>}
        legend={<FlowLegend items={[
          { color: colors.club, label: "CLB" },
          { color: colors.player, label: "Cầu thủ" },
          { color: colors.edge.out, label: "Rời CLB cũ", line: true },
          { color: colors.edge.in, label: "Gia nhập CLB mới", line: true },
        ]} />}
        height={Math.max(360, detail.moves.length * 46 + 80)}
      />
      <div className="ci-pager">
        <button type="button" className="community-button" disabled={detail.offset === 0} onClick={() => goTo(Math.max(0, detail.offset - PAGE_SIZE))}>
          <CaretLeft size={14} /> Trước
        </button>
        <span>{detail.offset + 1}–{last} / {number.format(detail.moves_total)}</span>
        <button type="button" className="community-button" disabled={last >= detail.moves_total} onClick={() => goTo(detail.offset + PAGE_SIZE)}>
          Sau <CaretRight size={14} />
        </button>
      </div>

      {player && <Career data={detail} playerId={player} onClose={() => onPlayer(null)} onOpen={onOpen} />}

      <section className="panel pi-section">
        <h2 className="ci-section-title">Danh sách lượt chuyển và bằng chứng</h2>
        <table className="pi-table">
          <thead><tr><th>Cầu thủ</th><th>Rời</th><th>Gia nhập</th><th>Năm</th><th>Tuổi</th></tr></thead>
          <tbody>
            {detail.moves.map((move) => (
              <tr key={`${move.player.entity_id}-${move.joined.edge_id}`} className={move.player.entity_id === player ? "is-selected" : undefined}>
                <td>
                  <button type="button" className="ci-community-link" onClick={() => onPlayer(move.player)}>{move.player.name}</button>
                </td>
                <td>{move.from_club.name} <small className="pi-muted">({years(move.left)})</small> <SourceLink stint={move.left} /></td>
                <td>{move.to_club.name} <SourceLink stint={move.joined} /></td>
                <td>{move.year}</td>
                <td>{move.age ?? "–"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="pi-note">{detail.method_note}</p>
      </section>
    </div>
  );
}
