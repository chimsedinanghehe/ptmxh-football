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
            MATCH (:Entity)-[rel]->(:Entity)
            WHERE rel.snapshot_id = snapshot.snapshot_id
            RETURN type(rel) AS relation_type, count(rel) AS edge_count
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

    def community_reports(self, *, limit: int) -> list[dict[str, Any]]:
        """Build compact community reports for GraphRAG Global Search."""
        if not 1 <= limit <= 20:
            raise ValueError("limit must be between 1 and 20")
        communities = self._run(
            """
            MATCH (snapshot:GraphSnapshot {active:true})
            MATCH (node:Entity)
            WHERE node.snapshot_id = snapshot.snapshot_id
              AND node.community_id IS NOT NULL
            RETURN node.community_id AS community_id, count(node) AS node_count,
                   max(node.community_core_number) AS max_core_number
            ORDER BY node_count DESC, community_id ASC
            LIMIT $limit
            """,
            limit=limit,
        )
        reports: list[dict[str, Any]] = []
        for community in communities:
            community_id = str(community["community_id"])
            top_nodes = self._run(
                """
                MATCH (snapshot:GraphSnapshot {active:true})
                MATCH (node:Entity {community_id:$community_id})
                WHERE node.snapshot_id = snapshot.snapshot_id
                RETURN node{.*} AS entity
                ORDER BY node.pagerank DESC, node.degree DESC, node.name ASC
                LIMIT 5
                """,
                community_id=community_id,
            )
            nucleus_nodes = self._run(
                """
                MATCH (snapshot:GraphSnapshot {active:true})
                MATCH (node:Entity {community_id:$community_id})
                WHERE node.snapshot_id = snapshot.snapshot_id
                  AND node.community_core_number = $max_core
                RETURN node{.*} AS entity
                ORDER BY node.pagerank DESC, node.name ASC
                """,
                community_id=community_id,
                max_core=int(community.get("max_core_number") or 0),
            )
            relation_counts = self._run(
                """
                MATCH (snapshot:GraphSnapshot {active:true})
                MATCH (source:Entity {community_id:$community_id})-[rel]->
                      (target:Entity {community_id:$community_id})
                WHERE source.snapshot_id = snapshot.snapshot_id
                  AND target.snapshot_id = snapshot.snapshot_id
                  AND rel.snapshot_id = snapshot.snapshot_id
                RETURN type(rel) AS relation_type, count(rel) AS edge_count
                ORDER BY edge_count DESC, relation_type ASC
                """,
                community_id=community_id,
            )
            edge_count = sum(int(row["edge_count"]) for row in relation_counts)
            node_count = int(community["node_count"])
            reports.append({
                "community_id": community_id,
                "node_count": node_count,
                "edge_count": edge_count,
                "density": (2.0 * edge_count / (node_count * (node_count - 1)))
                if node_count > 1 else 0.0,
                "max_core_number": int(community.get("max_core_number") or 0),
                "nucleus_size": len(nucleus_nodes),
                "top_nodes": top_nodes,
                "nucleus_nodes": nucleus_nodes,
                "relation_counts": relation_counts,
            })
        return reports

    def relation_target_ranking(
        self,
        *,
        snapshot_id: str,
        relation_type: str,
        target_entity_type: str,
        limit: int,
    ) -> list[dict[str, Any]]:
        """Rank target entities by accepted relationships of one exact type."""
        if not 1 <= limit <= 20:
            raise ValueError("limit must be between 1 and 20")
        return self._run(
            """
            MATCH (source:Entity)-[rel]->(target:Entity)
            WHERE source.snapshot_id = $snapshot_id
              AND target.snapshot_id = $snapshot_id
              AND rel.snapshot_id = $snapshot_id
              AND type(rel) = $relation_type
              AND target.entity_type = $target_entity_type
            RETURN target{.*} AS entity, count(rel) AS edge_count,
                   target.pagerank AS pagerank, target.name AS name
            ORDER BY edge_count DESC, pagerank DESC, name ASC
            LIMIT $limit
            """,
            snapshot_id=snapshot_id,
            relation_type=relation_type,
            target_entity_type=target_entity_type,
            limit=limit,
        )

    def community_statistics(self, *, snapshot_id: str) -> list[dict[str, Any]]:
        """Return exact per-community aggregates used by deterministic Global Search."""
        node_rows = self._run(
            """
            MATCH (node:Entity)
            WHERE node.snapshot_id = $snapshot_id AND node.community_id IS NOT NULL
            RETURN node.community_id AS community_id, count(node) AS node_count,
                   max(node.community_core_number) AS max_core_number,
                   sum(node.pagerank) AS pagerank_mass
            ORDER BY node_count DESC, community_id ASC
            """,
            snapshot_id=snapshot_id,
        )
        edge_rows = self._run(
            """
            MATCH (source:Entity)-[rel]->(target:Entity)
            WHERE source.snapshot_id = $snapshot_id
              AND target.snapshot_id = $snapshot_id
              AND rel.snapshot_id = $snapshot_id
              AND source.community_id = target.community_id
              AND source.community_id IS NOT NULL
            WITH source.community_id AS community_id,
                 CASE WHEN source.entity_id < target.entity_id
                      THEN source.entity_id + '|' + target.entity_id
                      ELSE target.entity_id + '|' + source.entity_id END AS pair,
                 type(rel) AS relation_type
            RETURN community_id, count(DISTINCT pair) AS edge_count,
                   collect(relation_type) AS relation_types
            """,
            snapshot_id=snapshot_id,
        )
        core_rows = self._run(
            """
            MATCH (node:Entity)
            WHERE node.snapshot_id = $snapshot_id AND node.community_id IS NOT NULL
            RETURN node.community_id AS community_id,
                   node.community_core_number AS core_number, count(node) AS node_count
            """,
            snapshot_id=snapshot_id,
        )
        edges_by_id = {str(row["community_id"]): row for row in edge_rows}
        core_counts: dict[str, dict[int, int]] = {}
        for row in core_rows:
            core_counts.setdefault(str(row["community_id"]), {})[
                int(row.get("core_number") or 0)
            ] = int(row["node_count"])
        results: list[dict[str, Any]] = []
        for row in node_rows:
            community_id = str(row["community_id"])
            node_count = int(row["node_count"])
            edge_row = edges_by_id.get(community_id, {})
            edge_count = int(edge_row.get("edge_count") or 0)
            relation_counts: dict[str, int] = {}
            for relation_type in edge_row.get("relation_types") or []:
                key = str(relation_type)
                relation_counts[key] = relation_counts.get(key, 0) + 1
            ordered_relations = sorted(
                relation_counts.items(), key=lambda item: (-item[1], item[0])
            )
            max_core = int(row.get("max_core_number") or 0)
            results.append({
                "community_id": community_id,
                "node_count": node_count,
                "edge_count": edge_count,
                "density": (2.0 * edge_count / (node_count * (node_count - 1)))
                if node_count > 1 else 0.0,
                "max_core_number": max_core,
                "nucleus_size": core_counts.get(community_id, {}).get(max_core, 0),
                "pagerank_mass": float(row.get("pagerank_mass") or 0.0),
                "relation_counts": ordered_relations,
            })
        return results

    def pagerank_nucleus(self, *, snapshot_id: str, limit: int) -> list[dict[str, Any]]:
        """Rank nodes that belong to the maximum local k-core of their community."""
        if not 1 <= limit <= 20:
            raise ValueError("limit must be between 1 and 20")
        return self._run(
            """
            MATCH (member:Entity)
            WHERE member.snapshot_id = $snapshot_id
              AND member.community_id IS NOT NULL
              AND member.community_core_number IS NOT NULL
            WITH member.community_id AS community_id,
                 max(member.community_core_number) AS max_core
            MATCH (node:Entity)
            WHERE node.community_id = community_id
              AND node.snapshot_id = $snapshot_id
              AND node.community_core_number = max_core
              AND node.pagerank IS NOT NULL
            RETURN node{.*} AS entity, node.community_id AS community_id,
                   node.community_core_number AS community_core_number,
                   node.pagerank AS pagerank
            ORDER BY pagerank DESC, node.name ASC
            LIMIT $limit
            """,
            snapshot_id=snapshot_id,
            limit=limit,
        )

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

    def playing_club_edges(self, player_ids: list[str]) -> list[dict[str, Any]]:
        return self._run(
            """
            MATCH (snapshot:GraphSnapshot {active:true})
            MATCH (source:Entity)-[rel:PLAYED_FOR|LOANED_TO]->(target:Entity)
            WHERE source.entity_id IN $player_ids AND target.entity_type = 'Club'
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
            player_ids=player_ids,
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
    ) -> list[dict[str, Any]]:
        """Fetch relevant relationships and their evidence in one active-snapshot query."""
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
            limit=limit,
        )
