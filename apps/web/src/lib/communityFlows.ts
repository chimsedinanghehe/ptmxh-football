import type { CommunityFlowPair, CommunityFlowsResponse, CommunitySummary } from "../types";

/** One community with its moves counted over the whole network, not over what is on screen. */
export type CommunityNode = {
  id: string;
  label: string;
  description: string;
  size: number;
  internal: number;
  movesIn: number;
  movesOut: number;
  /** movesIn − movesOut. */
  net: number;
};

export type FlowEdge = {
  id: string;
  source: string;
  target: string;
  moves: number;
  players: number;
  medianAge: number | null;
};

export type FlowNetwork = {
  nodes: Map<string, CommunityNode>;
  /** Main communities, largest first. */
  main: CommunityNode[];
  edges: FlowEdge[];
};

/** Where an insight leads when clicked. */
export type InsightTarget = { kind: "community"; id: string } | { kind: "flow"; source: string; target: string };
export type Insight = { text: string; target: InsightTarget };

/** Net balance class: −2 strong net exporter … +2 strong net importer. */
export type Balance = -2 | -1 | 0 | 1 | 2;

const edgeId = (source: string, target: string) => `${source}>${target}`;

export function toEdge(pair: CommunityFlowPair): FlowEdge {
  return {
    id: edgeId(pair.source.community_id, pair.target.community_id),
    source: pair.source.community_id,
    target: pair.target.community_id,
    moves: pair.moves,
    players: pair.players,
    medianAge: pair.median_age,
  };
}

export function buildFlowNetwork(communities: CommunitySummary[], flows: CommunityFlowsResponse): FlowNetwork {
  const nodes = new Map<string, CommunityNode>(communities.map((community) => [community.community_id, {
    id: community.community_id,
    label: community.label,
    description: community.description,
    size: community.node_count,
    internal: flows.internal[community.community_id] ?? 0,
    movesIn: 0,
    movesOut: 0,
    net: 0,
  }]));
  const edges = flows.pairs.map(toEdge);
  for (const edge of edges) {
    const source = nodes.get(edge.source);
    const target = nodes.get(edge.target);
    if (source) source.movesOut += edge.moves;
    if (target) target.movesIn += edge.moves;
  }
  for (const node of nodes.values()) node.net = node.movesIn - node.movesOut;
  const mainIds = new Set(communities.filter((item) => item.is_main).map((item) => item.community_id));
  const main = [...nodes.values()].filter((node) => mainIds.has(node.id)).sort((a, b) => b.size - a.size);
  return { nodes, main, edges };
}

/** Share of a community's external moves that its net balance represents, as a class. */
export function balanceOf(node: CommunityNode): Balance {
  const external = node.movesIn + node.movesOut;
  if (!external) return 0;
  const ratio = node.net / external;
  if (ratio >= 0.3) return 2;
  if (ratio >= 0.1) return 1;
  if (ratio <= -0.3) return -2;
  if (ratio <= -0.1) return -1;
  return 0;
}

export const balanceLabel: Record<Balance, string> = {
  2: "nhận ròng mạnh",
  1: "nhận ròng",
  0: "gần cân bằng",
  [-1]: "xuất ròng",
  [-2]: "xuất ròng mạnh",
};

export const internalShare = (node: CommunityNode) => {
  const total = node.internal + node.movesIn + node.movesOut;
  return total ? node.internal / total : 0;
};

/** The communities and flows Level 1 draws: the `limit` largest main communities and flows between them. */
export function networkView(network: FlowNetwork, limit: number, minMoves: number) {
  const nodes = network.main.slice(0, limit);
  const shown = new Set(nodes.map((node) => node.id));
  const among = network.edges.filter((edge) => shown.has(edge.source) && shown.has(edge.target));
  const edges = among.filter((edge) => edge.moves >= minMoves);
  const linked = new Set(edges.flatMap((edge) => [edge.source, edge.target]));
  const unlinked = nodes.filter((node) => !linked.has(node.id));
  return { nodes, edges, hiddenEdges: among.length - edges.length, unlinked };
}

/** Flows into and out of one community, strongest first, after the Level 2 filters. */
export function focusView(
  network: FlowNetwork,
  id: string,
  direction: "all" | "in" | "out",
  minMoves: number,
  limit: number,
) {
  const pick = (edges: FlowEdge[]) => edges
    .filter((edge) => edge.moves >= minMoves)
    .sort((a, b) => b.moves - a.moves)
    .slice(0, limit);
  const incoming = network.edges.filter((edge) => edge.target === id);
  const outgoing = network.edges.filter((edge) => edge.source === id);
  return {
    incoming: direction === "out" ? [] : pick(incoming),
    outgoing: direction === "in" ? [] : pick(outgoing),
    totalIncoming: incoming.length,
    totalOutgoing: outgoing.length,
  };
}

const number = new Intl.NumberFormat("vi-VN");
const percent = (value: number) => `${Math.round(value * 100)}%`;

function reverseOf(network: FlowNetwork, edge: FlowEdge) {
  return network.edges.find((item) => item.source === edge.target && item.target === edge.source)?.moves ?? 0;
}

/** Statements Level 1 can prove from the flows alone, each pointing at what proves it. */
export function networkInsights(network: FlowNetwork): Insight[] {
  const mainIds = new Set(network.main.map((node) => node.id));
  const name = (id: string) => network.nodes.get(id)?.label ?? id;
  const insights: Insight[] = [];
  const mainEdges = network.edges.filter((edge) => mainIds.has(edge.source) && mainIds.has(edge.target));

  const largest = mainEdges[0];
  if (largest) {
    const back = reverseOf(network, largest);
    insights.push({
      text: `Luồng lớn nhất: ${name(largest.source)} → ${name(largest.target)}, ${number.format(largest.moves)} lượt `
        + `(${number.format(largest.players)} cầu thủ); chiều ngược lại ${number.format(back)} lượt.`,
      target: { kind: "flow", source: largest.source, target: largest.target },
    });
  }

  const lopsided = mainEdges
    .map((edge) => ({ edge, back: reverseOf(network, edge) }))
    .filter(({ edge, back }) => edge.moves + back >= 40 && edge.moves > back)
    .sort((a, b) => b.edge.moves / Math.max(b.back, 1) - a.edge.moves / Math.max(a.back, 1))[0];
  if (lopsided && lopsided.edge !== largest) {
    insights.push({
      text: `Lệch chiều nhất: ${name(lopsided.edge.source)} → ${name(lopsided.edge.target)} có ${number.format(lopsided.edge.moves)} lượt, `
        + `chiều ngược lại chỉ ${number.format(lopsided.back)}.`,
      target: { kind: "flow", source: lopsided.edge.source, target: lopsided.edge.target },
    });
  }

  const byNet = [...network.main].sort((a, b) => a.net - b.net);
  const exporter = byNet[0];
  const importer = byNet[byNet.length - 1];
  if (exporter && exporter.net < 0) {
    insights.push({
      text: `${exporter.label} xuất ròng nhiều nhất: ${number.format(exporter.movesOut)} lượt đi, ${number.format(exporter.movesIn)} lượt đến (ròng ${number.format(exporter.net)}).`,
      target: { kind: "community", id: exporter.id },
    });
  }
  if (importer && importer.net > 0) {
    insights.push({
      text: `${importer.label} nhận ròng nhiều nhất: ${number.format(importer.movesIn)} lượt đến, ${number.format(importer.movesOut)} lượt đi (ròng +${number.format(importer.net)}).`,
      target: { kind: "community", id: importer.id },
    });
  }

  const active = network.main.filter((node) => node.internal + node.movesIn + node.movesOut >= 50);
  const byShare = [...active].sort((a, b) => internalShare(b) - internalShare(a));
  const closed = byShare[0];
  const open = byShare[byShare.length - 1];
  if (closed && open && closed !== open) {
    insights.push({
      text: `Khép kín nhất: ${closed.label}, ${percent(internalShare(closed))} lượt chuyển ở lại trong nhóm. `
        + `Mở nhất: ${open.label}, chỉ ${percent(internalShare(open))}.`,
      target: { kind: "community", id: closed.id },
    });
  }
  return insights;
}

/** Statements Level 2 can prove for one community. Ages are reported, never read as a business model. */
export function focusInsights(
  network: FlowNetwork,
  id: string,
  medianAgeIn: number | null,
  medianAgeOut: number | null,
): Insight[] {
  const node = network.nodes.get(id);
  if (!node) return [];
  const name = (other: string) => network.nodes.get(other)?.label ?? other;
  const insights: Insight[] = [];
  if (node.movesIn + node.movesOut > 0) {
    insights.push({
      text: node.net === 0
        ? `Số lượt đến và đi bằng nhau (${number.format(node.movesIn)}).`
        : `Nhóm ${node.net > 0 ? "nhận ròng" : "xuất ròng"} ${number.format(Math.abs(node.net))} lượt: `
          + `${number.format(node.movesIn)} lượt đến, ${number.format(node.movesOut)} lượt đi.`,
      target: { kind: "community", id },
    });
  }
  const source = network.edges.filter((edge) => edge.target === id).sort((a, b) => b.moves - a.moves)[0];
  if (source) {
    insights.push({
      text: `Nguồn lớn nhất: ${name(source.source)}, ${number.format(source.moves)} lượt (${percent(source.moves / node.movesIn)} số lượt đến).`,
      target: { kind: "flow", source: source.source, target: id },
    });
  }
  const destination = network.edges.filter((edge) => edge.source === id).sort((a, b) => b.moves - a.moves)[0];
  if (destination) {
    const back = reverseOf(network, destination);
    insights.push({
      text: `Đích lớn nhất: ${name(destination.target)}, ${number.format(destination.moves)} lượt; chiều ngược lại ${number.format(back)} lượt.`,
      target: { kind: "flow", source: id, target: destination.target },
    });
  }
  if (medianAgeIn !== null && medianAgeOut !== null) {
    insights.push({
      text: `Tuổi trung vị khi đến ${medianAgeIn}, khi đi ${medianAgeOut}. Chênh lệch tuổi một mình không cho biết nhóm đào tạo hay mua cầu thủ.`,
      target: { kind: "community", id },
    });
  }
  return insights;
}
