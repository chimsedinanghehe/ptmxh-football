import type { Core, EdgeSingular, LayoutOptions, NodeCollection, NodeSingular, Position, SingularAnimationOptionsPos } from "cytoscape";

/** Past this many nodes fcose blocks the page for over a second (300 nodes: ~1.6 s, spiral: ~0.35 s). */
export const FCOSE_NODE_LIMIT = 120;

/** Golden-angle spiral in API order (most important first), a cheap layout for large graphs. */
export function spiralPosition(index: number) {
  const angle = index * Math.PI * (3 - Math.sqrt(5));
  const radius = index === 0 ? 0 : 22 * Math.sqrt(index + 1);
  return { x: radius * Math.cos(angle), y: radius * Math.sin(angle) };
}

/** The cytoscape typings do not know fcose's options, so this is the one place that casts them. */
function fcose(instance: Core, centerId: string | undefined, dense: boolean, extra: Record<string, unknown>) {
  return instance.layout({
    name: "fcose",
    quality: "proof",
    animate: false,
    fit: false,
    packComponents: false,
    nodeDimensionsIncludeLabels: true,
    nodeSeparation: 90,
    nodeRepulsion: () => (dense ? 6000 : 12000),
    idealEdgeLength: (edge: EdgeSingular) =>
      edge.source().id() === centerId || edge.target().id() === centerId ? 160 : dense ? 70 : 110,
    edgeElasticity: () => 0.3,
    gravity: 0.2,
    numIter: 2500,
    ...extra,
  } as unknown as LayoutOptions);
}

/** fcose stacks nodes without edges in a grid beside the graph; spread them on a ring around it instead. */
function ringIsolatedNodes(instance: Core) {
  const isolated = instance.nodes().filter((node) => node.degree(false) === 0);
  if (isolated.empty() || isolated.length === instance.nodes().length) return;
  const box = instance.nodes().difference(isolated).boundingBox();
  const center = { x: (box.x1 + box.x2) / 2, y: (box.y1 + box.y2) / 2 };
  const radius = Math.max(box.w, box.h) / 2 + 70;
  isolated.forEach((node, index) => {
    const angle = -Math.PI / 2 + (2 * Math.PI * index) / isolated.length;
    node.position({ x: center.x + radius * Math.cos(angle), y: center.y + radius * Math.sin(angle) });
  });
}

/** First layout of a freshly loaded graph. */
export function layoutInitial(
  instance: Core,
  { centerId, dense, pathMode }: { centerId?: string; dense: boolean; pathMode: boolean },
) {
  const nodes = instance.nodes();
  if (nodes.length > FCOSE_NODE_LIMIT) {
    nodes.forEach((node, index) => {
      node.position(spiralPosition(index));
    });
    return;
  }
  if (pathMode) {
    instance.layout({
      name: "breadthfirst", animate: false, fit: false, directed: true,
      roots: centerId ? [centerId] : undefined, spacingFactor: 1.35,
    }).run();
    return;
  }
  fcose(instance, centerId, dense, {
    randomize: true,
    fixedNodeConstraint: centerId ? [{ nodeId: centerId, position: { x: 0, y: 0 } }] : undefined,
  }).run();
  ringIsolatedNodes(instance);
}

/** The typings demand both position and renderedPosition; cytoscape needs only one of them. */
const flight = (position: Position) =>
  ({ position, duration: 420, easing: "ease-out-cubic" }) as SingularAnimationOptionsPos;

/**
 * Put freshly expanded nodes on an arc around their parent, facing away from the rest of the graph,
 * then let fcose settle them while every node that was already there stays exactly where it was.
 */
export function layoutAdded(
  instance: Core,
  added: NodeCollection,
  parentId: string,
  { animate, onDone }: { animate: boolean; onDone: () => void },
) {
  const existing = instance.nodes().filter((node) => !added.has(node));
  const parent = instance.getElementById(parentId);
  const box = existing.boundingBox();
  const centroid = { x: (box.x1 + box.x2) / 2, y: (box.y1 + box.y2) / 2 };
  const origin = parent.nonempty() ? { ...parent.position() } : centroid;
  const offset = { x: origin.x - centroid.x, y: origin.y - centroid.y };
  const atCenter = Math.hypot(offset.x, offset.y) < 20;
  const facing = atCenter ? -Math.PI / 2 : Math.atan2(offset.y, offset.x);
  const spread = atCenter ? 2 * Math.PI : Math.PI * 1.2;
  const radius = 110 + added.length * 5;
  added.forEach((node, index) => {
    const angle = facing - spread / 2 + (spread * (index + 0.5)) / added.length;
    node.position({ x: origin.x + radius * Math.cos(angle), y: origin.y + radius * Math.sin(angle) });
  });

  if (existing.empty() || instance.nodes().length > FCOSE_NODE_LIMIT) {
    onDone();
    return;
  }
  const fixed: Array<{ nodeId: string; position: { x: number; y: number } }> = [];
  existing.forEach((node) => {
    fixed.push({ nodeId: node.id(), position: { ...node.position() } });
  });
  fcose(instance, undefined, false, { randomize: false, fixedNodeConstraint: fixed }).run();

  // fcose keeps fixed nodes in place relative to each other but can shift the whole drawing a few
  // units; shift it back so nothing the user already saw moves.
  const anchor = instance.getElementById(fixed[0].nodeId).position();
  const shift = { x: fixed[0].position.x - anchor.x, y: fixed[0].position.y - anchor.y };
  instance.nodes().forEach((node) => {
    const { x, y } = node.position();
    node.position({ x: x + shift.x, y: y + shift.y });
  });

  if (!animate) {
    onDone();
    return;
  }
  // Grow the new nodes out of their parent.
  const flights: Promise<unknown>[] = [];
  added.forEach((node) => {
    const target = { ...node.position() };
    node.position({ ...origin });
    flights.push(node.animation(flight(target)).play().promise());
  });
  void Promise.all(flights).then(onDone);
}

/**
 * After an expansion, zoom out just enough to show the new nodes, around the parent's point on
 * screen, so the node the user double-clicked stays under the pointer. Never pans.
 */
export function keepInView(instance: Core, parent: NodeSingular, added: NodeCollection, animate: boolean) {
  const pad = 36;
  const width = instance.width();
  const height = instance.height();
  if (parent.empty() || parent.removed()) return;
  const anchor = { ...parent.renderedPosition() };
  if (anchor.x < pad || anchor.x > width - pad || anchor.y < pad || anchor.y > height - pad) return;
  let scale = 1;
  added.forEach((node) => {
    const { x, y } = node.renderedPosition();
    const dx = x - anchor.x;
    const dy = y - anchor.y;
    if (dx > 0) scale = Math.min(scale, (width - pad - anchor.x) / dx);
    if (dx < 0) scale = Math.min(scale, (anchor.x - pad) / -dx);
    if (dy > 0) scale = Math.min(scale, (height - pad - anchor.y) / dy);
    if (dy < 0) scale = Math.min(scale, (anchor.y - pad) / -dy);
  });
  if (scale >= 1) return;
  // A node at the edge would need a huge zoom-out to fit everything; cap it so labels stay readable.
  const level = Math.max(instance.minZoom(), instance.zoom() * Math.max(scale, 0.6));
  if (animate) instance.animate({ zoom: { level, renderedPosition: anchor }, duration: 350 });
  else instance.zoom({ level, renderedPosition: anchor });
}

export function fitGraph(instance: Core, isCommunityGraph: boolean) {
  const nodeCount = instance.nodes(":visible").length;
  if (isCommunityGraph) instance.stop(true);
  const padding = isCommunityGraph
    ? Math.min(48, Math.min(instance.width(), instance.height()) * 0.08)
    : nodeCount <= 12 ? 72 : 48;
  instance.fit(instance.elements(":visible"), padding);
  const fitZoomLimit = nodeCount <= 4 ? 1.2 : nodeCount <= 12 ? 1.45 : 2;
  if (instance.zoom() > fitZoomLimit) {
    instance.zoom(fitZoomLimit);
    instance.center(instance.elements(":visible"));
  }
}
