import type { StylesheetJson } from "cytoscape";
import type { GraphPalette } from "./graphTheme";

export type StyleParams = {
  nodeCount: number;
  edgeCount: number;
  nodeSize: number;
  dense: boolean;
  denseCommunity: boolean;
  isCommunityGraph: boolean;
  edgeOpacity: number;
  reducedMotion: boolean;
};

export function buildStyle(p: GraphPalette, s: StyleParams): StylesheetJson {
  return [
    {
      selector: "node",
      style: {
        width: s.nodeSize,
        height: s.nodeSize,
        label: "",
        color: p.text,
        "font-family": "Segoe UI Variable, Aptos, sans-serif",
        "font-size": s.nodeCount <= 12 ? 12 : s.nodeCount <= 40 ? 10 : 9,
        "font-weight": 600,
        "text-margin-y": s.nodeCount <= 12 ? 9 : 7,
        "text-valign": "bottom",
        "background-color": p.roles.person.fill,
        "border-color": p.roles.person.border,
        "border-width": 1,
        "text-max-width": s.isCommunityGraph && s.nodeCount <= 12 ? "128px" : "95px",
        "text-wrap": "ellipsis",
        "text-background-color": p.labelBackground,
        "text-background-opacity": 0.92,
        "text-background-padding": "3px",
        "transition-property": "width, height, border-width, underlay-opacity, opacity",
        "transition-duration": s.denseCommunity || s.reducedMotion ? 0 : 180,
      },
    },
    {
      selector: 'node[showLabel = "yes"]',
      style: { label: "data(label)" },
    },
    {
      selector: 'node[role = "player"]',
      style: { "background-color": p.roles.player.fill, "border-color": p.roles.player.border },
    },
    {
      selector: 'node[role = "coach"]',
      style: { "background-color": p.roles.coach.fill, "border-color": p.roles.coach.border },
    },
    {
      selector: 'node[role = "agent"]',
      style: { "background-color": p.roles.agent.fill, "border-color": p.roles.agent.border },
    },
    {
      selector: 'node[role = "club"]',
      style: { "background-color": p.roles.club.fill, "border-color": p.roles.club.border },
    },
    {
      selector: 'node[center = "yes"]',
      style: {
        width: s.nodeSize + (s.dense ? 14 : 12),
        height: s.nodeSize + (s.dense ? 14 : 12),
        label: "data(label)",
        "border-width": s.dense ? 3 : 4,
        "border-color": p.centerBorder,
        "z-index": 10,
      },
    },
    {
      selector: 'node[nucleus = "yes"]',
      style: {
        shape: "diamond",
        width: s.nodeSize + 8,
        height: s.nodeSize + 8,
        "border-color": p.nucleusBorder,
        "border-width": 4,
      },
    },
    {
      selector: "node:selected, node.is-active-node",
      style: {
        width: 38, height: 38, label: "data(label)", "border-width": 3, "border-color": p.focusBorder,
        "underlay-color": p.focusGlow, "underlay-padding": 10,
        "underlay-opacity": 0.18, "underlay-shape": "ellipse",
      },
    },
    {
      selector: "node.is-active-node",
      style: { opacity: 1, "z-index": 10 },
    },
    {
      selector: 'node[center = "yes"]:selected',
      style: { width: s.nodeSize + 18, height: s.nodeSize + 18 },
    },
    {
      selector: "edge",
      style: {
        width: s.dense ? 0.7 : 1.25,
        "line-color": p.edge,
        "target-arrow-color": p.edgeArrow,
        "target-arrow-shape": s.dense ? "none" : "triangle",
        "arrow-scale": 0.75,
        "curve-style": s.dense ? "haystack" : "bezier",
        "haystack-radius": 0.8,
        opacity: s.denseCommunity && s.edgeCount <= 1000 ? 0.4 : s.edgeOpacity,
        "transition-property": "width, line-color, opacity",
        "transition-duration": s.denseCommunity || s.reducedMotion ? 0 : 180,
      },
    },
    { selector: ".is-dimmed", style: { opacity: 0.16 } },
    { selector: ".is-context-dimmed", style: { opacity: 0.055 } },
    {
      selector: "node.is-neighbor",
      style: { opacity: 1, "border-width": 2, "border-color": p.neighborBorder },
    },
    {
      selector: "node.is-path",
      style: { opacity: 1, label: "data(label)", "border-width": 3, "border-color": p.focusBorder },
    },
    {
      selector: "edge.is-path",
      style: { opacity: 1, width: 3, "line-color": p.path, "target-arrow-color": p.path },
    },
    {
      selector: "edge.is-path-step",
      style: { width: 5, "line-color": p.pathStep, "target-arrow-color": p.pathStep },
    },
    {
      selector: "edge.is-related",
      style: {
        opacity: 0.95,
        width: s.dense ? 1.6 : 2,
        "line-color": p.edgeRelated,
        "target-arrow-color": p.edgeRelated,
        "target-arrow-shape": "triangle",
      },
    },
    {
      selector: "node.is-hovered",
      style: {
        opacity: 1,
        label: "data(label)",
        "border-width": 3,
        "underlay-color": p.focusGlow,
        "underlay-padding": 7,
        "underlay-opacity": 0.15,
      },
    },
    { selector: "edge.is-hovered", style: { opacity: 1, width: 3, "line-color": p.edgeHover, "target-arrow-color": p.edgeHover, "target-arrow-shape": "triangle", label: "data(label)", color: p.text, "font-size": 9, "text-background-color": p.labelBackground, "text-background-opacity": 0.95, "text-background-padding": "4px" } },
    {
      selector: "edge:selected",
      style: {
        width: 2.6,
        "line-color": p.edgeSelected,
        "target-arrow-color": p.edgeSelected,
        label: "data(label)",
        color: p.text,
        "font-size": 8,
        "text-background-color": p.labelBackground,
        "text-background-opacity": 0.95,
        "text-background-padding": "4px",
      },
    },
    { selector: ".is-hidden, .is-filtered", style: { display: "none" } },
    { selector: ".is-search-dimmed", style: { opacity: 0.12 } },
    {
      selector: "node.is-match",
      style: {
        opacity: 1,
        label: "data(label)",
        "border-width": 4,
        "border-color": p.focusGlow,
        "z-index": 20,
      },
    },
  ];
}
