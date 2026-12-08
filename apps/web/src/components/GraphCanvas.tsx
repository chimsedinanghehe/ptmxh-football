import { ArrowsOutSimple, Graph, Minus, Plus } from "@phosphor-icons/react";
import cytoscape, { type Core } from "cytoscape";
import { useEffect, useRef, type ReactNode } from "react";
import type { CommunityGraphResponse, GraphResponse } from "../types";
import { entityTypeLabel, relationLabel, roleLabel } from "../displayLabels";

type GraphCanvasProps = {
  graph: GraphResponse | CommunityGraphResponse;
  onNodeSelect?: (entityId: string) => void;
  selectedNodeId?: string | null;
  onEdgeSelect?: (edgeId: string) => void;
  activePathNodeIds?: string[];
  activePathEdgeIds?: string[];
  footerAction?: ReactNode;
};

function displayRole(kind: string, roles: string[]): string {
  if (kind === "Club") return "club";
  return ["coach", "agent", "player"].find((role) => roles.includes(role)) ?? "person";
}

function radialPositions(graph: GraphResponse): Map<string, { x: number; y: number }> {
  const degree = new Map<string, number>();
  const directNeighbors = new Set<string>();
  for (const edge of graph.edges) {
    degree.set(edge.source_id, (degree.get(edge.source_id) ?? 0) + 1);
    degree.set(edge.target_id, (degree.get(edge.target_id) ?? 0) + 1);
    if (edge.source_id === graph.center_id) directNeighbors.add(edge.target_id);
    if (edge.target_id === graph.center_id) directNeighbors.add(edge.source_id);
  }
  const roleOrder = new Map([
    ["player", 0],
    ["coach", 1],
    ["agent", 2],
    ["club", 3],
    ["person", 4],
  ]);
  const byRoleAndDegree = (left: GraphResponse["nodes"][number], right: GraphResponse["nodes"][number]) => {
    const leftRole = displayRole(left.data.entity_type, left.data.roles);
    const rightRole = displayRole(right.data.entity_type, right.data.roles);
    return (roleOrder.get(leftRole) ?? 9) - (roleOrder.get(rightRole) ?? 9)
      || (degree.get(right.data.entity_id) ?? 0) - (degree.get(left.data.entity_id) ?? 0)
      || left.data.name.localeCompare(right.data.name, "vi");
  };
  const neighbors = graph.nodes
    .filter((node) => node.data.entity_id !== graph.center_id && directNeighbors.has(node.data.entity_id))
    .sort(byRoleAndDegree);
  const others = graph.nodes
    .filter((node) => node.data.entity_id !== graph.center_id && !directNeighbors.has(node.data.entity_id))
    .sort(byRoleAndDegree);
  const nodes = [...neighbors, ...others];
  const radii = nodes.length <= 12
    ? [155]
    : nodes.length <= 32
      ? [145, 245]
      : nodes.length <= 65
        ? [135, 225, 315]
        : [125, 205, 285, 365];
  const positions = new Map<string, { x: number; y: number }>([[graph.center_id, { x: 0, y: 0 }]]);
  let placed = 0;
  for (let ring = 0; ring < radii.length; ring += 1) {
    const remainingRadius = radii.slice(ring).reduce((sum, radius) => sum + radius, 0);
    const count = ring === radii.length - 1
      ? nodes.length - placed
      : Math.round((nodes.length - placed) * radii[ring] / remainingRadius);
    for (let index = 0; index < count; index += 1) {
      const angle = nodes.length === 1
        ? 0
        : -Math.PI / 2 + 2 * Math.PI * (index + (ring % 2) / 2) / count;
      positions.set(nodes[placed + index].data.entity_id, {
        x: radii[ring] * Math.cos(angle),
        y: radii[ring] * Math.sin(angle),
      });
    }
    placed += count;
  }
  return positions;
}

function communityPositions(graph: CommunityGraphResponse) {
  const goldenAngle = Math.PI * (3 - Math.sqrt(5));
  // The API orders nodes by core number, then PageRank. Put higher ranks nearer the center.
  return new Map(graph.nodes.map((node, index) => {
    const angle = index * goldenAngle;
    const radius = index === 0 ? 0 : 22 * Math.sqrt(index + 1);
    return [node.data.entity_id, { x: radius * Math.cos(angle), y: radius * Math.sin(angle) }] as const;
  }));
}

const legendItems = [
  { role: "player", label: "Cầu thủ" },
  { role: "coach", label: "HLV" },
  { role: "agent", label: "Đại diện" },
  { role: "club", label: "CLB" },
  { role: "person", label: "Nhân vật" },
];

function fitGraph(instance: Core, nodeCount: number, isCommunityGraph: boolean) {
  if (isCommunityGraph) instance.stop(true);
  const padding = isCommunityGraph
    ? Math.min(48, Math.min(instance.width(), instance.height()) * 0.08)
    : nodeCount <= 12 ? 72 : 48;
  instance.fit(undefined, padding);
  const fitZoomLimit = nodeCount <= 4 ? 1.2 : nodeCount <= 12 ? 1.45 : 2;
  if (instance.zoom() > fitZoomLimit) {
    instance.zoom(fitZoomLimit);
    instance.center();
  }
}

export function GraphCanvas({
  graph, onNodeSelect, selectedNodeId, onEdgeSelect, activePathNodeIds, activePathEdgeIds, footerAction,
}: GraphCanvasProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const tooltipRef = useRef<HTMLDivElement>(null);
  const graphRef = useRef<Core | null>(null);
  const reducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const controlledSelection = selectedNodeId !== undefined;
  const isCommunityGraph = "community_id" in graph;
  const hasNucleus = graph.nodes.some((node) => "is_nucleus" in node && node.is_nucleus);

  useEffect(() => {
    if (!containerRef.current) return;
    const nodeCount = graph.nodes.length;
    const dense = nodeCount > 45 || graph.edges.length > 160;
    const denseCommunity = isCommunityGraph && dense;
    const isNeighborhoodGraph = "center_id" in graph;
    const positions = denseCommunity
      ? communityPositions(graph)
      : !activePathNodeIds && nodeCount > 1 && isNeighborhoodGraph
        ? radialPositions(graph)
        : null;
    const edgeOpacity = dense ? 0.2 : positions ? 0.5 : 0.72;
    const degrees = new Map<string, number>();
    for (const edge of graph.edges) {
      degrees.set(edge.source_id, (degrees.get(edge.source_id) ?? 0) + 1);
      degrees.set(edge.target_id, (degrees.get(edge.target_id) ?? 0) + 1);
    }
    const nodeSize = nodeCount <= 12 ? 32 : nodeCount <= 45 ? 26 : 20;
    const instance = cytoscape({
      container: containerRef.current,
      minZoom: 0.22,
      maxZoom: 3,
      ...(!isCommunityGraph && { wheelSensitivity: 0.18 }),
      ...(denseCommunity && {
        hideEdgesOnViewport: true,
        pixelRatio: Math.min(window.devicePixelRatio || 1, 1.5),
      }),
      boxSelectionEnabled: false,
      autounselectify: controlledSelection,
      elements: [
        ...graph.nodes.map((node) => ({
          data: {
            id: node.data.entity_id,
            label: node.data.name,
            kind: node.data.entity_type,
            role: displayRole(node.data.entity_type, node.data.roles),
            center: node.is_center ? "yes" : "no",
            nucleus: "is_nucleus" in node && node.is_nucleus ? "yes" : "no",
            core: "community_core_number" in node ? node.community_core_number : 0,
            degree: degrees.get(node.data.entity_id) ?? 0,
              showLabel: node.is_center || nodeCount <= 12 ? "yes" : "no",
          },
        })),
        ...graph.edges.map((edge) => ({
          data: {
            id: edge.edge_id,
            source: edge.source_id,
            target: edge.target_id,
            label: relationLabel(edge.relation_type),
          },
        })),
      ],
      style: [
        {
          selector: "node",
          style: {
            width: nodeSize,
            height: nodeSize,
            label: "",
            color: "#c9d4df",
            "font-family": "Segoe UI Variable, Aptos, sans-serif",
            "font-size": nodeCount <= 12 ? (isCommunityGraph ? 12 : 10) : 9,
            "font-weight": 600,
            "text-margin-y": nodeCount <= 12 ? 9 : 7,
            "text-valign": "bottom",
            "background-color": "#25384a",
            "border-color": "#46627a",
            "border-width": 1,
            "text-max-width": isCommunityGraph && nodeCount <= 12 ? "128px" : "95px",
            "text-wrap": "ellipsis",
            "text-background-color": "#101a24",
            "text-background-opacity": 0.92,
            "text-background-padding": "3px",
            "transition-property": "width, height, border-width, underlay-opacity, opacity",
            "transition-duration": denseCommunity || reducedMotion() ? 0 : 180,
          },
        },
        {
          selector: 'node[showLabel = "yes"]',
          style: { label: "data(label)" },
        },
        {
          selector: 'node[role = "player"]',
          style: { "background-color": "#22b9b8", "border-color": "#83e6e0" },
        },
        {
          selector: 'node[role = "coach"]',
          style: { "background-color": "#c69c65", "border-color": "#e9c392" },
        },
        {
          selector: 'node[role = "agent"]',
          style: { "background-color": "#a38bc7", "border-color": "#cfb9e8" },
        },
        {
          selector: 'node[role = "club"]',
          style: { "background-color": "#567c9b", "border-color": "#96b5cf" },
        },
        {
          selector: 'node[center = "yes"]',
          style: {
            width: nodeSize + (dense ? 14 : 12),
            height: nodeSize + (dense ? 14 : 12),
            label: "data(label)",
            "border-width": dense ? 3 : 4,
            "border-color": "#eef5f7",
            "z-index": 10,
          },
        },
        {
          selector: 'node[nucleus = "yes"]',
          style: {
            shape: "diamond",
            width: nodeSize + 8,
            height: nodeSize + 8,
            "border-color": "#f1c77d",
            "border-width": 4,
          },
        },
        {
          selector: "node:selected, node.is-active-node",
          style: {
            width: 38, height: 38, label: "data(label)", "border-width": 3, "border-color": "#eaf8f7",
            "underlay-color": "#66dfd8", "underlay-padding": 10,
            "underlay-opacity": 0.18, "underlay-shape": "ellipse",
          },
        },
        {
          selector: "node.is-active-node",
          style: { opacity: 1, "z-index": 10 },
        },
        {
          selector: 'node[center = "yes"]:selected',
          style: { width: nodeSize + 18, height: nodeSize + 18 },
        },
        {
          selector: "edge",
          style: {
            width: dense ? 0.7 : 1.25,
            "line-color": "#30465a",
            "target-arrow-color": "#526c82",
            "target-arrow-shape": dense ? "none" : "triangle",
            "arrow-scale": 0.75,
            "curve-style": dense ? "haystack" : "bezier",
            "haystack-radius": 0.8,
            opacity: denseCommunity && graph.edges.length <= 1000 ? 0.4 : edgeOpacity,
            "transition-property": "width, line-color, opacity",
            "transition-duration": denseCommunity || reducedMotion() ? 0 : 180,
          },
        },
        { selector: ".is-dimmed", style: { opacity: 0.16 } },
        { selector: ".is-context-dimmed", style: { opacity: 0.055 } },
        {
          selector: "node.is-neighbor",
          style: { opacity: 1, "border-width": 2, "border-color": "#b6d9da" },
        },
        {
          selector: "node.is-path",
          style: { opacity: 1, label: "data(label)", "border-width": 3, "border-color": "#e9f7f4" },
        },
        {
          selector: "edge.is-path",
          style: { opacity: 1, width: 3, "line-color": "#5ddbd4", "target-arrow-color": "#5ddbd4" },
        },
        {
          selector: "edge.is-path-step",
          style: { width: 5, "line-color": "#b4f6e9", "target-arrow-color": "#b4f6e9" },
        },
        {
          selector: "edge.is-related",
          style: {
            opacity: 0.95,
            width: dense ? 1.6 : 2,
            "line-color": "#78bfc0",
            "target-arrow-color": "#78bfc0",
            "target-arrow-shape": "triangle",
          },
        },
        {
          selector: "node.is-hovered",
          style: {
            opacity: 1,
            label: "data(label)",
            "border-width": 3,
            "underlay-color": "#8fe6dc",
            "underlay-padding": 7,
            "underlay-opacity": 0.15,
          },
        },
        { selector: "edge.is-hovered", style: { opacity: 1, width: 3, "line-color": "#a5eee3", "target-arrow-color": "#a5eee3", "target-arrow-shape": "triangle", label: "data(label)", color: "#eaf7f5", "font-size": 9, "text-background-color": "#101a24", "text-background-opacity": 0.95, "text-background-padding": "4px" } },
        {
          selector: "edge:selected",
          style: {
            width: 2.6,
            "line-color": "#22c7c9",
            "target-arrow-color": "#22c7c9",
            label: "data(label)",
            color: "#d7e6e9",
            "font-size": 8,
            "text-background-color": "#101a24",
            "text-background-opacity": 0.95,
            "text-background-padding": "4px",
          },
        },
      ],
      layout: positions ? {
        name: "preset",
        positions: Object.fromEntries(positions),
        fit: false,
      } : isCommunityGraph && nodeCount > 1 && nodeCount <= 12 ? {
        name: "circle",
        radius: Math.max(105, nodeCount * 14),
        animate: false,
        fit: false,
      } : {
        name: activePathNodeIds ? "breadthfirst" : "cose",
        animate: false,
        fit: false,
        directed: Boolean(activePathNodeIds),
        roots: activePathNodeIds && isNeighborhoodGraph ? [graph.center_id] : undefined,
        spacingFactor: activePathNodeIds ? 1.35 : undefined,
        nodeRepulsion: (node) => node.data("center") === "yes" ? 14000 : 7000,
        idealEdgeLength: (edge) =>
          edge.source().data("center") === "yes" || edge.target().data("center") === "yes" ? 135 : 82,
      },
    });
    fitGraph(instance, nodeCount, isCommunityGraph);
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
    instance.on("tap", "node", (event) => {
      if (!controlledSelection && !reducedMotion()) instance.animate({ center: { eles: event.target }, duration: 220 });
      onNodeSelect?.(event.target.id());
    });
    instance.on("tap", "edge", (event) => onEdgeSelect?.(event.target.id()));
    let resizeFrame = 0;
    let previousWidth = containerRef.current.clientWidth;
    let previousHeight = containerRef.current.clientHeight;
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
        fitGraph(instance, nodeCount, isCommunityGraph);
      });
    });
    resizeObserver.observe(containerRef.current);
    graphRef.current = instance;
    return () => {
      resizeObserver.disconnect();
      window.cancelAnimationFrame(resizeFrame);
      graphRef.current = null;
      if (tooltipRef.current) tooltipRef.current.hidden = true;
      instance.destroy();
    };
  }, [graph, onEdgeSelect, onNodeSelect, controlledSelection, isCommunityGraph]);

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

  const visibleLegendItems = legendItems.filter((item) =>
    graph.nodes.some((node) => displayRole(node.data.entity_type, node.data.roles) === item.role));
  const density = graph.nodes.length <= 12 ? "small" : graph.nodes.length > 45 ? "dense" : "medium";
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

  return (
    <div className={`graph-shell graph-shell-${density}`}>
      <div className="graph-toolbar">
        <div className="graph-summary">
          <Graph size={17} />
          <span><strong>{graph.nodes.length}</strong> thực thể</span>
          <span><strong>{graph.edges.length}</strong> quan hệ</span>
        </div>
        <div className="graph-actions" aria-label="Điều khiển đồ thị">
          <button type="button" title="Thu nhỏ" aria-label="Thu nhỏ" onClick={() => zoomBy(0.8)}>
            <Minus size={15} />
          </button>
          <button type="button" title="Phóng to" aria-label="Phóng to" onClick={() => zoomBy(1.25)}>
            <Plus size={15} />
          </button>
          <button type="button" className="graph-fit-button" aria-label="Vừa khung" onClick={() => {
            const instance = graphRef.current;
            if (instance) fitGraph(instance, graph.nodes.length, isCommunityGraph);
          }}>
            <ArrowsOutSimple size={16} /> Vừa khung
          </button>
        </div>
      </div>
      <div className="graph-legend" aria-label="Chú giải thực thể">
        <div>
          {visibleLegendItems.map((item) => (
            <span className={`graph-legend-item role-${item.role}`} key={item.role}>
              <i aria-hidden="true" /> {item.label}
            </span>
          ))}
          {hasNucleus && <span className="graph-legend-item role-nucleus"><i aria-hidden="true" /> Hạt nhân</span>}
        </div>
        <span className="graph-hint">Rê chuột để tập trung, kéo để di chuyển</span>
      </div>
      <div ref={containerRef} className="graph-canvas" aria-label="Đồ thị quan hệ tương tác" />
      <div ref={tooltipRef} className="graph-tooltip" hidden />
      {(graph.truncated || footerAction) && (
        <div className="graph-notice">
          {graph.truncated && (
            <span>
              {isCommunityGraph
                ? `Đang hiển thị ${graph.nodes.length} trong ${(graph.nucleus_only ? graph.nucleus_size : graph.node_count).toLocaleString("vi-VN")} thực thể.`
                : "Đồ thị đã được giới hạn để giữ hiệu năng."}
            </span>
          )}
          {footerAction}
        </div>
      )}
    </div>
  );
}
