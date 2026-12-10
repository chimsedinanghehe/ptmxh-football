from __future__ import annotations

import os
import re
from typing import Any, Literal

from neo4j import Driver


def _fulltext_query(value: str, operator: Literal["AND", "OR"] = "AND") -> str:
    tokens = re.findall(r"[^\W_]+", value, flags=re.UNICODE)
    if not tokens:
        raise ValueError("search query must contain a letter or number")
    return f" {operator} ".join(f"{token}*" for token in tokens)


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

    def search_any(self, query: str, *, limit: int) -> list[dict[str, Any]]:
        """Return active-snapshot entities matching any significant question term."""
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        return self._run(
            """
            MATCH (snapshot:GraphSnapshot {active:true})
            CALL db.index.fulltext.queryNodes('entity_search', $query)
            YIELD node, score
            WHERE node.snapshot_id = snapshot.snapshot_id
            RETURN node{.*} AS entity, score
            ORDER BY score DESC, node.name ASC
            LIMIT $limit
            """,
            query=_fulltext_query(query, "OR"),
            limit=limit,
        )

    def entity_catalog(self, snapshot_id: str) -> list[dict[str, Any]]:
        return self._run(
            """
            MATCH (node:Entity {snapshot_id: $snapshot_id})
            RETURN node{.entity_id, .entity_type, .name, .canonical_title,
                        .wikipedia_url, .aliases, .roles, .country, .team_level,
                        .pagerank, .degree, .core_number, .community_id,
                        .community_size} AS entity
            """,
            snapshot_id=snapshot_id,
        )

    def entity_profiles(self, snapshot_id: str, entity_ids: list[str]) -> list[dict[str, Any]]:
        return self._run(
            """
            MATCH (node:Entity {snapshot_id: $snapshot_id})
            WHERE node.entity_id IN $entity_ids AND node.profile_revision_id IS NOT NULL
            RETURN node{.*} AS entity
            """,
            snapshot_id=snapshot_id,
            entity_ids=entity_ids,
        )

    def metric_results(
        self,
        *,
        snapshot_id: str,
        metric: Literal["degree", "pagerank"],
        descending: bool,
        limit: int,
        exact_degree: int | None,
        entity_type: Literal["Person", "Club"] | None,
        players_only: bool,
        teammates_of: str | None,
        entity_ids: tuple[str, ...],
    ) -> list[dict[str, Any]]:
        return self._run(
            """
            MATCH (node:Entity {snapshot_id: $snapshot_id})
            WITH node, CASE $metric WHEN 'pagerank' THEN node.pagerank ELSE node.degree END AS value
            WHERE value IS NOT NULL
              AND ($exact_degree IS NULL OR value = $exact_degree)
              AND ($entity_type IS NULL OR node.entity_type = $entity_type)
              AND (NOT $players_only OR 'player' IN coalesce(node.roles, []))
              AND (size($entity_ids) = 0 OR node.entity_id IN $entity_ids)
              AND ($teammates_of IS NULL OR EXISTS {
                MATCH (node)-[relation:TEAMMATE_OF]-(player:Entity)
                WHERE relation.snapshot_id = $snapshot_id
                  AND player.snapshot_id = $snapshot_id
                  AND player.entity_id = $teammates_of
              })
            RETURN node.entity_id AS entity_id, node.name AS name, value
            ORDER BY CASE WHEN $descending THEN value END DESC,
                     CASE WHEN NOT $descending THEN value END ASC,
                     name ASC, entity_id ASC
            LIMIT $limit
            """,
            snapshot_id=snapshot_id,
            metric=metric,
            descending=descending,
            limit=limit,
            exact_degree=exact_degree,
            entity_type=entity_type,
            players_only=players_only,
            teammates_of=teammates_of,
            entity_ids=list(entity_ids),
        )

    def teammate_counts(self, snapshot_id: str, entity_ids: list[str]) -> list[dict[str, Any]]:
        return self._run(
            """
            MATCH (person:Entity {snapshot_id: $snapshot_id, entity_type: 'Person'})
            WHERE size($entity_ids) = 0 OR person.entity_id IN $entity_ids
            OPTIONAL MATCH (person)-[:TEAMMATE_OF {snapshot_id: $snapshot_id}]-
                (teammate:Entity {snapshot_id: $snapshot_id, entity_type: 'Person'})
            WITH person, count(DISTINCT teammate) AS total
            WHERE size($entity_ids) > 0 OR total > 0
            RETURN person.entity_id AS entity_id, person.name AS name, total
            ORDER BY total DESC, name ASC
            """,
            snapshot_id=snapshot_id,
            entity_ids=entity_ids,
        )

    def relation_totals(
        self,
        snapshot_id: str,
        *,
        edge_types: list[str],
        entity_type: str | None,
        descending: bool,
        limit: int,
    ) -> list[dict[str, Any]]:
        """Số thực thể khác nhau nối với mỗi nút qua các loại cạnh cho trước."""
        return self._run(
            """
            MATCH (node:Entity {snapshot_id: $snapshot_id})
            WHERE ($entity_type IS NULL OR node.entity_type = $entity_type)
            CALL (node) {
              OPTIONAL MATCH (node)-[relation]-(other:Entity {snapshot_id: $snapshot_id})
              WHERE relation.snapshot_id = $snapshot_id AND type(relation) IN $edge_types
              RETURN count(DISTINCT other) AS total
            }
            WITH node, total
            WHERE total > 0
            RETURN node.entity_id AS entity_id, node.name AS name,
                   node.entity_type AS entity_type, total
            ORDER BY CASE WHEN $descending THEN total END DESC,
                     CASE WHEN NOT $descending THEN total END ASC,
                     name ASC, entity_id ASC
            LIMIT $limit
            """,
            snapshot_id=snapshot_id,
            edge_types=edge_types,
            entity_type=entity_type,
            descending=descending,
            limit=limit,
        )

    def entities_matching_all(
        self,
        snapshot_id: str,
        *,
        entity_type: str,
        conditions: list[dict[str, Any]],
        limit: int,
    ) -> list[dict[str, Any]]:
        """Nút có cạnh tới MỌI đích; mỗi điều kiện là {target_id, edge_types}."""
        return self._run(
            """
            MATCH (node:Entity {snapshot_id: $snapshot_id, entity_type: $entity_type})
            WHERE NOT node.entity_id IN [condition IN $conditions | condition.target_id]
              AND all(condition IN $conditions WHERE EXISTS {
                MATCH (node)-[relation]-(target:Entity {snapshot_id: $snapshot_id})
                WHERE target.entity_id = condition.target_id
                  AND relation.snapshot_id = $snapshot_id
                  AND (size(condition.edge_types) = 0 OR type(relation) IN condition.edge_types)
              })
            RETURN node.entity_id AS entity_id, node.name AS name
            ORDER BY coalesce(node.pagerank, 0) DESC, name ASC
            LIMIT $limit
            """,
            snapshot_id=snapshot_id,
            entity_type=entity_type,
            conditions=conditions,
            limit=limit,
        )

    def graph_analytics(self, *, limit: int) -> dict[str, Any]:
        """Return snapshot-wide aggregates and rankings used by graph questions."""
        if not 1 <= limit <= 20:
            raise ValueError("limit must be between 1 and 20")
        snapshot = self.active_snapshot()
        if snapshot is None:
            return {}
        relation_counts = self._run(
            """
            MATCH (snapshot:GraphSnapshot {active:true})
            MATCH (source:Entity)-[rel]->(target:Entity)
            WHERE rel.snapshot_id = snapshot.snapshot_id
            UNWIND [source, target] AS node
            WITH type(rel) AS relation_type, count(DISTINCT rel) AS edge_count,
                 count(DISTINCT node) AS entity_count
            RETURN relation_type, edge_count, entity_count
            ORDER BY edge_count DESC, relation_type ASC
            """
        )
        top_degree = self._run(
            """
            MATCH (snapshot:GraphSnapshot {active:true})
            MATCH (node:Entity)
            WHERE node.snapshot_id = snapshot.snapshot_id AND node.degree IS NOT NULL
            RETURN node{.*} AS entity
            ORDER BY node.degree DESC, node.pagerank DESC, node.name ASC
            LIMIT $limit
            """,
            limit=limit,
        )
        top_pagerank = self._run(
            """
            MATCH (snapshot:GraphSnapshot {active:true})
            MATCH (node:Entity)
            WHERE node.snapshot_id = snapshot.snapshot_id AND node.pagerank IS NOT NULL
            RETURN node{.*} AS entity
            ORDER BY node.pagerank DESC, node.degree DESC, node.name ASC
            LIMIT $limit
            """,
            limit=limit,
        )
        communities = self._run(
            """
            MATCH (snapshot:GraphSnapshot {active:true})
            MATCH (node:Entity)
            WHERE node.snapshot_id = snapshot.snapshot_id
              AND node.community_id IS NOT NULL
            RETURN node.community_id AS community_id, count(node) AS size
            ORDER BY size DESC, community_id ASC
            LIMIT $limit
            """,
            limit=limit,
        )
        return {
            "snapshot": snapshot,
            "relation_counts": relation_counts,
            "top_degree": top_degree,
            "top_pagerank": top_pagerank,
            "communities": communities,
        }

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
        excluded_ids: set[str] | None = None,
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
                      WHERE single(other IN nodes(path) WHERE other = node)
                        AND NOT node.entity_id IN $excluded_ids)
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
            excluded_ids=sorted(excluded_ids or ()),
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

    def club_teammate_edges(
        self, player_id: str, club_id: str, *,
        other_id: str | None = None, seasons: tuple[str, ...] = (),
    ) -> list[dict[str, Any]]:
        return self._run(
            """
            MATCH (snapshot:GraphSnapshot {active:true})
            MATCH (player:Entity {entity_id:$player_id})-[rel:TEAMMATE_OF]-(other:Entity)
            WHERE player.snapshot_id = snapshot.snapshot_id
              AND other.snapshot_id = snapshot.snapshot_id
              AND rel.snapshot_id = snapshot.snapshot_id
              AND other.entity_type = 'Person'
              AND rel.context_club_id = $club_id
              AND ($other_id IS NULL OR other.entity_id = $other_id)
              AND (size($seasons) = 0 OR any(season IN coalesce(rel.seasons, []) WHERE season IN $seasons))
            OPTIONAL MATCH (item:Evidence)
            WHERE item.snapshot_id = snapshot.snapshot_id
              AND item.evidence_id IN coalesce(rel.evidence_refs, [])
            WITH startNode(rel) AS source, rel, endNode(rel) AS target, other,
                 collect(item{.*}) AS evidence
            WHERE size(evidence) > 0
            RETURN source{.*} AS source, rel{.*,
                       relation_type:type(rel), source_id:source.entity_id, target_id:target.entity_id
                   } AS edge, target{.*} AS target, evidence
            ORDER BY other.name, rel.edge_id
            """,
            player_id=player_id, club_id=club_id, other_id=other_id, seasons=list(seasons),
        )

    def club_edges(self, person_ids: list[str], relation_types: tuple[str, ...]) -> list[dict[str, Any]]:
        """Mọi cạnh có dẫn chứng từ những người này tới CLB, thuộc các loại ``relation_types``."""
        return self._run(
            """
            MATCH (snapshot:GraphSnapshot {active:true})
            MATCH (source:Entity)-[rel]->(target:Entity)
            WHERE source.entity_id IN $person_ids AND target.entity_type = 'Club'
              AND type(rel) IN $relation_types
              AND source.snapshot_id = snapshot.snapshot_id
              AND target.snapshot_id = snapshot.snapshot_id
              AND rel.snapshot_id = snapshot.snapshot_id
            OPTIONAL MATCH (item:Evidence)
            WHERE item.snapshot_id = snapshot.snapshot_id
              AND item.evidence_id IN coalesce(rel.evidence_refs, [])
            WITH source, target, rel, collect(item{.*}) AS evidence
            WHERE size(evidence) > 0
            RETURN source{.*} AS source, rel{.*,
                       relation_type:type(rel), source_id:source.entity_id, target_id:target.entity_id
                   } AS edge, target{.*} AS target, evidence
            ORDER BY source.name, target.name, rel.edge_id
            """,
            person_ids=person_ids, relation_types=list(relation_types),
        )

    def dated_club_memberships(
        self, player_id: str, club_id: str | None, *, other_id: str | None = None,
    ) -> list[dict[str, Any]]:
        return self._run(
            """
            MATCH (snapshot:GraphSnapshot {active:true})
            MATCH (player:Entity {entity_id:$player_id})-[tenure:PLAYED_FOR]->(club:Entity)
            MATCH (source:Entity)-[rel:PLAYED_FOR]->(club)
            WHERE all(node IN [player, club, source] WHERE node.snapshot_id = snapshot.snapshot_id)
              AND club.entity_type = 'Club'
              AND ($club_id IS NULL OR club.entity_id = $club_id)
              AND tenure.snapshot_id = snapshot.snapshot_id
              AND rel.snapshot_id = snapshot.snapshot_id
              AND source.entity_type = 'Person'
              AND size(coalesce(tenure.evidence_refs, [])) > 0
              AND size(coalesce(rel.evidence_refs, [])) > 0
              AND tenure.start_year < tenure.end_year AND rel.start_year < rel.end_year
              AND tenure.start_year < rel.end_year AND rel.start_year < tenure.end_year
              AND ($other_id IS NULL OR source.entity_id IN [$player_id, $other_id])
            WITH DISTINCT source, rel, club, snapshot
            OPTIONAL MATCH (item:Evidence)
            WHERE item.snapshot_id = snapshot.snapshot_id
              AND item.evidence_id IN rel.evidence_refs
            WITH source, rel, club, collect(item{.*}) AS evidence
            RETURN source{.*} AS source, rel{.*,
                       relation_type:type(rel), source_id:source.entity_id, target_id:club.entity_id
                   } AS edge, club{.*} AS target, evidence
            ORDER BY CASE WHEN source.entity_id = $player_id THEN 0 ELSE 1 END, source.name, rel.edge_id
            """,
            player_id=player_id, club_id=club_id, other_id=other_id,
        )

    def context_edges(
        self,
        entity_ids: list[str],
        path_edge_ids: list[str],
        *,
        limit: int,
        relation_types: set[str],
        include_neighbors: bool,
        neighbor_ids: tuple[str, ...] = (),
    ) -> list[dict[str, Any]]:
        """Fetch relevant relationships and their evidence in one active-snapshot query.

        ``neighbor_ids`` limits neighbor edges to those other endpoints (evidence for a known
        result set), so a hub with hundreds of edges is not cut by ``limit`` first."""
        if not entity_ids:
            return []
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        return self._run(
            """
            MATCH (snapshot:GraphSnapshot {active:true})
            MATCH (source:Entity)-[rel]->(target:Entity)
            WHERE rel.snapshot_id = snapshot.snapshot_id
              AND (size($relation_types) = 0 OR type(rel) IN $relation_types)
              AND (
                rel.edge_id IN $path_edge_ids
                OR (source.entity_id IN $entity_ids AND target.entity_id IN $entity_ids)
                OR ($include_neighbors AND (
                  source.entity_id IN $entity_ids OR target.entity_id IN $entity_ids
                ))
              )
              AND (size($neighbor_ids) = 0
                   OR source.entity_id IN $neighbor_ids OR target.entity_id IN $neighbor_ids)
            OPTIONAL MATCH (item:Evidence)
            WHERE item.snapshot_id = snapshot.snapshot_id
              AND item.evidence_id IN coalesce(rel.evidence_refs, [])
            WITH source, rel, target, collect(item{.*}) AS evidence,
                 CASE
                   WHEN rel.edge_id IN $path_edge_ids THEN 0
                   WHEN source.entity_id IN $entity_ids
                    AND target.entity_id IN $entity_ids THEN 1
                   ELSE 2
                 END AS priority
            RETURN source{.*} AS source,
                   rel{.*,
                       relation_type:type(rel),
                       source_id:source.entity_id,
                       target_id:target.entity_id} AS edge,
                   target{.*} AS target,
                   evidence
            ORDER BY priority ASC, size(evidence) DESC, type(rel), rel.edge_id
            LIMIT $limit
            """,
            entity_ids=entity_ids,
            path_edge_ids=path_edge_ids,
            relation_types=sorted(relation_types),
            include_neighbors=include_neighbors,
            neighbor_ids=list(neighbor_ids),
            limit=limit,
        )
