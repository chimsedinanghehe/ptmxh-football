from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import networkx as nx
from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from football_kg.analysis.communities import leiden
from football_kg.models.entity import Entity
from football_kg.models.relation import Relation
from football_kg.snapshot import resolve_snapshot_dir, validate_snapshot
from football_kg.storage.parquet_store import read_table, write_table


ANALYTICS_VERSION = "1.0.0"
PROJECTION_NAME = "accepted_entity_graph"
SMALL_WORLD_BASELINE = "degree_preserving_connected_double_edge_swap"
SMALL_WORLD_SWAP_MULTIPLIER = 5


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class NodeMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str
    entity_id: str
    projection: str = PROJECTION_NAME
    degree: int = Field(ge=0)
    degree_centrality: float = Field(ge=0)
    pagerank: float = Field(ge=0)
    core_number: int = Field(ge=0)
    community_core_number: int = Field(default=0, ge=0)
    community_id: str
    community_size: int = Field(ge=1)
    community_modularity: float = Field(
        validation_alias=AliasChoices("community_modularity", "louvain_modularity")
    )


class AnalyticsManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    analytics_version: str = ANALYTICS_VERSION
    snapshot_id: str
    generated_at: str
    status: str = "ready"
    weighted: bool = False
    projection: dict[str, Any]
    algorithms: dict[str, dict[str, Any]]
    community_count: int = Field(ge=0)
    modularity: float
    small_world: dict[str, float | int | bool | str] = Field(default_factory=dict)
    node_metrics_sha256: str


def calculate_small_world_metrics(
    graph: nx.Graph, *, seed: int = 42
) -> dict[str, float | int | bool | str]:
    """Compare the giant component with a connected, degree-preserving null model."""
    if graph.number_of_nodes() < 2 or graph.number_of_edges() == 0:
        return {"is_small_world": False, "giant_component_nodes": graph.number_of_nodes()}
    giant_nodes = max(nx.connected_components(graph), key=len)
    giant = graph.subgraph(giant_nodes).copy()
    n = giant.number_of_nodes()
    m = giant.number_of_edges()
    average_path = float(nx.average_shortest_path_length(giant))
    diameter = int(nx.diameter(giant))
    clustering = float(nx.average_clustering(giant))
    baseline_graph = giant.copy()
    requested_swaps = SMALL_WORLD_SWAP_MULTIPLIER * m
    successful_swaps = 0
    if n >= 4 and m >= 2:
        try:
            successful_swaps = int(
                nx.connected_double_edge_swap(
                    baseline_graph,
                    nswap=requested_swaps,
                    seed=seed,
                )
            )
        except nx.NetworkXAlgorithmError:
            # Some very small or highly constrained graphs have no valid swap.
            # Their unchanged copy is still degree- and connectivity-preserving.
            successful_swaps = 0
    baseline_path = float(nx.average_shortest_path_length(baseline_graph))
    baseline_clustering = float(nx.average_clustering(baseline_graph))
    sigma = (
        (clustering / baseline_clustering) / (average_path / baseline_path)
        if baseline_clustering > 0 and average_path > 0
        else 0.0
    )
    return {
        "giant_component_nodes": n,
        "giant_component_edges": m,
        "average_shortest_path": average_path,
        "diameter": diameter,
        "clustering_coefficient": clustering,
        "baseline_model": SMALL_WORLD_BASELINE,
        "baseline_seed": seed,
        "baseline_requested_swaps": requested_swaps,
        "baseline_successful_swaps": successful_swaps,
        "baseline_nodes": baseline_graph.number_of_nodes(),
        "baseline_edges": baseline_graph.number_of_edges(),
        "baseline_average_shortest_path": baseline_path,
        "baseline_clustering_coefficient": baseline_clustering,
        # Backward-compatible aliases for existing consumers.
        "random_average_shortest_path": baseline_path,
        "random_clustering_coefficient": baseline_clustering,
        "small_world_sigma": float(sigma),
        "is_small_world": bool(sigma > 1.0),
    }


def build_projections(
    entities: list[Entity], relations: list[Relation]
) -> tuple[nx.DiGraph, nx.Graph]:
    """Build unweighted directed and undirected views of the accepted entity graph."""
    node_ids = [entity.entity_id for entity in entities]
    directed = nx.DiGraph(name=f"{PROJECTION_NAME}_directed")
    undirected = nx.Graph(name=f"{PROJECTION_NAME}_undirected")
    directed.add_nodes_from(node_ids)
    undirected.add_nodes_from(node_ids)
    for relation in relations:
        directed.add_edge(relation.source_id, relation.target_id)
        undirected.add_edge(relation.source_id, relation.target_id)
    return directed, undirected


def pagerank_unweighted(
    graph: nx.DiGraph,
    *,
    alpha: float = 0.85,
    max_iter: int = 200,
    tol: float = 1.0e-8,
) -> dict[str, float]:
    """Compute PageRank by power iteration without the optional SciPy dependency."""
    if not 0.0 <= alpha < 1.0:
        raise ValueError("alpha must be in [0, 1)")
    if max_iter < 1 or tol <= 0:
        raise ValueError("max_iter and tol must be positive")
    node_count = graph.number_of_nodes()
    if node_count == 0:
        return {}

    nodes = list(graph)
    uniform = 1.0 / node_count
    scores = dict.fromkeys(nodes, uniform)
    out_degree = dict(graph.out_degree())
    dangling_nodes = [node for node, degree in out_degree.items() if degree == 0]

    for _ in range(max_iter):
        previous = scores
        scores = dict.fromkeys(nodes, 0.0)
        dangling_share = alpha * sum(previous[node] for node in dangling_nodes) * uniform
        teleport = (1.0 - alpha) * uniform
        for node in nodes:
            degree = out_degree[node]
            if degree:
                contribution = alpha * previous[node] / degree
                for neighbor in graph.successors(node):
                    scores[neighbor] += contribution
        for node in nodes:
            scores[node] += dangling_share + teleport
        error = sum(abs(scores[node] - previous[node]) for node in nodes)
        if error < node_count * tol:
            return scores
    raise nx.PowerIterationFailedConvergence(max_iter)


def calculate_node_metrics(
    entities: list[Entity],
    relations: list[Relation],
    snapshot_id: str,
    *,
    seed: int = 42,
    resolution: float = 1.0,
) -> tuple[list[NodeMetrics], dict[str, Any]]:
    directed, undirected = build_projections(entities, relations)
    degree_centrality = nx.degree_centrality(undirected)
    pagerank = pagerank_unweighted(
        undirected.to_directed(),
        alpha=0.85,
        max_iter=200,
        tol=1.0e-8,
    )
    core_numbers = nx.core_number(undirected) if undirected.number_of_nodes() else {}
    communities, modularity = leiden(
        undirected,
        seed=seed,
        resolution=resolution,
        weight=None,
    )
    small_world = calculate_small_world_metrics(undirected, seed=seed)
    ordered_communities = sorted(
        (set(group) for group in communities),
        key=lambda group: min(group) if group else "",
    )
    community_by_node: dict[str, tuple[str, int]] = {}
    community_core_numbers: dict[str, int] = {}
    for index, community in enumerate(ordered_communities, start=1):
        community_id = f"community:{index:04d}"
        community_graph = undirected.subgraph(community)
        local_cores = nx.core_number(community_graph) if community_graph.number_of_nodes() else {}
        for entity_id in community:
            community_by_node[entity_id] = (community_id, len(community))
            community_core_numbers[entity_id] = int(local_cores.get(entity_id, 0))

    metrics = []
    for entity in sorted(entities, key=lambda item: item.entity_id):
        community_id, community_size = community_by_node[entity.entity_id]
        metrics.append(
            NodeMetrics(
                snapshot_id=snapshot_id,
                entity_id=entity.entity_id,
                degree=int(undirected.degree(entity.entity_id)),
                degree_centrality=float(degree_centrality.get(entity.entity_id, 0.0)),
                pagerank=float(pagerank.get(entity.entity_id, 0.0)),
                core_number=int(core_numbers.get(entity.entity_id, 0)),
                community_core_number=community_core_numbers.get(entity.entity_id, 0),
                community_id=community_id,
                community_size=community_size,
                community_modularity=float(modularity),
            )
        )
    projection = {
        "name": PROJECTION_NAME,
        "nodes": undirected.number_of_nodes(),
        "source_relations": len(relations),
        "directed_edges": directed.number_of_edges(),
        "undirected_edges": undirected.number_of_edges(),
        "parallel_relations_collapsed": len(relations) - directed.number_of_edges(),
        "self_loops": nx.number_of_selfloops(undirected),
    }
    summary = {
        "projection": projection,
        "community_count": len(ordered_communities),
        "modularity": float(modularity),
        "small_world": small_world,
    }
    return metrics, summary


def run_analytics_batch(
    snapshot_path: str | Path = "data/snapshots",
    *,
    seed: int = 42,
    resolution: float = 1.0,
) -> AnalyticsManifest:
    snapshot_dir = resolve_snapshot_dir(snapshot_path)
    snapshot = validate_snapshot(snapshot_dir)
    metrics, summary = calculate_node_metrics(
        snapshot.entities,
        snapshot.relations,
        snapshot.manifest.snapshot_id,
        seed=seed,
        resolution=resolution,
    )
    metrics_path = write_table(
        metrics,
        snapshot_dir / "node_metrics.parquet",
        model=NodeMetrics,
    )
    manifest = AnalyticsManifest(
        snapshot_id=snapshot.manifest.snapshot_id,
        generated_at=_utc_now(),
        projection=summary["projection"],
        algorithms={
            "degree_centrality": {"graph": "undirected", "weight": None},
            "pagerank": {
                "graph": "undirected",
                "weight": None,
                "implementation": "python_power_iteration",
                "alpha": 0.85,
                "max_iter": 200,
                "tol": 1.0e-8,
            },
            "core_number": {"graph": "undirected", "weight": None},
            "leiden": {
                "graph": "undirected",
                "weight": None,
                "seed": seed,
                "resolution": resolution,
                "partition": "RBConfigurationVertexPartition",
                "iterations": -1,
            },
            "small_world": {
                "graph": "undirected_giant_component",
                "baseline": SMALL_WORLD_BASELINE,
                "seed": seed,
                "swap_multiplier": SMALL_WORLD_SWAP_MULTIPLIER,
            },
        },
        community_count=int(summary["community_count"]),
        modularity=float(summary["modularity"]),
        small_world=summary["small_world"],
        node_metrics_sha256=_sha256_file(metrics_path),
    )
    (snapshot_dir / "analytics_manifest.json").write_text(
        json.dumps(manifest.model_dump(mode="json"), ensure_ascii=False, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    return manifest


def load_node_metrics(
    snapshot_path: str | Path,
    *,
    verify_hash: bool = True,
) -> tuple[AnalyticsManifest, dict[str, NodeMetrics]]:
    snapshot_dir = resolve_snapshot_dir(snapshot_path)
    manifest_path = snapshot_dir / "analytics_manifest.json"
    metrics_path = snapshot_dir / "node_metrics.parquet"
    if not manifest_path.is_file() or not metrics_path.is_file():
        raise FileNotFoundError("Snapshot chưa có analytics batch")
    manifest = AnalyticsManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    snapshot = validate_snapshot(snapshot_dir, verify_hashes=False)
    if manifest.snapshot_id != snapshot.manifest.snapshot_id:
        raise ValueError("Analytics không thuộc snapshot hiện tại")
    if verify_hash and _sha256_file(metrics_path) != manifest.node_metrics_sha256:
        raise ValueError("Checksum node_metrics.parquet không khớp")
    rows = read_table(metrics_path, NodeMetrics)
    metrics = {row.entity_id: row for row in rows}
    if len(metrics) != len(rows) or set(metrics) != {item.entity_id for item in snapshot.entities}:
        raise ValueError("node_metrics.parquet không phủ đúng accepted nodes")
    if any(row.snapshot_id != manifest.snapshot_id for row in rows):
        raise ValueError("node_metrics.parquet trộn snapshot_id")
    return manifest, metrics
