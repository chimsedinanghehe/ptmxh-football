import os
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from neo4j import Driver

from football_kg.analysis.batch import AnalyticsManifest, NodeMetrics, load_node_metrics
from football_kg.models.entity import Entity
from football_kg.models.enums import RelationType
from football_kg.models.evidence import Evidence
from football_kg.models.relation import Relation
from football_kg.snapshot import SnapshotManifest, validate_snapshot


ANALYTICS_CONTRACT_VERSION = 3


NODE_QUERY = """
UNWIND $rows AS row
MERGE (e:Entity {entity_id: row.entity_id})
SET e += row.properties
"""

EVIDENCE_QUERY = """
UNWIND $rows AS row
MERGE (e:Evidence {evidence_id: row.evidence_id})
SET e += row.properties
"""

METRICS_QUERY = """
UNWIND $rows AS row
MATCH (e:Entity {entity_id: row.entity_id})
SET e += row.properties
"""

SNAPSHOT_QUERY = """
MERGE (s:GraphSnapshot {snapshot_id: $snapshot_id})
SET s += $properties, s.active = true
"""

LABEL_QUERIES = {
    "Person": "UNWIND $ids AS id MATCH (e:Entity {entity_id:id}) SET e:Person",
    "Club": "UNWIND $ids AS id MATCH (e:Entity {entity_id:id}) SET e:Club",
    "player": "UNWIND $ids AS id MATCH (e:Entity {entity_id:id}) SET e:Player",
    "coach": "UNWIND $ids AS id MATCH (e:Entity {entity_id:id}) SET e:Coach",
    "agent": "UNWIND $ids AS id MATCH (e:Entity {entity_id:id}) SET e:Agent",
}

RELATION_QUERIES = {
    relation_type.value: f"""
UNWIND $rows AS row
MATCH (a:Entity {{entity_id: row.source_id}})
MATCH (b:Entity {{entity_id: row.target_id}})
MERGE (a)-[r:{relation_type.value} {{edge_id: row.edge_id}}]->(b)
SET r += row.properties
"""
    for relation_type in RelationType
}


def _without_none(data: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in data.items() if value is not None}


def _batches(rows: list[Any], size: int) -> Iterable[list[Any]]:
    for offset in range(0, len(rows), size):
        yield rows[offset : offset + size]


def _analytics_snapshot_properties(
    analytics: AnalyticsManifest | None,
) -> dict[str, Any]:
    if analytics is None:
        return {}
    projection = analytics.projection
    small_world = analytics.small_world
    return _without_none(
        {
            "analytics_contract_version": ANALYTICS_CONTRACT_VERSION,
            "analytics_version": analytics.analytics_version,
            "analytics_generated_at": analytics.generated_at,
            "analytics_node_metrics_sha256": analytics.node_metrics_sha256,
            "community_count": analytics.community_count,
            "modularity": analytics.modularity,
            "projection_nodes": projection.get("nodes"),
            "projection_source_relations": projection.get("source_relations"),
            "projection_directed_edges": projection.get("directed_edges"),
            "projection_undirected_edges": projection.get("undirected_edges"),
            "projection_parallel_relations_collapsed": projection.get(
                "parallel_relations_collapsed"
            ),
            "projection_self_loops": projection.get("self_loops"),
            "giant_component_nodes": small_world.get("giant_component_nodes"),
            "giant_component_edges": small_world.get("giant_component_edges"),
            "average_shortest_path": small_world.get("average_shortest_path"),
            "diameter": small_world.get("diameter"),
            "clustering_coefficient": small_world.get("clustering_coefficient"),
            "baseline_model": small_world.get("baseline_model"),
            "baseline_samples": small_world.get("baseline_samples"),
            "baseline_seed": small_world.get("baseline_seed"),
            "baseline_seed_end": small_world.get("baseline_seed_end"),
            "baseline_average_shortest_path": small_world.get(
                "baseline_average_shortest_path"
            ),
            "baseline_average_shortest_path_sd": small_world.get(
                "baseline_average_shortest_path_sd"
            ),
            "baseline_average_shortest_path_ci95_half_width": small_world.get(
                "baseline_average_shortest_path_ci95_half_width"
            ),
            "baseline_clustering_coefficient": small_world.get(
                "baseline_clustering_coefficient"
            ),
            "baseline_clustering_coefficient_sd": small_world.get(
                "baseline_clustering_coefficient_sd"
            ),
            "baseline_clustering_coefficient_ci95_half_width": small_world.get(
                "baseline_clustering_coefficient_ci95_half_width"
            ),
            "small_world_sigma": small_world.get("small_world_sigma"),
            "small_world_sigma_mean": small_world.get("small_world_sigma_mean"),
            "small_world_sigma_sd": small_world.get("small_world_sigma_sd"),
            "small_world_sigma_ci95_half_width": small_world.get(
                "small_world_sigma_ci95_half_width"
            ),
            "small_world_sigma_min": small_world.get("small_world_sigma_min"),
            "small_world_sigma_max": small_world.get("small_world_sigma_max"),
            "clustering_ratio": small_world.get("clustering_ratio"),
            "path_length_ratio": small_world.get("path_length_ratio"),
            "is_small_world": small_world.get("is_small_world"),
        }
    )


def import_graph(
    driver: Driver,
    entities: list[Entity],
    relations: list[Relation],
    batch_size: int = 500,
    database: str | None = None,
    replace: bool = False,
    *,
    evidence: list[Evidence] | None = None,
    metrics: dict[str, NodeMetrics] | None = None,
    snapshot: SnapshotManifest | None = None,
    analytics: AnalyticsManifest | None = None,
) -> dict[str, object]:
    database = database or os.getenv("NEO4J_DATABASE", "neo4j")
    snapshot_id = snapshot.snapshot_id if snapshot else None
    entity_ids = {entity.entity_id for entity in entities}
    node_rows = []
    labels: dict[str, list[str]] = {key: [] for key in LABEL_QUERIES}
    for entity in entities:
        data = entity.model_dump(mode="json")
        if snapshot_id:
            data["snapshot_id"] = snapshot_id
        node_rows.append({"entity_id": entity.entity_id, "properties": _without_none(data)})
        labels[str(entity.entity_type)].append(entity.entity_id)
        for role in entity.roles:
            if role in labels:
                labels[role].append(entity.entity_id)

    grouped: dict[str, list[dict[str, Any]]] = {key: [] for key in RELATION_QUERIES}
    for relation in relations:
        relation_type = str(relation.relation_type)
        if relation_type not in RELATION_QUERIES:
            raise ValueError(f"relationship type is not whitelisted: {relation_type}")
        data = relation.model_dump(mode="json")
        properties = _without_none(
            {key: value for key, value in data.items() if key not in {"source_id", "target_id"}}
        )
        if snapshot_id:
            properties["snapshot_id"] = snapshot_id
        grouped[relation_type].append(
            {
                "edge_id": relation.edge_id,
                "source_id": relation.source_id,
                "target_id": relation.target_id,
                "properties": properties,
            }
        )

    evidence_rows = []
    for item in evidence or []:
        data = item.model_dump(mode="json")
        if snapshot_id:
            data["snapshot_id"] = snapshot_id
        evidence_rows.append(
            {
                "evidence_id": str(item.evidence_id),
                "properties": _without_none(data),
            }
        )
    metric_rows = []
    for entity_id, item in sorted((metrics or {}).items()):
        if entity_id not in entity_ids:
            raise ValueError(f"analytics references unknown entity: {entity_id}")
        data = item.model_dump(mode="json")
        metric_rows.append(
            {
                "entity_id": entity_id,
                "properties": _without_none(
                    {key: value for key, value in data.items() if key != "entity_id"}
                ),
            }
        )

    with driver.session(database=database) as session:
        if replace:
            session.run(
                "MATCH (n) WHERE n:Entity OR n:Evidence OR n:GraphSnapshot DETACH DELETE n"
            ).consume()
        elif snapshot:
            session.run("MATCH (s:GraphSnapshot) SET s.active = false").consume()
        for batch in _batches(node_rows, batch_size):
            session.run(NODE_QUERY, rows=batch).consume()
        for label, ids in labels.items():
            for batch in _batches(ids, batch_size):
                session.run(LABEL_QUERIES[label], ids=batch).consume()
        for relation_type, rows in grouped.items():
            for batch in _batches(rows, batch_size):
                session.run(RELATION_QUERIES[relation_type], rows=batch).consume()
        for batch in _batches(evidence_rows, batch_size):
            session.run(EVIDENCE_QUERY, rows=batch).consume()
        for batch in _batches(metric_rows, batch_size):
            session.run(METRICS_QUERY, rows=batch).consume()
        if snapshot:
            session.run(
                SNAPSHOT_QUERY,
                snapshot_id=snapshot.snapshot_id,
                properties={
                    "contract_version": snapshot.contract_version,
                    "created_at": snapshot.created_at,
                    "accepted_only": snapshot.accepted_only,
                    "node_count": snapshot.row_counts["nodes"],
                    "edge_count": snapshot.row_counts["edges"],
                    "evidence_count": snapshot.row_counts["evidence"],
                    "analytics_status": "ready" if metrics else "missing",
                    **_analytics_snapshot_properties(analytics),
                },
            ).consume()
    return {
        "snapshot_id": snapshot_id,
        "nodes": len(entities),
        "edges": len(relations),
        "evidence": len(evidence_rows),
        "analytics_nodes": len(metric_rows),
    }


def sync_snapshot(
    driver: Driver,
    snapshot_path: str | Path = "data/snapshots",
    *,
    batch_size: int = 500,
    database: str | None = None,
    replace: bool = True,
    require_analytics: bool = True,
) -> dict[str, object]:
    snapshot = validate_snapshot(snapshot_path)
    metrics: dict[str, NodeMetrics] = {}
    analytics: AnalyticsManifest | None = None
    try:
        analytics, metrics = load_node_metrics(snapshot_path)
    except FileNotFoundError:
        if require_analytics:
            raise ValueError("Snapshot chưa có node_metrics.parquet; chạy analytics batch trước")
    return import_graph(
        driver,
        snapshot.entities,
        snapshot.relations,
        batch_size,
        database,
        replace,
        evidence=snapshot.evidence,
        metrics=metrics,
        snapshot=snapshot.manifest,
        analytics=analytics,
    )


def integrity_counts(driver: Driver, database: str | None = None) -> dict[str, object]:
    database = database or os.getenv("NEO4J_DATABASE", "neo4j")
    queries = {
        "total_nodes": "MATCH (n:Entity) RETURN count(n) AS value",
        "total_edges": "MATCH (:Entity)-[r]->(:Entity) RETURN count(r) AS value",
        "total_evidence": "MATCH (n:Evidence) RETURN count(n) AS value",
        "analytics_nodes": "MATCH (n:Entity) WHERE n.pagerank IS NOT NULL RETURN count(n) AS value",
        "isolated_nodes": "MATCH (n:Entity) WHERE NOT (n)--() RETURN count(n) AS value",
        "missing_source": "MATCH (:Entity)-[r]->(:Entity) WHERE r['source_urls'] IS NULL OR size(r['source_urls'])=0 RETURN count(r) AS value",
    }
    result: dict[str, object] = {}
    with driver.session(database=database) as session:
        for key, query in queries.items():
            result[key] = session.run(query).single()["value"]
        rows = session.run(
            "MATCH (:Entity)-[r]->(:Entity) RETURN type(r) AS relation_type, count(r) AS edges ORDER BY relation_type"
        )
        result["relation_types"] = {row["relation_type"]: row["edges"] for row in rows}
        active = session.run(
            "MATCH (s:GraphSnapshot {active:true}) "
            "RETURN s.snapshot_id AS snapshot_id, "
            "s.analytics_contract_version AS analytics_contract_version, "
            "s.analytics_node_metrics_sha256 AS analytics_node_metrics_sha256 LIMIT 1"
        ).single()
        result["active_snapshot_id"] = active["snapshot_id"] if active else None
        result["analytics_contract_version"] = (
            active["analytics_contract_version"] if active else None
        )
        result["analytics_node_metrics_sha256"] = (
            active["analytics_node_metrics_sha256"] if active else None
        )
    return result
