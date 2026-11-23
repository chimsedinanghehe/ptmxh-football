from __future__ import annotations

import os
import re
from typing import Any, Literal

from neo4j import Driver


def _fulltext_query(value: str) -> str:
    tokens = re.findall(r"[^\W_]+", value, flags=re.UNICODE)
    if not tokens:
        raise ValueError("search query must contain a letter or number")
    return " AND ".join(f"{token}*" for token in tokens)


def _record_data(record: Any) -> dict[str, Any]:
    if hasattr(record, "data"):
        return dict(record.data())
    return dict(record)


class Neo4jQueryService:
    """Read-only query layer over the active synchronized graph snapshot."""

    def __init__(self, driver: Driver, database: str | None = None) -> None:
        self.driver = driver
        self.database = database or os.getenv("NEO4J_DATABASE", "neo4j")

    def _run(self, cypher: str, **parameters: Any) -> list[dict[str, Any]]:
        with self.driver.session(database=self.database) as session:
            return [_record_data(record) for record in session.run(cypher, parameters)]

    def active_snapshot(self) -> dict[str, Any] | None:
        rows = self._run(
            """
            MATCH (snapshot:GraphSnapshot {active:true})
            RETURN snapshot{.*} AS snapshot
            ORDER BY snapshot.created_at DESC
            LIMIT 1
            """
        )
        return rows[0]["snapshot"] if rows else None

    def search(
        self,
        query: str,
        *,
        limit: int = 12,
        entity_type: str | None = None,
    ) -> list[dict[str, Any]]:
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        rows = self._run(
            """
            MATCH (snapshot:GraphSnapshot {active:true})
            CALL db.index.fulltext.queryNodes('entity_search', $query)
            YIELD node, score
            WHERE node.snapshot_id = snapshot.snapshot_id
              AND ($entity_type IS NULL OR node.entity_type = $entity_type)
            RETURN node{.*} AS entity, score
            ORDER BY score DESC, node.name ASC
            LIMIT $limit
            """,
            query=_fulltext_query(query),
            entity_type=entity_type,
            limit=limit,
        )
        return rows

    def neighborhood(
        self,
        entity_id: str,
        *,
        hops: int = 1,
        limit: int = 100,
    ) -> dict[str, Any] | None:
        if hops not in {1, 2}:
            raise ValueError("hops must be 1 or 2")
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        rows = self._run(
            f"""
            MATCH (snapshot:GraphSnapshot {{active:true}})
            MATCH (center:Entity {{entity_id:$entity_id}})
            WHERE center.snapshot_id = snapshot.snapshot_id
            OPTIONAL MATCH path=(center)-[*1..{hops}]-(neighbor:Entity)
            WHERE all(rel IN relationships(path) WHERE rel.snapshot_id = snapshot.snapshot_id)
            WITH center, path
            ORDER BY CASE WHEN path IS NULL THEN 0 ELSE length(path) END
            LIMIT $limit
            RETURN center{{.*}} AS center,
                   CASE WHEN path IS NULL THEN []
                        ELSE [node IN nodes(path) | node{{.*}}] END AS nodes,
                   CASE WHEN path IS NULL THEN []
                        ELSE [rel IN relationships(path) |
                            rel{{.*,
                                relation_type:type(rel),
                                source_id:startNode(rel).entity_id,
                                target_id:endNode(rel).entity_id}}] END AS edges
            """,
            entity_id=entity_id,
            limit=limit,
        )
        if not rows:
            return None
        center = rows[0]["center"]
        nodes = {center["entity_id"]: center}
        edges: dict[str, dict[str, Any]] = {}
        for row in rows:
            for node in row["nodes"]:
                nodes[node["entity_id"]] = node
            for edge in row["edges"]:
                edges[edge["edge_id"]] = edge
        return {
            "center_id": entity_id,
            "hops": hops,
            "nodes": list(nodes.values()),
            "edges": list(edges.values()),
            "truncated": len(rows) >= limit,
        }

    def paths(
        self,
        source_id: str,
        target_id: str,
        *,
        max_hops: int = 4,
        limit: int = 5,
        direction: Literal["both", "outgoing"] = "both",
    ) -> list[dict[str, Any]]:
        if source_id == target_id:
            raise ValueError("source and target must differ")
        if not 1 <= max_hops <= 4:
            raise ValueError("max_hops must be between 1 and 4")
        if not 1 <= limit <= 20:
            raise ValueError("limit must be between 1 and 20")
        if direction not in {"both", "outgoing"}:
            raise ValueError("direction must be both or outgoing")
        pattern = (
            f"(source)-[*1..{max_hops}]->(target)"
            if direction == "outgoing"
            else f"(source)-[*1..{max_hops}]-(target)"
        )
        return self._run(
            f"""
            MATCH (snapshot:GraphSnapshot {{active:true}})
            MATCH (source:Entity {{entity_id:$source_id}}),
                  (target:Entity {{entity_id:$target_id}})
            WHERE source.snapshot_id = snapshot.snapshot_id
              AND target.snapshot_id = snapshot.snapshot_id
            MATCH path={pattern}
            WHERE all(rel IN relationships(path) WHERE rel.snapshot_id = snapshot.snapshot_id)
              AND all(node IN nodes(path)
                      WHERE single(other IN nodes(path) WHERE other = node))
            RETURN length(path) AS hops,
                   [node IN nodes(path) | node{{.*}}] AS nodes,
                   [rel IN relationships(path) |
                       rel{{.*,
                           relation_type:type(rel),
                           source_id:startNode(rel).entity_id,
                           target_id:endNode(rel).entity_id}}] AS edges
            ORDER BY hops ASC
            LIMIT $limit
            """,
            source_id=source_id,
            target_id=target_id,
            limit=limit,
        )

    def evidence(self, edge_id: str) -> dict[str, Any] | None:
        rows = self._run(
            """
            MATCH (snapshot:GraphSnapshot {active:true})
            MATCH (source:Entity)-[rel]->(target:Entity)
            WHERE rel.edge_id = $edge_id
              AND rel.snapshot_id = snapshot.snapshot_id
            OPTIONAL MATCH (item:Evidence)
            WHERE item.snapshot_id = snapshot.snapshot_id
              AND item.evidence_id IN rel.evidence_refs
            RETURN rel{.*,
                       relation_type:type(rel),
                       source_id:source.entity_id,
                       target_id:target.entity_id} AS edge,
                   collect(item{.*}) AS evidence
            LIMIT 1
            """,
            edge_id=edge_id,
        )
        return rows[0] if rows else None
