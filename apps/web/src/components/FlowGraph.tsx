import { ArrowsOutSimple, MagnifyingGlass, Minus, Plus } from "@phosphor-icons/react";
import cytoscape, { type Core, type ElementDefinition } from "cytoscape";
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { useIsDarkTheme } from "./graphTheme";

/**
 * A small directed flow graph: communities joined by player moves, or clubs and players in one flow.
 * Node colour is the net balance of moves (blue receives, red sends, grey balanced); edge colour is
 * the direction relative to the hovered or centred node. Identity is carried by labels, not hue.
 */
export type FlowTone = "import2" | "import1" | "balanced" | "export1" | "export2" | "club" | "player";
export type EdgeTone = "neutral" | "in" | "out" | "person";

export type FlowGraphNode = {
  id: string;
  label: string;
  diameter: number;
  tone: FlowTone;
  /** Plain text; lines separated by "\n". */
  tooltip: string;
  position?: { x: number; y: number };
  /** Draws a heavier ring, for the community in focus. */
  ring?: boolean;
};

export type FlowGraphEdge = {
  id: string;
  source: string;
  target: string;
  label?: string;
  width: number;
  tone: EdgeTone;
  tooltip: string;
  /** Defaults to true; an undirected edge has no arrow and keeps its colour on hover. */
  directed?: boolean;
  dashed?: boolean;
};

type Colors = Record<FlowTone, string> & {
  text: string;
  textBackground: string;
  ring: string;
  edge: Record<EdgeTone, string>;
};

// Blue/red arms of a diverging scale with a grey midpoint; each mode has its own steps.
const LIGHT: Colors = {
  import2: "#1b64be", import1: "#84b9f3", balanced: "#c4ccd3", export1: "#f3a3a3", export2: "#c93a3b",
  club: "#4b7395", player: "#14a3a2",
  text: "#1d2b36", textBackground: "#ffffff", ring: "#0f1d26",
  edge: { neutral: "#8fa2b1", in: "#257de0", out: "#ec4647", person: "#14a3a2" },
};
const DARK: Colors = {
  import2: "#6aabf1", import1: "#1f5ea8", balanced: "#4a5560", export1: "#9c4142", export2: "#eb6263",
  club: "#567c9b", player: "#22b9b8",
  text: "#c9d4df", textBackground: "#101a24", ring: "#eef5f7",
  edge: { neutral: "#5d7487", in: "#338ced", out: "#eb6263", person: "#22b9b8" },
};

export const toneColors = (dark: boolean) => (dark ? DARK : LIGHT);

const foldText = (text: string) => text.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();

function buildStyle(colors: Colors): cytoscape.StylesheetJson {
  return [
    {
      selector: "node",
      style: {
        width: "data(diameter)",
        height: "data(diameter)",
        "background-color": "data(color)",
        "border-width": 1.5,
        "border-color": colors.textBackground,
        label: "data(label)",
        color: colors.text,
        "font-size": 13,
        "font-weight": 600,
        "text-wrap": "wrap",
        "text-max-width": "150px",
        "text-valign": "bottom",
        "text-margin-y": 5,
        "text-background-color": colors.textBackground,
        "text-background-opacity": 0.82,
        "text-background-padding": "2px",
        "text-background-shape": "roundrectangle",
      },
    },
    { selector: "node[?ring]", style: { "border-width": 3.5, "border-color": colors.ring } },
    {
      selector: "edge",
      style: {
        width: "data(width)",
        "line-color": "data(color)",
        "target-arrow-color": "data(color)",
        "target-arrow-shape": "triangle",
        "arrow-scale": 0.9,
        "curve-style": "bezier",
        "control-point-step-size": 46,
        opacity: 0.8,
        label: "data(label)",
        "font-size": 11,
        "font-weight": 700,
        color: colors.text,
        "text-background-color": colors.textBackground,
        "text-background-opacity": 0.9,
        "text-background-padding": "2px",
        "text-background-shape": "roundrectangle",
      },
    },
    { selector: "edge[!directed]", style: { "target-arrow-shape": "none" } },
    { selector: "edge[?dashed]", style: { "line-style": "dashed", "line-dash-pattern": [6, 4] } },
    { selector: ".faded", style: { opacity: 0.12 } },
    { selector: "edge.lit", style: { opacity: 1, "z-index": 10 } },
    { selector: "edge.lit-in[?directed]", style: { "line-color": colors.edge.in, "target-arrow-color": colors.edge.in } },
    { selector: "edge.lit-out[?directed]", style: { "line-color": colors.edge.out, "target-arrow-color": colors.edge.out } },
    { selector: "node.found", style: { "border-width": 4, "border-color": colors.ring } },
  ];
}

type FlowGraphProps = {
  nodes: FlowGraphNode[];
  edges: FlowGraphEdge[];
  layout: "force" | "preset";
  ariaLabel: string;
  onNodeClick?: (id: string) => void;
  onEdgeClick?: (id: string) => void;
  summary?: ReactNode;
  legend?: ReactNode;
  searchable?: boolean;
  height?: number;
  /** Ideal length of the lightest edge in the force layout; heavier edges are pulled shorter. */
  edgeLength?: number;
};

export function FlowGraph({
  nodes, edges, layout, ariaLabel, onNodeClick, onEdgeClick, summary, legend, searchable = false, height = 520, edgeLength = 150,
}: FlowGraphProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const tooltipRef = useRef<HTMLDivElement>(null);
  const graphRef = useRef<Core | null>(null);
  const dark = useIsDarkTheme();
  const [query, setQuery] = useState("");
  const handlers = useRef({ onNodeClick, onEdgeClick });
  useLayoutEffect(() => {
    handlers.current = { onNodeClick, onEdgeClick };
  });

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const colors = toneColors(dark);
    const elements: ElementDefinition[] = [
      ...nodes.map((node, index) => ({
        group: "nodes" as const,
        data: { ...node, color: colors[node.tone], ring: node.ring ? 1 : 0 },
        position: node.position ?? {
          x: 300 * Math.cos((2 * Math.PI * index) / nodes.length),
          y: 300 * Math.sin((2 * Math.PI * index) / nodes.length),
        },
      })),
      ...edges.map((edge) => ({
        group: "edges" as const,
        data: { ...edge, label: edge.label ?? "", color: colors.edge[edge.tone], directed: edge.directed === false ? 0 : 1, dashed: edge.dashed ? 1 : 0 },
      })),
    ];
    const instance = cytoscape({
      container,
      elements,
      layout: { name: "preset" },
      style: buildStyle(colors),
      minZoom: 0.2,
      maxZoom: 3,
      wheelSensitivity: 0.2,
      boxSelectionEnabled: false,
      autoungrabify: layout === "preset",
      autounselectify: true,
    });
    graphRef.current = instance;
    if (layout === "force") {
      const maxMoves = Math.max(1, ...edges.map((edge) => edge.width));
      instance.layout({
        name: "cose",
        animate: false,
        randomize: false,
        padding: 30,
        nodeRepulsion: () => 260_000,
        idealEdgeLength: (edge: cytoscape.EdgeSingular) => edgeLength - 0.4 * edgeLength * (Number(edge.data("width")) / maxMoves),
        edgeElasticity: () => 120,
        gravity: 1.2,
        componentSpacing: 60,
        numIter: 2000,
        nodeDimensionsIncludeLabels: true,
      } as cytoscape.LayoutOptions).run();
    }
    instance.fit(undefined, 36);
    // Labels keep a readable on-screen size when the graph is zoomed out to fit.
    const scaleLabels = () => {
      const scale = 1 / Math.min(1, instance.zoom());
      instance.style()
        .selector("node").style({ "font-size": 13 * scale, "text-max-width": `${150 * scale}px`, "text-margin-y": 5 * scale })
        .selector("edge").style({ "font-size": 11 * scale })
        .update();
    };
    scaleLabels();
    instance.on("zoom", scaleLabels);

    const tooltip = tooltipRef.current;
    const show = (event: cytoscape.EventObject) => {
      if (!tooltip) return;
      tooltip.textContent = String(event.target.data("tooltip") ?? "");
      tooltip.hidden = false;
      move(event);
    };
    const move = (event: cytoscape.EventObject) => {
      if (!tooltip || tooltip.hidden) return;
      const rect = (container.parentElement ?? container).getBoundingClientRect();
      const original = event.originalEvent;
      if (!(original instanceof MouseEvent)) return;
      const x = original.clientX - rect.left + 14;
      const y = original.clientY - rect.top + 14;
      tooltip.style.left = `${Math.min(x, rect.width - tooltip.offsetWidth - 8)}px`;
      tooltip.style.top = `${Math.min(y, rect.height - tooltip.offsetHeight - 8)}px`;
    };
    const hide = () => {
      if (tooltip) tooltip.hidden = true;
      instance.elements().removeClass("faded lit lit-in lit-out");
    };
    instance.on("mouseover", "node", (event) => {
      const node = event.target as cytoscape.NodeSingular;
      const linked = node.connectedEdges();
      instance.elements().addClass("faded");
      node.removeClass("faded");
      linked.removeClass("faded").addClass("lit");
      linked.connectedNodes().removeClass("faded");
      node.incomers("edge").addClass("lit-in");
      node.outgoers("edge").addClass("lit-out");
      show(event);
    });
    instance.on("mouseover", "edge", (event) => {
      const edge = event.target as cytoscape.EdgeSingular;
      instance.elements().addClass("faded");
      edge.removeClass("faded").addClass("lit");
      edge.connectedNodes().removeClass("faded");
      show(event);
    });
    instance.on("mousemove", "node, edge", move);
    instance.on("mouseout", "node, edge", hide);
    instance.on("tap", "node", (event) => handlers.current.onNodeClick?.(event.target.id()));
    instance.on("tap", "edge", (event) => handlers.current.onEdgeClick?.(event.target.id()));
    const clickable = (selector: string, enabled: () => boolean) => {
      instance.on("mouseover", selector, () => { if (enabled()) container.style.cursor = "pointer"; });
      instance.on("mouseout", selector, () => { container.style.cursor = ""; });
    };
    clickable("node", () => Boolean(handlers.current.onNodeClick));
    clickable("edge", () => Boolean(handlers.current.onEdgeClick));

    const resize = new ResizeObserver(() => instance.resize());
    resize.observe(container);
    return () => {
      resize.disconnect();
      instance.destroy();
      graphRef.current = null;
    };
  }, [nodes, edges, layout, dark, edgeLength]);

  const zoomBy = (factor: number) => {
    const instance = graphRef.current;
    if (!instance) return;
    instance.zoom({ level: instance.zoom() * factor, renderedPosition: { x: instance.width() / 2, y: instance.height() / 2 } });
  };
  const find = () => {
    const instance = graphRef.current;
    const needle = foldText(query.trim());
    if (!instance || !needle) return;
    instance.nodes().removeClass("found");
    const match = instance.nodes().filter((node) => foldText(String(node.data("label"))).includes(needle));
    if (match.nonempty()) {
      match.addClass("found");
      instance.animate({ center: { eles: match }, zoom: Math.max(instance.zoom(), 1) }, { duration: 250 });
    }
  };

  return (
    <div className="graph-shell flow-graph">
      <div className="graph-toolbar">
        <div className="graph-summary">{summary}</div>
        {searchable && (
          <label className="graph-search">
            <MagnifyingGlass size={14} aria-hidden="true" />
            <input
              type="search"
              value={query}
              placeholder="Tìm nhóm (Enter)"
              aria-label="Tìm node trong đồ thị"
              onChange={(event) => setQuery(event.target.value)}
              onKeyDown={(event) => { if (event.key === "Enter") find(); }}
            />
          </label>
        )}
        <div className="graph-actions" aria-label="Điều khiển đồ thị">
          <button type="button" title="Thu nhỏ" aria-label="Thu nhỏ" onClick={() => zoomBy(0.8)}><Minus size={15} /></button>
          <button type="button" title="Phóng to" aria-label="Phóng to" onClick={() => zoomBy(1.25)}><Plus size={15} /></button>
          <button type="button" className="graph-fit-button" aria-label="Đặt lại góc nhìn" onClick={() => {
            graphRef.current?.nodes().removeClass("found");
            graphRef.current?.fit(undefined, 36);
          }}>
            <ArrowsOutSimple size={16} /> Đặt lại
          </button>
        </div>
      </div>
      {legend && <div className="graph-legend flow-legend">{legend}</div>}
      <div ref={containerRef} className="graph-canvas" style={{ height }} role="img" aria-label={ariaLabel} />
      <div ref={tooltipRef} className="graph-tooltip flow-tooltip" hidden />
    </div>
  );
}

/** Legend swatches for the node and edge colours. */
export function FlowLegend({ items }: { items: Array<{ color: string; label: string; line?: boolean }> }) {
  return (
    <div>
      {items.map((item) => (
        <span key={item.label} className="graph-legend-item">
          <i className={item.line ? "flow-legend-line" : undefined} style={{ background: item.color, borderColor: item.color }} />
          {item.label}
        </span>
      ))}
    </div>
  );
}
