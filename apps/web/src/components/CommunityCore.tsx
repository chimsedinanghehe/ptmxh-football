import { ArrowLeft, ArrowRight } from "@phosphor-icons/react";
import { useMemo, useState } from "react";
import { api } from "../api";
import { relationLabel, roleLabel } from "../displayLabels";
import type { CommunityCoreResponse, CommunitySummary, CoreLink, CoreRelation, EntitySummary } from "../types";
import { PlayerName, SharedPlayersSection, useApi } from "./CareerInsights";
import { Segmented } from "./CommunityInsights";
import { FlowGraph, FlowLegend, toneColors, type FlowGraphEdge, type FlowGraphNode } from "./FlowGraph";
import { useIsDarkTheme } from "./graphTheme";
import { EmptyBlock, ErrorBlock, LoadingBlock } from "./States";

type Kind = CoreLink["kind"];
type Focus = { on: "node"; id: string } | { on: "link"; id: string } | null;

const number = new Intl.NumberFormat("vi-VN");
const SIZES = [10, 16, 24];
const KINDS: Array<{ kind: Kind; label: string }> = [
  { kind: "transfer", label: "CLB → CLB" },
  { kind: "career", label: "Người → CLB" },
  { kind: "personal", label: "Người ↔ người" },
];
const KIND_NOTE: Record<Kind, string> = {
  transfer: "lượt chuyển giữa hai CLB",
  career: "thi đấu, cho mượn hoặc dẫn dắt",
  personal: "quan hệ trực tiếp",
};

const linkId = (link: CoreLink) =>
  link.kind === "transfer" ? `transfer|${link.club_a}|${link.club_b}` : `${link.kind}|${link.source_id}|${link.target_id}`;
const endsOf = (link: CoreLink) => (link.kind === "transfer" ? [link.club_a, link.club_b] : [link.source_id, link.target_id]);
const weightOf = (link: CoreLink) => (link.kind === "transfer" ? link.transfers.length : link.relations.length);
const yearsOf = (start: number | null, end: number | null) =>
  start ? (end && end !== start ? `${start}–${end}` : `${start}`) : "chưa rõ năm";
const whenOf = (relation: CoreRelation) => {
  const seasons = relation.seasons;
  if (!seasons.length) return yearsOf(relation.start_year, relation.end_year);
  return seasons.length <= 3 ? `mùa ${seasons.join(", ")}` : `${seasons.length} mùa trong ${seasons[0]}–${seasons[seasons.length - 1]}`;
};
/** "Chelsea F.C." -> "Chelsea", "Kevin Blackwell (footballer)" -> "Kevin Blackwell". */
const shortName = (entity: EntitySummary) =>
  entity.name.replace(/\s*\([^)]*\)$/, "").replace(/^(?:(?:A\.?)?F\.?C\.?|C\.?F\.?)\s+|\s+(?:(?:A\.?)?F\.?C\.?|C\.?F\.?)$/g, "");
const roleOf = (entity: EntitySummary) =>
  entity.entity_type === "Club" ? "Câu lạc bộ" : entity.roles[0] ? roleLabel(entity.roles[0]) : "Nhân vật";

function useCoreGraph(data: CommunityCoreResponse | undefined, shown: Set<Kind>) {
  return useMemo(() => {
    if (!data) return null;
    const entities = new Map(data.nodes.map((node) => [node.entity.entity_id, node.entity]));
    const name = (id: string) => shortName(entities.get(id)!);
    const links = data.links.filter((link) => shown.has(link.kind));
    const degree = new Map<string, number>();
    for (const link of links) for (const id of endsOf(link)) degree.set(id, (degree.get(id) ?? 0) + 1);
    const maxRank = Math.max(...data.nodes.map((node) => node.pagerank), 1e-9);
    const maxMoves = Math.max(1, ...links.map((link) => (link.kind === "transfer" ? Math.max(link.a_to_b, link.b_to_a) : 0)));

    const linked = data.nodes.filter((node) => degree.has(node.entity.entity_id));
    const nodes: FlowGraphNode[] = linked.map(({ entity, pagerank }) => ({
      id: entity.entity_id,
      label: shortName(entity),
      diameter: 24 + 36 * Math.sqrt(pagerank / maxRank),
      tone: entity.entity_type === "Club" ? "club" : "player",
      tooltip: [entity.name, roleOf(entity), `${number.format(degree.get(entity.entity_id) ?? 0)} mối nối trong khung này`, "Bấm để xem các mối nối"].join("\n"),
    }));
    const edgeLink = new Map<string, CoreLink>();
    const edges: FlowGraphEdge[] = links.flatMap((link): FlowGraphEdge[] => {
      const id = linkId(link);
      if (link.kind === "transfer") {
        const both = `${name(link.club_a)} → ${name(link.club_b)}: ${link.a_to_b} lượt\n${name(link.club_b)} → ${name(link.club_a)}: ${link.b_to_a} lượt\nBấm để xem cầu thủ`;
        return ([[link.club_a, link.club_b, link.a_to_b], [link.club_b, link.club_a, link.b_to_a]] as const)
          .filter(([, , moves]) => moves > 0)
          .map(([source, target, moves]) => {
            edgeLink.set(`${id}|${source}`, link);
            return {
              id: `${id}|${source}`, source, target, tone: "neutral", tooltip: both,
              width: 1.5 + 8 * Math.sqrt(moves / maxMoves), label: moves > 1 ? String(moves) : undefined,
            };
          });
      }
      edgeLink.set(id, link);
      const types = [...new Set(link.relations.map((relation) => relationLabel(relation.relation_type).toLowerCase()))].join(", ");
      return [{
        id, source: link.source_id, target: link.target_id, directed: false,
        tone: link.kind === "personal" ? "person" : "neutral", dashed: link.kind === "career",
        width: link.kind === "personal" ? 2 + 1.5 * Math.min(link.relations.length, 4) : 1.5,
        tooltip: `${name(link.source_id)} – ${name(link.target_id)}\n${types}\nBấm để xem bằng chứng`,
      }];
    });
    const unlinked = data.nodes.filter((node) => !degree.has(node.entity.entity_id)).map((node) => shortName(node.entity));
    return { entities, nodes, edges, edgeLink, links, unlinked };
  }, [data, shown]);
}

function RelationLine({ relation, link, entities }: {
  relation: CoreRelation;
  link: CoreLink & { kind: "career" | "personal" };
  entities: Map<string, EntitySummary>;
}) {
  const context = relation.context_club ? ` · tại ${shortName(relation.context_club)}` : "";
  const object = relation.source_id === link.source_id ? link.target_id : link.source_id;
  return (
    <li>
      <span>
        {shortName(entities.get(relation.source_id)!)} {relationLabel(relation.relation_type).toLowerCase()} {shortName(entities.get(object)!)}
        <small> {whenOf(relation)}{context}</small>
      </span>
      {relation.source_url && <a href={relation.source_url} target="_blank" rel="noreferrer">Nguồn</a>}
    </li>
  );
}

function LinkDetail({ link, entities }: { link: CoreLink; entities: Map<string, EntitySummary> }) {
  const [a, b] = endsOf(link).map((id) => entities.get(id)!);
  if (link.kind !== "transfer") {
    return (
      <>
        <h2 id="core-inspector-title">{shortName(a)} {link.kind === "personal" ? "↔" : "→"} {shortName(b)}</h2>
        <p className="community-entity-role">{link.relations.length} quan hệ · {KIND_NOTE[link.kind]}</p>
        <ul className="core-evidence">
          {link.relations.map((relation) => <RelationLine key={relation.edge_id} relation={relation} link={link} entities={entities} />)}
        </ul>
      </>
    );
  }
  return (
    <>
      <h2 id="core-inspector-title">{shortName(a)} ⇄ {shortName(b)}</h2>
      <dl className="compact-stats community-node-stats">
        <div><dt>{shortName(a)} → {shortName(b)}</dt><dd>{number.format(link.a_to_b)}</dd></div>
        <div><dt>{shortName(b)} → {shortName(a)}</dt><dd>{number.format(link.b_to_a)}</dd></div>
      </dl>
      <ul className="core-evidence">
        {link.transfers.map((move) => (
          <li key={`${move.player.entity_id}|${move.year}|${move.from_club_id}`}>
            <span>
              <PlayerName entity={move.player} />
              <small> {move.year} · {shortName(entities.get(move.from_club_id)!)} → {shortName(entities.get(move.to_club_id)!)}</small>
            </span>
            {move.source_url && <a href={move.source_url} target="_blank" rel="noreferrer">Nguồn</a>}
          </li>
        ))}
      </ul>
    </>
  );
}

function LinkList({ links, entities, onPick, focusId }: {
  links: CoreLink[];
  entities: Map<string, EntitySummary>;
  onPick: (link: CoreLink) => void;
  focusId?: string;
}) {
  if (!links.length) return <p className="pi-muted">Không có mối nối nào với bộ lọc hiện tại.</p>;
  return (
    <div className="community-featured">
      <ul>
        {links.map((link) => {
          const [a, b] = endsOf(link);
          const other = focusId === a ? b : focusId === b ? a : null;
          const title = other ? shortName(entities.get(other)!) : `${shortName(entities.get(a)!)} – ${shortName(entities.get(b)!)}`;
          return (
            <li key={linkId(link)}>
              <button type="button" onClick={() => onPick(link)}>
                <span>
                  <strong>{title}</strong>
                  <small>{KINDS.find((item) => item.kind === link.kind)!.label} · {number.format(weightOf(link))} {link.kind === "transfer" ? "lượt" : "quan hệ"}</small>
                </span>
                <ArrowRight size={14} aria-hidden="true" />
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export function CommunityCoreView({ summary }: { summary: CommunitySummary }) {
  const [size, setSize] = useState(16);
  const [shown, setShown] = useState<Set<Kind>>(() => new Set(KINDS.map((item) => item.kind)));
  const [focus, setFocus] = useState<Focus>(null);
  const state = useApi<CommunityCoreResponse>(
    (signal) => api.communityCore(summary.community_id, size, signal),
    [summary.community_id, size],
  );
  const data = state.status === "ready" ? state.data : undefined;
  const graph = useCoreGraph(data, shown);
  const colors = toneColors(useIsDarkTheme());

  const toggle = (kind: Kind) => {
    setShown((current) => {
      const next = new Set(current);
      if (!next.delete(kind)) next.add(kind);
      return next;
    });
    setFocus(null);
  };
  const pick = (link: CoreLink) => setFocus({ on: "link", id: linkId(link) });
  const focusLink = focus?.on === "link" ? graph?.links.find((link) => linkId(link) === focus.id) : undefined;
  const focusNode = focus?.on === "node" ? graph?.entities.get(focus.id) : undefined;
  const nodeLinks = focusNode && graph
    ? graph.links.filter((link) => endsOf(link).includes(focusNode.entity_id)).sort((x, y) => weightOf(y) - weightOf(x))
    : [];

  return (
    <div className="ci-stack">
      <section className="panel pi-section">
        <div className="ci-filters">
          <Segmented label="Số thực thể" value={size} onChange={(value) => { setSize(value); setFocus(null); }}
            options={SIZES.map((value) => ({ value, label: String(value) }))} />
          <div className="ci-filter">
            <span>Mối nối</span>
            <div className="segmented-control" role="group" aria-label="Loại mối nối">
              {KINDS.map(({ kind, label }) => (
                <button key={kind} type="button" className={shown.has(kind) ? "active" : ""} aria-pressed={shown.has(kind)} onClick={() => toggle(kind)}>
                  {label}{data && ` (${number.format(data.links.filter((link) => link.kind === kind).length)})`}
                </button>
              ))}
            </div>
          </div>
        </div>
      </section>

      {state.status === "loading" && <LoadingBlock label="Đang dựng mạng lõi của nhóm..." />}
      {state.status === "error" && <ErrorBlock message={state.message} />}
      {graph && data && (
        <div className="community-graph-grid">
          {graph.edges.length === 0 ? (
            <EmptyBlock title="Không có mối nối" message="Bật thêm loại mối nối hoặc tăng số thực thể." />
          ) : (
            <FlowGraph
              nodes={graph.nodes}
              edges={graph.edges}
              layout="force"
              edgeLength={230}
              ariaLabel={`Các thực thể nổi bật của nhóm ${summary.label} và mối nối giữa họ`}
              onNodeClick={(id) => setFocus({ on: "node", id })}
              onEdgeClick={(id) => {
                const link = graph.edgeLink.get(id);
                if (link) pick(link);
              }}
              summary={<span><strong>{graph.nodes.length}</strong> thực thể · <strong>{graph.links.length}</strong> mối nối{graph.unlinked.length > 0 && ` · không có mối nối: ${graph.unlinked.length > 4 ? `${graph.unlinked.length} thực thể` : graph.unlinked.join(", ")}`}</span>}
              legend={<FlowLegend items={[
                { color: colors.club, label: "CLB" },
                { color: colors.player, label: "Người" },
                { color: colors.edge.neutral, label: "Chuyển nhượng (mũi tên) · Người → CLB (nét đứt)", line: true },
                { color: colors.edge.person, label: "Người ↔ người", line: true },
              ]} />}
              height={560}
            />
          )}

          <aside className="panel community-inspector" aria-labelledby="core-inspector-title">
            <div className="community-inspector-section" aria-live="polite">
              {focus && (
                <button type="button" className="community-back" onClick={() => setFocus(null)}>
                  <ArrowLeft size={15} aria-hidden="true" /> Mối nối mạnh nhất
                </button>
              )}
              {focusLink ? (
                <LinkDetail link={focusLink} entities={graph.entities} />
              ) : focusNode ? (
                <>
                  <h2 id="core-inspector-title"><PlayerName entity={focusNode} /></h2>
                  <p className="community-entity-role">{roleOf(focusNode)} · {nodeLinks.length} mối nối</p>
                  <LinkList links={nodeLinks} entities={graph.entities} onPick={pick} focusId={focusNode.entity_id} />
                </>
              ) : (
                <>
                  <h2 id="core-inspector-title">Mối nối mạnh nhất</h2>
                  <p className="community-entity-role">Bấm một đường hoặc một nút trên đồ thị để xem bằng chứng.</p>
                  <LinkList links={graph.links.slice(0, 8)} entities={graph.entities} onPick={pick} />
                </>
              )}
            </div>
          </aside>
        </div>
      )}
      {data && <p className="pi-note">{data.method_note}</p>}

      <SharedPlayersSection communityId={summary.community_id} />
    </div>
  );
}
