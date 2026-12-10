import {
  ArrowCounterClockwise,
  ArrowsInSimple,
  ArrowsOutSimple,
  EyeSlash,
  Graph,
  MagnifyingGlass,
  Minus,
  Plus,
  ShareNetwork,
  X,
} from "@phosphor-icons/react";
import cytoscape, { type Core, type ElementDefinition, type Position } from "cytoscape";
import fcose from "cytoscape-fcose";
import {
  useEffect,
  useLayoutEffect,
  useReducer,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { entityTypeLabel, roleLabel } from "../displayLabels";
import type { CommunityGraphResponse, ExpandResponse, GraphResponse } from "../types";
import { fitGraph, keepInView, layoutAdded, layoutInitial } from "./graphLayout";
import {
  explorerReducer,
  fromGraph,
  hasExpanded,
  knownNodeIds,
  remainingAfter,
  type ExplorerNode,
  type ExplorerState,
} from "./graphModel";
import { buildStyle, type StyleParams } from "./graphStyle";
import { useGraphPalette, type GraphRole } from "./graphTheme";

cytoscape.use(fcose);

type GraphCanvasProps = {
  graph: GraphResponse | CommunityGraphResponse;
  onNodeSelect?: (entityId: string) => void;
  selectedNodeId?: string | null;
  onEdgeSelect?: (edgeId: string) => void;
  activePathNodeIds?: string[];
  activePathEdgeIds?: string[];
  footerAction?: ReactNode;
  /** Fetches neighbors the canvas does not show yet. Without it, nodes cannot be expanded. */
  onExpand?: (entityId: string, knownIds: string[]) => Promise<ExpandResponse>;
};

const legendItems: Array<{ role: GraphRole; label: string }> = [
  { role: "player", label: "Cầu thủ" },
  { role: "coach", label: "HLV" },
  { role: "agent", label: "Đại diện" },
  { role: "club", label: "CLB" },
  { role: "person", label: "Nhân vật" },
];

const reducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const foldText = (text: string) => text.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();

function showsLabel(state: ExplorerState, node: ExplorerNode, labelLimit: number) {
  return node.center || state.nodes.size <= labelLimit || hasExpanded(state, node.id);
}

function nodeData(state: ExplorerState, node: ExplorerNode, labelLimit: number) {
  return {
    id: node.id,
    label: node.label,
    kind: node.kind,
    role: node.role,
    center: node.center ? "yes" : "no",
    nucleus: node.nucleus ? "yes" : "no",
    showLabel: showsLabel(state, node, labelLimit) ? "yes" : "no",
  };
}

function toElements(state: ExplorerState, labelLimit: number): ElementDefinition[] {
  return [
    ...[...state.nodes.values()].map((node) => ({ group: "nodes" as const, data: nodeData(state, node, labelLimit) })),
    ...[...state.edges.values()].map((edge) => ({ group: "edges" as const, data: { ...edge } })),
  ];
}

export function GraphCanvas({
  graph, onNodeSelect, selectedNodeId, onEdgeSelect, activePathNodeIds, activePathEdgeIds, footerAction, onExpand,
}: GraphCanvasProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const tooltipRef = useRef<HTMLDivElement>(null);
  const graphRef = useRef<Core | null>(null);
  const palette = useGraphPalette();
  const paletteRef = useRef(palette);
  const styleParamsRef = useRef<StyleParams | null>(null);
  const positionCache = useRef(new Map<string, Position>());
  const generation = useRef(0);
  const busy = useRef(false);

  const [explorer, dispatch] = useReducer(explorerReducer, graph, (initial) => ({
    current: fromGraph(initial),
    past: [],
  }));
  const [focusId, setFocusId] = useState<string | null>(null);
  const [expanding, setExpanding] = useState<string | null>(null);
  const [notice, setNotice] = useState("");
  const [query, setQuery] = useState("");
  const [hiddenRoles, setHiddenRoles] = useState<ReadonlySet<GraphRole>>(new Set());
  const [loadedGraph, setLoadedGraph] = useState(graph);
  if (loadedGraph !== graph) {
    setLoadedGraph(graph);
    dispatch({ type: "reset", graph });
    setFocusId(null);
    setNotice("");
    setQuery("");
  }

  const isCommunityGraph = "community_id" in graph;
  const controlledSelection = selectedNodeId !== undefined;
  const pathMode = Boolean(activePathNodeIds);
  const labelLimit = isCommunityGraph ? 12 : 40;
  const state = explorer.current;

  // Event handlers registered on the Cytoscape instance read the latest props and state through refs,
  // so new callback identities from the page do not rebuild the canvas and drop expanded nodes.
  const latest = useRef({ explorer, onNodeSelect, onEdgeSelect, onExpand, expand: (_id: string) => {} });

  const expand = async (nodeId: string) => {
    const fetchNeighbors = latest.current.onExpand;
    if (!fetchNeighbors || busy.current) return;
    const startedFor = generation.current;
    const label = latest.current.explorer.current.nodes.get(nodeId)?.label ?? "Node";
    busy.current = true;
    setExpanding(nodeId);
    setNotice("");
    try {
      const response = await fetchNeighbors(nodeId, knownNodeIds(latest.current.explorer.current));
      if (generation.current !== startedFor) return;
      if (response.nodes.length) dispatch({ type: "expanded", parentId: nodeId, response });
      else setNotice(`${label} không còn quan hệ nào chưa hiện.`);
    } catch (cause) {
      if (generation.current === startedFor) {
        setNotice(cause instanceof Error ? cause.message : "Không bung được node này.");
      }
    } finally {
      busy.current = false;
      setExpanding(null);
    }
  };

  useLayoutEffect(() => {
    latest.current = { explorer, onNodeSelect, onEdgeSelect, onExpand, expand };
  });

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    generation.current += 1;
    const initial = latest.current.explorer.current;
    const nodeCount = initial.nodes.size;
    const dense = nodeCount > 45 || initial.edges.size > 160;
    const denseCommunity = isCommunityGraph && dense;
    const centerId = "center_id" in graph ? graph.center_id : undefined;
    const styleParams: StyleParams = {
      nodeCount,
      edgeCount: initial.edges.size,
      nodeSize: nodeCount <= 12 ? 32 : nodeCount <= 45 ? 26 : 20,
      dense,
      denseCommunity,
      isCommunityGraph,
      edgeOpacity: dense ? 0.25 : 0.75,
      reducedMotion: reducedMotion(),
    };
    styleParamsRef.current = styleParams;
    positionCache.current = new Map();
    const instance = cytoscape({
      container,
      minZoom: 0.22,
      maxZoom: 3,
      ...(!isCommunityGraph && { wheelSensitivity: 0.18 }),
      ...(denseCommunity && {
        hideEdgesOnViewport: true,
        pixelRatio: Math.min(window.devicePixelRatio || 1, 1.5),
      }),
      boxSelectionEnabled: false,
      autounselectify: controlledSelection,
      elements: toElements(initial, labelLimit),
      style: buildStyle(paletteRef.current, styleParams),
    });
    layoutInitial(instance, { centerId, dense, pathMode });
    fitGraph(instance, isCommunityGraph);

    let tooltipWidth = 0;
    let tooltipHeight = 0;
    const moveTooltip = (event: cytoscape.EventObject) => {
      const tooltip = tooltipRef.current;
      if (!tooltip || tooltip.hidden) return;
      const original = event.originalEvent;
      const rect = containerRef.current?.parentElement?.getBoundingClientRect();
      if (original instanceof MouseEvent && rect) {
        tooltip.style.left = `${Math.max(8, Math.min(original.clientX - rect.left + 12, rect.width - tooltipWidth - 8))}px`;
        tooltip.style.top = `${Math.max(8, Math.min(original.clientY - rect.top + 12, rect.height - tooltipHeight - 8))}px`;
      }
    };
    const showTooltip = (event: cytoscape.EventObject) => {
      const tooltip = tooltipRef.current;
      if (!tooltip) return;
      const element = event.target;
      tooltip.textContent = element.isNode()
        ? `${element.data("label")} · ${element.data("role") === "person" ? entityTypeLabel(element.data("kind")) : roleLabel(element.data("role"))}`
        : `${element.source().data("label")} → ${element.target().data("label")} · ${element.data("label")}`;
      tooltip.hidden = false;
      tooltipWidth = tooltip.offsetWidth;
      tooltipHeight = tooltip.offsetHeight;
      moveTooltip(event);
    };
    instance.on("mouseover", "node, edge", (event) => {
      const element = event.target;
      instance.batch(() => {
        element.addClass("is-hovered");
        if (element.isNode()) {
          const neighborhood = element.closedNeighborhood();
          if (!denseCommunity) instance.elements().difference(neighborhood).addClass("is-context-dimmed");
          neighborhood.nodes().addClass("is-neighbor");
          element.connectedEdges().addClass("is-related");
        }
      });
      showTooltip(event);
    });
    instance.on("mousemove", "node, edge", moveTooltip);
    // Cytoscape sends no mouseout when the pointer leaves the canvas straight from a node (say, up to
    // the focus bar's buttons), which would leave the graph dimmed and the tooltip stuck.
    const clearHover = () => {
      instance.elements().removeClass("is-hovered is-context-dimmed is-neighbor is-related");
      if (tooltipRef.current) tooltipRef.current.hidden = true;
    };
    container.addEventListener("mouseleave", clearHover);
    instance.on("mouseout", "node, edge", (event) => {
      const element = event.target;
      instance.batch(() => {
        element.removeClass("is-hovered");
        if (element.isNode()) {
          if (!denseCommunity) instance.elements().removeClass("is-context-dimmed");
          const neighborhood = element.closedNeighborhood();
          neighborhood.nodes().removeClass("is-neighbor");
          neighborhood.edges().removeClass("is-related");
        }
      });
      if (tooltipRef.current) tooltipRef.current.hidden = true;
    });
    instance.on("tap", (event) => {
      if (event.target === instance) setFocusId(null);
    });
    instance.on("tap", "node", (event) => {
      const id = event.target.id();
      // No camera move here: panning between the two clicks of a double-click would miss the node.
      setFocusId(id);
      latest.current.onNodeSelect?.(id);
    });
    instance.on("dbltap", "node", (event) => void latest.current.expand(event.target.id()));
    instance.on("tap", "edge", (event) => latest.current.onEdgeSelect?.(event.target.id()));

    let resizeFrame = 0;
    let previousWidth = container.clientWidth;
    let previousHeight = container.clientHeight;
    const resizeObserver = new ResizeObserver(() => {
      const nextWidth = containerRef.current?.clientWidth ?? 0;
      const nextHeight = containerRef.current?.clientHeight ?? 0;
      if (!nextWidth || !nextHeight) return;
      if (Math.abs(nextWidth - previousWidth) < 2 && Math.abs(nextHeight - previousHeight) < 2) return;
      previousWidth = nextWidth;
      previousHeight = nextHeight;
      window.cancelAnimationFrame(resizeFrame);
      resizeFrame = window.requestAnimationFrame(() => {
        instance.resize();
        fitGraph(instance, isCommunityGraph);
      });
    });
    resizeObserver.observe(container);
    graphRef.current = instance;
    return () => {
      container.removeEventListener("mouseleave", clearHover);
      resizeObserver.disconnect();
      window.cancelAnimationFrame(resizeFrame);
      graphRef.current = null;
      if (tooltipRef.current) tooltipRef.current.hidden = true;
      instance.destroy();
    };
  }, [graph, controlledSelection, isCommunityGraph, pathMode, labelLimit]);

  // Bring the canvas in line with the explorer state: expansions add nodes, collapse/undo remove them.
  useEffect(() => {
    const instance = graphRef.current;
    if (!instance) return;
    const cache = positionCache.current;
    let added = instance.collection();
    instance.batch(() => {
      const stale = instance.nodes().filter((node) => !state.nodes.has(node.id()));
      stale.forEach((node) => {
        cache.set(node.id(), { ...node.position() });
      });
      instance.remove(stale);
      instance.remove(instance.edges().filter((edge) => !state.edges.has(edge.id())));
      for (const node of state.nodes.values()) {
        if (instance.getElementById(node.id).nonempty()) continue;
        const position = cache.get(node.id);
        const element = instance.add({ group: "nodes", data: nodeData(state, node, labelLimit), position });
        if (!position) added = added.union(element);
      }
      for (const edge of state.edges.values()) {
        if (instance.getElementById(edge.id).empty()) instance.add({ group: "edges", data: { ...edge } });
      }
      instance.nodes().forEach((element) => {
        const node = state.nodes.get(element.id());
        if (!node) return;
        element.data("showLabel", showsLabel(state, node, labelLimit) ? "yes" : "no");
        element.toggleClass("is-hidden", state.hidden.has(node.id));
      });
    });
    if (added.empty()) return;
    const parentId = state.expansions[state.expansions.length - 1]?.parentId ?? "";
    const animate = !reducedMotion();
    layoutAdded(instance, added, parentId, {
      animate,
      onDone: () => keepInView(instance, instance.getElementById(parentId), added, animate),
    });
  }, [state, labelLimit]);

  useEffect(() => {
    graphRef.current?.nodes().forEach((node) => {
      node.toggleClass("is-filtered", hiddenRoles.has(node.data("role")));
    });
  }, [hiddenRoles, state]);

  useEffect(() => {
    const instance = graphRef.current;
    if (!instance) return;
    const needle = foldText(query.trim());
    instance.batch(() => {
      instance.elements().removeClass("is-match is-search-dimmed");
      if (!needle) return;
      const matches = instance.nodes(":visible").filter((node) => foldText(node.data("label")).includes(needle));
      instance.elements().difference(matches).addClass("is-search-dimmed");
      matches.addClass("is-match");
    });
  }, [query, state]);

  useEffect(() => {
    paletteRef.current = palette;
    const instance = graphRef.current;
    if (instance && styleParamsRef.current) instance.style(buildStyle(palette, styleParamsRef.current));
  }, [palette]);

  useEffect(() => {
    const instance = graphRef.current;
    if (!instance || !controlledSelection) return;
    instance.nodes(".is-active-node").removeClass("is-active-node");
    if (!selectedNodeId) return;
    const selected = instance.getElementById(selectedNodeId);
    selected.addClass("is-active-node");
    instance.stop();
    if (reducedMotion()) instance.center(selected);
    else instance.animate({ center: { eles: selected }, duration: 220 });
  }, [graph, selectedNodeId, controlledSelection]);

  useEffect(() => {
    const instance = graphRef.current;
    if (!instance || !activePathEdgeIds || !activePathNodeIds) return;
    const all = instance.elements();
    all.removeClass("is-path is-dimmed is-path-step");
    all.addClass("is-dimmed");
    for (const id of [...activePathNodeIds, ...activePathEdgeIds]) {
      instance.getElementById(id).removeClass("is-dimmed").addClass("is-path");
    }
    if (reducedMotion()) return;
    const timers: number[] = [];
    activePathEdgeIds.forEach((id, index) => {
      timers.push(window.setTimeout(() => {
        const edge = instance.getElementById(id);
        edge.addClass("is-path-step");
        timers.push(window.setTimeout(() => edge.removeClass("is-path-step"), 200));
      }, index * 170));
    });
    return () => {
      timers.forEach(window.clearTimeout);
    };
  }, [graph, activePathEdgeIds, activePathNodeIds]);

  const focusOn = (nodeId: string) => {
    const instance = graphRef.current;
    const element = instance?.getElementById(nodeId);
    if (!instance || !element || element.empty()) return;
    setFocusId(nodeId);
    if (reducedMotion()) instance.center(element);
    else instance.animate({ center: { eles: element }, zoom: Math.max(instance.zoom(), 1.1), duration: 300 });
    onNodeSelect?.(nodeId);
  };

  const zoomBy = (factor: number) => {
    const instance = graphRef.current;
    if (!instance || !containerRef.current) return;
    if (isCommunityGraph) instance.stop(true);
    const rect = containerRef.current.getBoundingClientRect();
    instance.zoom({
      level: Math.max(instance.minZoom(), Math.min(instance.maxZoom(), instance.zoom() * factor)),
      renderedPosition: { x: rect.width / 2, y: rect.height / 2 },
    });
  };

  const nodes = [...state.nodes.values()];
  const visibleCount = nodes.filter((node) => !state.hidden.has(node.id) && !hiddenRoles.has(node.role)).length;
  const presentRoles = new Set(nodes.map((node) => node.role));
  const legend = legendItems.filter((item) => presentRoles.has(item.role));
  const hasNucleus = nodes.some((node) => node.nucleus);
  // Sized from the loaded graph, not the live node count: a height change mid-exploration would refit the camera.
  const density = graph.nodes.length <= 12 ? "small" : graph.nodes.length > 45 ? "dense" : "medium";
  const focusNode = focusId ? state.nodes.get(focusId) : undefined;
  const remaining = focusNode ? remainingAfter(state, focusNode.id) : undefined;
  const trail = [...new Set(state.expansions.map((expansion) => expansion.parentId))]
    .map((id) => state.nodes.get(id))
    .filter((node): node is ExplorerNode => Boolean(node));
  const matchCount = query.trim()
    ? nodes.filter((node) => !state.hidden.has(node.id) && foldText(node.label).includes(foldText(query.trim()))).length
    : 0;

  return (
    <div className={`graph-shell graph-shell-${density}`}>
      <div className="graph-toolbar">
        <div className="graph-summary">
          <Graph size={17} />
          <span><strong>{visibleCount}</strong> thực thể</span>
          <span><strong>{state.edges.size}</strong> quan hệ</span>
        </div>
        <label className="graph-search">
          <MagnifyingGlass size={14} aria-hidden="true" />
          <input
            type="search"
            value={query}
            placeholder="Tìm trong đồ thị"
            aria-label="Tìm node trong đồ thị"
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key !== "Enter") return;
              const needle = foldText(query.trim());
              const match = nodes.find((node) => !state.hidden.has(node.id) && foldText(node.label).includes(needle));
              if (match) focusOn(match.id);
            }}
          />
          {query.trim() && <small>{matchCount}</small>}
        </label>
        <div className="graph-actions" aria-label="Điều khiển đồ thị">
          <button
            type="button"
            title="Hoàn tác"
            aria-label="Hoàn tác"
            disabled={explorer.past.length === 0}
            onClick={() => dispatch({ type: "undo" })}
          >
            <ArrowCounterClockwise size={15} />
          </button>
          <button type="button" title="Thu nhỏ" aria-label="Thu nhỏ" onClick={() => zoomBy(0.8)}>
            <Minus size={15} />
          </button>
          <button type="button" title="Phóng to" aria-label="Phóng to" onClick={() => zoomBy(1.25)}>
            <Plus size={15} />
          </button>
          <button type="button" className="graph-fit-button" aria-label="Vừa khung" onClick={() => {
            const instance = graphRef.current;
            if (instance) fitGraph(instance, isCommunityGraph);
          }}>
            <ArrowsOutSimple size={16} /> Vừa khung
          </button>
        </div>
      </div>
      <div className="graph-legend" aria-label="Lọc theo loại thực thể">
        <div>
          {legend.map((item) => {
            const off = hiddenRoles.has(item.role);
            return (
              <button
                type="button"
                className={`graph-legend-item${off ? " is-off" : ""}`}
                aria-pressed={!off}
                title={off ? `Hiện ${item.label}` : `Ẩn ${item.label}`}
                key={item.role}
                onClick={() => setHiddenRoles((current) => {
                  const next = new Set(current);
                  if (off) next.delete(item.role);
                  else next.add(item.role);
                  return next;
                })}
              >
                <i
                  aria-hidden="true"
                  style={{ background: palette.roles[item.role].fill, borderColor: palette.roles[item.role].border }}
                /> {item.label}
              </button>
            );
          })}
          {hasNucleus && (
            <span className="graph-legend-item role-nucleus">
              <i aria-hidden="true" style={{ borderColor: palette.nucleusBorder }} /> Hạt nhân
            </span>
          )}
        </div>
        {trail.length > 0 && (
          <nav className="graph-trail" aria-label="Các node đã bung">
            <span>Đã bung</span>
            {trail.map((node) => (
              <button type="button" key={node.id} onClick={() => focusOn(node.id)}>{node.label}</button>
            ))}
          </nav>
        )}
      </div>
      <div className="graph-focusbar" aria-live="polite">
        {focusNode ? (
          <>
            <strong className="graph-focus-name">
              <i aria-hidden="true" style={{ background: palette.roles[focusNode.role].fill }} />
              {focusNode.label}
            </strong>
            {onExpand && (
              <button
                type="button"
                disabled={expanding !== null || remaining === 0}
                onClick={() => void expand(focusNode.id)}
              >
                <ShareNetwork size={15} />
                {expanding === focusNode.id
                  ? "Đang bung..."
                  : remaining === undefined
                    ? "Bung hàng xóm"
                    : remaining === 0
                      ? "Đã hiện hết hàng xóm"
                      : `Bung thêm (còn ${remaining})`}
              </button>
            )}
            {hasExpanded(state, focusNode.id) && (
              <button type="button" onClick={() => dispatch({ type: "collapse", parentId: focusNode.id })}>
                <ArrowsInSimple size={15} /> Thu gọn
              </button>
            )}
            {!focusNode.center && (
              <button
                type="button"
                onClick={() => {
                  dispatch({ type: "hide", nodeId: focusNode.id });
                  setFocusId(null);
                }}
              >
                <EyeSlash size={15} /> Ẩn
              </button>
            )}
            <button type="button" className="graph-focus-close" aria-label="Bỏ chọn" onClick={() => setFocusId(null)}>
              <X size={14} />
            </button>
          </>
        ) : (
          <span className="graph-focus-hint">
            {onExpand ? "Bấm vào một node để chọn, nhấp đúp để bung hàng xóm của nó." : "Bấm vào một node để xem chi tiết."}
          </span>
        )}
        {notice && <span className="graph-focus-notice">{notice}</span>}
      </div>
      <div ref={containerRef} className="graph-canvas" aria-label="Đồ thị quan hệ tương tác" />
      <div ref={tooltipRef} className="graph-tooltip" hidden />
      {((isCommunityGraph && graph.truncated) || footerAction) && (
        <div className="graph-notice">
          {isCommunityGraph && graph.truncated && (
            <span>
              {`Đang hiển thị ${graph.nodes.length} trong ${(graph.nucleus_only ? graph.nucleus_size : graph.node_count).toLocaleString("vi-VN")} thực thể.`}
            </span>
          )}
          {footerAction}
        </div>
      )}
    </div>
  );
}
