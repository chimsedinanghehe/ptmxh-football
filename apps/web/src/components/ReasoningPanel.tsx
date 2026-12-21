import { ArrowSquareOut, X } from "@phosphor-icons/react";
import { useMemo, useState } from "react";
import { relationLabel } from "../displayLabels";
import type { ChatCitation, EntitySummary, PathResult, ReasoningEdge } from "../types";
import { FlowGraph, FlowLegend, toneColors, type FlowGraphEdge, type FlowGraphNode } from "./FlowGraph";
import { useIsDarkTheme } from "./graphTheme";

/** One step of the reasoning: a cited edge, or a path edge the answer reached without a source. */
type Step = {
  id: string;
  source: EntitySummary;
  target: EntitySummary;
  relation: string;
  years: string;
  citations: number[];
};

// Edge labels stay readable up to this many edges; past it the steps list and tooltips carry them.
const LABELLED_EDGES = 10;

const yearsOf = (start: number | null, end: number | null) =>
  start || end ? `${start ?? "?"}–${end ?? "?"}` : "";

export function hasReasoning(message: { reasoningEdges?: ReasoningEdge[]; paths?: PathResult[] }) {
  return Boolean(message.reasoningEdges?.length || message.paths?.length);
}

function reasoningSteps(edges: ReasoningEdge[], paths: PathResult[]): Step[] {
  const steps = new Map<string, Step>();
  // Path edges first and in path order, so a multi-hop answer reads from one end to the other.
  for (const path of paths) {
    const byId = new Map(path.nodes.map((node) => [node.entity_id, node]));
    for (const edge of path.edges) {
      const source = byId.get(edge.source_id);
      const target = byId.get(edge.target_id);
      if (!source || !target) continue;
      const id = `${edge.source_id}|${edge.relation_type}|${edge.target_id}`;
      if (!steps.has(id)) {
        steps.set(id, {
          id, source, target, relation: edge.relation_type,
          years: yearsOf(edge.start_year, edge.end_year), citations: [],
        });
      }
    }
  }
  for (const edge of edges) {
    const id = `${edge.source.entity_id}|${edge.relation_type}|${edge.target.entity_id}`;
    const known = steps.get(id);
    if (known) {
      // The graph can hold the same relation twice (one dated, one from text): show it once.
      known.citations = [...new Set([...known.citations, ...edge.citations])].sort((a, b) => a - b);
      known.years ||= yearsOf(edge.start_year, edge.end_year);
    } else {
      steps.set(id, {
        id, source: edge.source, target: edge.target, relation: edge.relation_type,
        years: yearsOf(edge.start_year, edge.end_year), citations: edge.citations,
      });
    }
  }
  return [...steps.values()];
}

type ReasoningPanelProps = {
  edges: ReasoningEdge[];
  paths: PathResult[];
  focus: EntitySummary[];
  citations: ChatCitation[];
  onClose: () => void;
};

export function ReasoningPanel({ edges, paths, focus, citations, onClose }: ReasoningPanelProps) {
  const dark = useIsDarkTheme();
  const [selected, setSelected] = useState<string | null>(null);
  const steps = useMemo(() => reasoningSteps(edges, paths), [edges, paths]);
  const sources = useMemo(() => new Map(citations.map((item) => [item.index, item])), [citations]);

  const graph = useMemo(() => {
    const focusIds = new Set(focus.map((item) => item.entity_id));
    const nodes = new Map<string, FlowGraphNode>();
    const degree = new Map<string, number>();
    for (const step of steps) {
      for (const node of [step.source, step.target]) {
        degree.set(node.entity_id, (degree.get(node.entity_id) ?? 0) + 1);
      }
    }
    for (const step of steps) {
      for (const node of [step.source, step.target]) {
        if (nodes.has(node.entity_id)) continue;
        const links = degree.get(node.entity_id) ?? 1;
        nodes.set(node.entity_id, {
          id: node.entity_id,
          label: node.name,
          diameter: focusIds.has(node.entity_id) ? 46 : Math.min(40, 24 + 3 * links),
          tone: node.entity_type === "Club" ? "club" : "player",
          tooltip: `${node.name}\n${node.entity_type === "Club" ? "Câu lạc bộ" : "Nhân vật"} · ${links} quan hệ trong lập luận`,
          ring: focusIds.has(node.entity_id),
        });
      }
    }
    const labelled = steps.length <= LABELLED_EDGES;
    const graphEdges: FlowGraphEdge[] = steps.map((step) => {
      const label = relationLabel(step.relation);
      const cited = step.citations.map((number) => {
        const source = sources.get(number);
        return source ? `[${number}] ${source.sentence}` : `[${number}]`;
      });
      return {
        id: step.id,
        source: step.source.entity_id,
        target: step.target.entity_id,
        label: labelled ? [label, step.years].filter(Boolean).join(" · ") : undefined,
        width: 2,
        tone: step.citations.length ? "person" : "neutral",
        dashed: !step.citations.length,
        directed: step.relation !== "TEAMMATE_OF" && step.relation !== "CONFLICTED_WITH",
        tooltip: [
          `${step.source.name} → ${label} → ${step.target.name}`,
          step.years,
          ...(cited.length ? cited : ["Cạnh trên đường đi, chưa có nguồn trực tiếp"]),
        ].filter(Boolean).join("\n"),
      };
    });
    return { nodes: [...nodes.values()], edges: graphEdges };
  }, [steps, focus, sources]);

  const colors = toneColors(dark);
  const picked = steps.find((step) => step.id === selected);
  const people = graph.nodes.filter((node) => node.tone === "player").length;

  return (
    <aside className="reasoning-panel panel" aria-label="Quá trình suy luận">
      <header className="reasoning-header">
        <div>
          <strong>Quá trình suy luận</strong>
          <span>
            {steps.length} quan hệ · {people} nhân vật · {graph.nodes.length - people} CLB
            {paths.length > 0 && ` · đường đi ${Math.min(...paths.map((path) => path.hops))} bước`}
          </span>
        </div>
        <button type="button" aria-label="Đóng quá trình suy luận" title="Đóng" onClick={onClose}><X size={16} /></button>
      </header>
      <FlowGraph
        nodes={graph.nodes}
        edges={graph.edges}
        layout="force"
        ariaLabel="Đồ thị con mà câu trả lời dựa vào"
        height={380}
        edgeLength={Math.min(280, 110 + 9 * steps.length)}
        onEdgeClick={setSelected}
        legend={<FlowLegend items={[
          { color: colors.player, label: "Nhân vật" },
          { color: colors.club, label: "Câu lạc bộ" },
          { color: colors.edge.person, label: "Quan hệ có nguồn", line: true },
          ...(graph.edges.some((edge) => edge.dashed) ? [{ color: colors.edge.neutral, label: "Trên đường đi, chưa có nguồn", line: true }] : []),
        ]} />}
      />
      <ol className="reasoning-steps">
        {steps.map((step) => (
          <li key={step.id} className={step.id === selected ? "selected" : undefined}>
            <button type="button" onClick={() => setSelected(step.id === selected ? null : step.id)}>
              <span><b>{step.source.name}</b> {relationLabel(step.relation).toLowerCase()} <b>{step.target.name}</b></span>
              <small>{[step.years, step.citations.map((number) => `[${number}]`).join(" ")].filter(Boolean).join(" · ")}</small>
            </button>
            {step.id === picked?.id && step.citations.map((number) => {
              const source = sources.get(number);
              return source && (
                <a key={number} href={source.url} target="_blank" rel="noreferrer">
                  <span>[{number}] {source.sentence}</span>
                  <ArrowSquareOut size={14} />
                </a>
              );
            })}
          </li>
        ))}
      </ol>
    </aside>
  );
}
