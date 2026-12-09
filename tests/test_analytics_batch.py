from pathlib import Path

import pytest
import networkx as nx

from football_kg.analysis.batch import (
    load_node_metrics,
    pagerank_unweighted,
    run_analytics_batch,
)
from football_kg.models.entity import Entity
from football_kg.models.evidence import Evidence
from football_kg.models.relation import Relation
from football_kg.snapshot import build_snapshot
from football_kg.storage.parquet_store import write_table


def _write_graph(root: Path) -> None:
    entities = [
        Entity(entity_id="node:a", entity_type="Person", name="A"),
        Entity(entity_id="node:b", entity_type="Person", name="B"),
        Entity(entity_id="node:c", entity_type="Person", name="C"),
        Entity(entity_id="node:d", entity_type="Club", name="D"),
    ]
    evidence = []
    relations = []
    for index, (source, target) in enumerate(
        [("node:a", "node:b"), ("node:b", "node:c"), ("node:a", "node:c")],
        start=1,
    ):
        item = Evidence(
            source_url=f"https://example.test/{index}",
            sentence=f"Evidence {index}",
            retrieved_at="2026-01-01T00:00:00+00:00",
        )
        evidence.append(item)
        relations.append(
            Relation(
                source_id=source,
                target_id=target,
                relation_type="CONFLICTED_WITH",
                method="rule",
                confidence_tier="rule_high",
                verification_status="accepted",
                evidence_refs=[str(item.evidence_id)],
                source_urls=[item.source_url],
            )
        )
    write_table(entities, root / "nodes.parquet", model=Entity)
    write_table(relations, root / "edges.parquet", model=Relation)
    write_table(evidence, root / "evidence.parquet", model=Evidence)


def test_analytics_batch_writes_unweighted_node_metrics(tmp_path: Path) -> None:
    source = tmp_path / "processed"
    snapshots = tmp_path / "snapshots"
    _write_graph(source)
    snapshot = build_snapshot(source, snapshots)

    manifest = run_analytics_batch(snapshots, seed=42)
    loaded_manifest, metrics = load_node_metrics(snapshots)

    assert manifest.snapshot_id == snapshot.snapshot_id
    assert loaded_manifest.weighted is False
    assert manifest.projection["source_relations"] == 3
    assert set(metrics) == {"node:a", "node:b", "node:c", "node:d"}
    assert metrics["node:a"].degree == 2
    assert metrics["node:a"].core_number == 2
    assert metrics["node:a"].community_core_number == 2
    assert metrics["node:d"].degree == 0
    assert metrics["node:d"].core_number == 0
    assert metrics["node:d"].community_core_number == 0
    assert metrics["node:a"].pagerank == pytest.approx(metrics["node:b"].pagerank)
    assert metrics["node:a"].pagerank == pytest.approx(metrics["node:c"].pagerank)
    assert metrics["node:a"].pagerank > metrics["node:d"].pagerank
    assert sum(item.pagerank for item in metrics.values()) == pytest.approx(1.0)
    assert loaded_manifest.algorithms["pagerank"]["graph"] == "undirected"
    assert loaded_manifest.algorithms["pagerank"]["alpha"] == 0.85
    assert all(item.community_id for item in metrics.values())
    assert all(
        item.community_modularity == pytest.approx(manifest.modularity)
        for item in metrics.values()
    )
    assert manifest.small_world["giant_component_nodes"] == 3
    assert manifest.small_world["average_shortest_path"] > 0
    assert "small_world_sigma" in manifest.small_world
    assert manifest.small_world["baseline_model"] == "degree_preserving_connected_double_edge_swap"
    assert manifest.small_world["baseline_nodes"] == 3
    assert manifest.small_world["baseline_edges"] == 3
    assert manifest.small_world["baseline_samples"] == 100
    assert manifest.small_world["baseline_seed"] == 42
    assert manifest.small_world["baseline_seed_end"] == 141
    assert manifest.small_world["small_world_sigma_sd"] >= 0
    assert manifest.small_world["small_world_sigma_min"] <= manifest.small_world["small_world_sigma_max"]
    assert loaded_manifest.algorithms["small_world"]["baseline_samples"] == 100
    assert loaded_manifest.algorithms["small_world"]["swap_multiplier"] == 5


def test_analytics_batch_is_deterministic_for_same_snapshot(tmp_path: Path) -> None:
    source = tmp_path / "processed"
    snapshots = tmp_path / "snapshots"
    _write_graph(source)
    build_snapshot(source, snapshots)

    first = run_analytics_batch(snapshots, seed=7)
    _, first_metrics = load_node_metrics(snapshots)
    second = run_analytics_batch(snapshots, seed=7)
    _, second_metrics = load_node_metrics(snapshots)

    assert first.node_metrics_sha256 == second.node_metrics_sha256
    assert first.modularity == second.modularity
    assert first_metrics == second_metrics


def test_pagerank_power_iteration_needs_no_scipy() -> None:
    graph = nx.DiGraph()
    graph.add_edges_from([("a", "b"), ("b", "c"), ("c", "a")])

    scores = pagerank_unweighted(graph)

    assert set(scores) == {"a", "b", "c"}
    assert sum(scores.values()) == pytest.approx(1.0)
    assert all(score == pytest.approx(1 / 3) for score in scores.values())
