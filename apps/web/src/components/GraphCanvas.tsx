import { ArrowsOutSimple, Graph } from "@phosphor-icons/react";
import cytoscape, { type Core } from "cytoscape";
import { useEffect, useRef } from "react";
import type { CommunityGraphResponse, GraphResponse } from "../types";

type GraphCanvasProps = {
  graph: GraphResponse | CommunityGraphResponse;
  onNodeSelect?: (entityId: string) => void;
  onEdgeSelect?: (edgeId: string) => void;
};

export function GraphCanvas({ graph, onNodeSelect, onEdgeSelect }: GraphCanvasProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const graphRef = useRef<Core | null>(null);

  useEffect(() => {
    if (!containerRef.current) return;
    const instance = cytoscape({
      container: containerRef.current,
      elements: [
        ...graph.nodes.map((node) => ({
          data: {
            id: node.data.entity_id,
            label: node.data.name,
            kind: node.data.entity_type,
            center: node.is_center ? "yes" : "no",
            nucleus: "is_nucleus" in node && node.is_nucleus ? "yes" : "no",
            core: "community_core_number" in node ? node.community_core_number : 0,
          },
        })),
        ...graph.edges.map((edge) => ({
          data: {
            id: edge.edge_id,
            source: edge.source_id,
            target: edge.target_id,
            label: edge.relation_type.replaceAll("_", " "),
          },
        })),
      ],
      style: [
        {
          selector: "node",
          style: {
            width: 30,
            height: 30,
            label: "data(label)",
            color: "#c9d4df",
            "font-family": "Segoe UI Variable, Aptos, sans-serif",
            "font-size": 9,
            "text-margin-y": 7,
            "text-valign": "bottom",
            "background-color": "#25384a",
            "border-color": "#46627a",
            "border-width": 1,
            "text-max-width": "95px",
            "text-wrap": "ellipsis",
          },
        },
        {
          selector: 'node[kind = "Person"]',
          style: { "background-color": "#22c7c9", "border-color": "#8cf1ee" },
        },
        {
          selector: 'node[center = "yes"]',
          style: { width: 42, height: 42, "border-width": 4, "border-color": "#eef5f7" },
        },
        {
          selector: 'node[nucleus = "yes"]',
          style: {
            width: 42,
            height: 42,
            "background-color": "#f1b85b",
            "border-color": "#ffe3a8",
            "border-width": 3,
          },
        },
        {
          selector: "node:selected",
          style: { "border-width": 4, "border-color": "#ffffff" },
        },
        {
          selector: "edge",
          style: {
            width: 1.25,
            "line-color": "#30465a",
            "target-arrow-color": "#526c82",
            "target-arrow-shape": "triangle",
            "curve-style": "bezier",
            opacity: 0.72,
          },
        },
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
      layout: {
        name: "cose",
        animate: false,
        fit: true,
        padding: 36,
        nodeRepulsion: () => 7000,
        idealEdgeLength: () => 82,
      },
    });
    instance.on("tap", "node", (event) => onNodeSelect?.(event.target.id()));
    instance.on("tap", "edge", (event) => onEdgeSelect?.(event.target.id()));
    graphRef.current = instance;
    return () => {
      graphRef.current = null;
      instance.destroy();
    };
  }, [graph, onEdgeSelect, onNodeSelect]);

  return (
    <div className="graph-shell">
      <div className="graph-toolbar">
        <span>
          <Graph size={17} /> {graph.nodes.length} node · {graph.edges.length} edge
        </span>
        <button type="button" onClick={() => graphRef.current?.fit(undefined, 34)}>
          <ArrowsOutSimple size={16} /> Vừa khung
        </button>
      </div>
      <div ref={containerRef} className="graph-canvas" aria-label="Đồ thị quan hệ tương tác" />
      {graph.truncated && (
        <div className="graph-notice">Đồ thị đã được giới hạn để giữ hiệu năng.</div>
      )}
    </div>
  );
}
