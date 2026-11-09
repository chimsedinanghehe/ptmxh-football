import os
from collections.abc import Iterable
from typing import Any

from neo4j import Driver

from football_kg.models.entity import Entity
from football_kg.models.enums import RelationType
from football_kg.models.relation import Relation


NODE_QUERY = """
UNWIND $rows AS row
MERGE (e:Entity {entity_id: row.entity_id})
SET e += row.properties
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


def import_graph(
    driver: Driver,
    entities: list[Entity],
    relations: list[Relation],
    batch_size: int = 500,
    database: str | None = None,
    replace: bool = False,
) -> dict[str, int]:
    database = database or os.getenv("NEO4J_DATABASE", "neo4j")
    node_rows = []
    labels: dict[str, list[str]] = {key: [] for key in LABEL_QUERIES}
    for entity in entities:
        data = entity.model_dump(mode="json")
        node_rows.append(
            {"entity_id": entity.entity_id, "properties": _without_none(data)}
        )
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
        grouped[relation_type].append(
            {
                "edge_id": relation.edge_id,
                "source_id": relation.source_id,
                "target_id": relation.target_id,
                "properties": properties,
            }
        )

    with driver.session(database=database) as session:
        if replace:
            session.run("MATCH (n:Entity) DETACH DELETE n").consume()
        for batch in _batches(node_rows, batch_size):
            session.run(NODE_QUERY, rows=batch).consume()
        for label, ids in labels.items():
            for batch in _batches(ids, batch_size):
                session.run(LABEL_QUERIES[label], ids=batch).consume()
        for relation_type, rows in grouped.items():
            for batch in _batches(rows, batch_size):
                session.run(RELATION_QUERIES[relation_type], rows=batch).consume()
    return {"nodes": len(entities), "edges": len(relations)}


def integrity_counts(driver: Driver, database: str | None = None) -> dict[str, object]:
    database = database or os.getenv("NEO4J_DATABASE", "neo4j")
    queries = {
        "total_nodes": "MATCH (n:Entity) RETURN count(n) AS value",
        "total_edges": "MATCH ()-[r]->() RETURN count(r) AS value",
        "isolated_nodes": "MATCH (n:Entity) WHERE NOT (n)--() RETURN count(n) AS value",
        "missing_source": "MATCH ()-[r]->() WHERE r['source_urls'] IS NULL OR size(r['source_urls'])=0 RETURN count(r) AS value",
    }
    result: dict[str, object] = {}
    with driver.session(database=database) as session:
        for key, query in queries.items():
            result[key] = session.run(query).single()["value"]
        rows = session.run(
            "MATCH ()-[r]->() RETURN type(r) AS relation_type, count(r) AS edges ORDER BY relation_type"
        )
        result["relation_types"] = {row["relation_type"]: row["edges"] for row in rows}
    return result
