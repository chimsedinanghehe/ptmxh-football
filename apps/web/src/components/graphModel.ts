import { relationLabel } from "../displayLabels";
import type { CommunityGraphResponse, EntitySummary, ExpandResponse, GraphEdge, GraphResponse } from "../types";
import type { GraphRole } from "./graphTheme";

export type ExplorerNode = {
  id: string;
  label: string;
  kind: string;
  role: GraphRole;
  center: boolean;
  nucleus: boolean;
};

export type ExplorerEdge = { id: string; source: string; target: string; label: string };

/** One double-click: which node was opened and what it brought onto the canvas. */
export type Expansion = { parentId: string; addedNodeIds: string[]; remaining: number };

export type ExplorerState = {
  nodes: ReadonlyMap<string, ExplorerNode>;
  edges: ReadonlyMap<string, ExplorerEdge>;
  hidden: ReadonlySet<string>;
  expansions: readonly Expansion[];
};

export type Explorer = { current: ExplorerState; past: readonly ExplorerState[] };

export type ExplorerAction =
  | { type: "reset"; graph: GraphResponse | CommunityGraphResponse }
  | { type: "expanded"; parentId: string; response: ExpandResponse }
  | { type: "hide"; nodeId: string }
  | { type: "collapse"; parentId: string }
  | { type: "undo" };

export function displayRole(kind: string, roles: string[]): GraphRole {
  if (kind === "Club") return "club";
  return (["coach", "agent", "player"] as const).find((role) => roles.includes(role)) ?? "person";
}

function toNode(data: EntitySummary, center = false, nucleus = false): ExplorerNode {
  return {
    id: data.entity_id,
    label: data.name,
    kind: data.entity_type,
    role: displayRole(data.entity_type, data.roles),
    center,
    nucleus,
  };
}

function toEdge(edge: GraphEdge): ExplorerEdge {
  return { id: edge.edge_id, source: edge.source_id, target: edge.target_id, label: relationLabel(edge.relation_type) };
}

export function fromGraph(graph: GraphResponse | CommunityGraphResponse): ExplorerState {
  return {
    nodes: new Map(graph.nodes.map((node) => [
      node.data.entity_id,
      toNode(node.data, "is_center" in node && node.is_center, "is_nucleus" in node && node.is_nucleus),
    ])),
    edges: new Map(graph.edges.map((edge) => [edge.edge_id, toEdge(edge)])),
    hidden: new Set(),
    expansions: [],
  };
}

function withoutNodes(state: ExplorerState, removed: ReadonlySet<string>): ExplorerState {
  return {
    nodes: new Map([...state.nodes].filter(([id]) => !removed.has(id))),
    edges: new Map([...state.edges].filter(([, edge]) => !removed.has(edge.source) && !removed.has(edge.target))),
    hidden: new Set([...state.hidden].filter((id) => !removed.has(id))),
    expansions: state.expansions
      .filter((expansion) => !removed.has(expansion.parentId))
      .map((expansion) => ({
        ...expansion,
        addedNodeIds: expansion.addedNodeIds.filter((id) => !removed.has(id)),
      })),
  };
}

function step(state: ExplorerState, action: Exclude<ExplorerAction, { type: "reset" | "undo" }>): ExplorerState {
  switch (action.type) {
    case "expanded": {
      const { response, parentId } = action;
      const added = response.nodes.map((node) => node.data.entity_id).filter((id) => !state.nodes.has(id));
      return {
        nodes: new Map([...state.nodes, ...response.nodes.map((node) => [node.data.entity_id, toNode(node.data)] as const)]),
        edges: new Map([...state.edges, ...response.edges.map((edge) => [edge.edge_id, toEdge(edge)] as const)]),
        hidden: state.hidden,
        expansions: [...state.expansions, { parentId, addedNodeIds: added, remaining: response.remaining }],
      };
    }
    case "hide":
      return { ...state, hidden: new Set([...state.hidden, action.nodeId]) };
    case "collapse": {
      // Remove what this node brought in, and everything those nodes brought in after it.
      const removed = new Set<string>();
      const queue = [action.parentId];
      while (queue.length) {
        const parent = queue.pop()!;
        for (const expansion of state.expansions) {
          if (expansion.parentId !== parent) continue;
          for (const id of expansion.addedNodeIds) {
            if (!removed.has(id) && !state.nodes.get(id)?.center) {
              removed.add(id);
              queue.push(id);
            }
          }
        }
      }
      const next = withoutNodes(state, removed);
      return { ...next, expansions: next.expansions.filter((expansion) => expansion.parentId !== action.parentId) };
    }
  }
}

export function explorerReducer(explorer: Explorer, action: ExplorerAction): Explorer {
  switch (action.type) {
    case "reset":
      return { current: fromGraph(action.graph), past: [] };
    case "undo":
      return explorer.past.length
        ? { current: explorer.past[explorer.past.length - 1], past: explorer.past.slice(0, -1) }
        : explorer;
    default:
      return { current: step(explorer.current, action), past: [...explorer.past, explorer.current] };
  }
}

/** What the server should not send back: everything the client knows, hidden nodes included. */
export const knownNodeIds = (state: ExplorerState) => [...state.nodes.keys()];

/** Hidden neighbors left after this node's last expansion; undefined if it was never expanded. */
export function remainingAfter(state: ExplorerState, nodeId: string): number | undefined {
  return [...state.expansions].reverse().find((expansion) => expansion.parentId === nodeId)?.remaining;
}

export const hasExpanded = (state: ExplorerState, nodeId: string) =>
  state.expansions.some((expansion) => expansion.parentId === nodeId && expansion.addedNodeIds.length > 0);
