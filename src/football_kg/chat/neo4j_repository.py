from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urlparse

from football_kg.chat.entity_resolution import EntityNameIndex
from football_kg.chat.metric_queries import MetricQuery

from football_kg.api.schemas import (
    EntityProfile,
    EntitySummary,
    EvidenceItem,
    GraphEdge,
    PathResult,
    ReasoningEdge,
)
from football_kg.models.entity import Entity
from football_kg.storage.neo4j_queries import Neo4jQueryService

if TYPE_CHECKING:
    from football_kg.chat.question_plan import AggregateQuery, FindQuery


@dataclass(frozen=True)
class RetrievedEntity:
    summary: EntitySummary
    metrics: dict[str, Any]


@dataclass(frozen=True)
class EvidenceBackedEdge:
    source: EntitySummary
    edge: GraphEdge
    target: EntitySummary
    evidence: list[EvidenceItem]
    context_club_id: str | None = None


def cite_edge(edges: dict[str, ReasoningEdge], row: EvidenceBackedEdge, number: int) -> None:
    """Ghi cạnh ``row`` vào đồ thị suy luận dưới số nguồn ``number``."""
    edge = edges.setdefault(row.edge.edge_id, ReasoningEdge(
        source=row.source, target=row.target, relation_type=row.edge.relation_type,
        start_year=row.edge.start_year, end_year=row.edge.end_year,
    ))
    if number not in edge.citations:
        edge.citations.append(number)


@dataclass(frozen=True)
class GraphAnalytics:
    snapshot: dict[str, Any]
    relation_counts: list[dict[str, Any]]
    top_degree: list[RetrievedEntity]
    top_pagerank: list[RetrievedEntity]
    communities: list[dict[str, Any]]


def _string_list(value: Any) -> list[str]:
    if not value:
        return []
    return [str(item) for item in value]


def _entity_summary(data: dict[str, Any]) -> EntitySummary:
    return EntitySummary(
        entity_id=str(data["entity_id"]),
        entity_type=str(data.get("entity_type") or "Entity"),
        name=str(data.get("name") or data["entity_id"]),
        canonical_title=data.get("canonical_title"),
        wikipedia_url=data.get("wikipedia_url"),
        aliases=_string_list(data.get("aliases")),
        roles=_string_list(data.get("roles")),
        country=data.get("country"),
        team_level=data.get("team_level"),
    )


def _graph_edge(data: dict[str, Any], evidence_count: int = 0) -> GraphEdge:
    return GraphEdge(
        edge_id=str(data["edge_id"]),
        source_id=str(data["source_id"]),
        target_id=str(data["target_id"]),
        relation_type=str(data["relation_type"]),
        seasons=_string_list(data.get("seasons")),
        start_year=data.get("start_year"),
        end_year=data.get("end_year"),
        evidence_count=evidence_count,
        source_urls=_string_list(data.get("source_urls")),
    )


def _valid_evidence(data: dict[str, Any]) -> EvidenceItem | None:
    sentence = str(data.get("sentence") or "").strip()
    source_url = str(data.get("source_url") or "").strip()
    parsed = urlparse(source_url)
    if not sentence or parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    evidence_id = str(data.get("evidence_id") or "").strip()
    retrieved_at = str(data.get("retrieved_at") or "").strip()
    if not evidence_id or not retrieved_at:
        return None
    return EvidenceItem(
        evidence_id=evidence_id,
        source_url=source_url,
        page_id=data.get("page_id"),
        revision_id=data.get("revision_id"),
        section=data.get("section"),
        sentence=sentence,
        retrieved_at=retrieved_at,
    )


def _evidence_backed_edges(
    rows: list[dict[str, Any]], *, require_evidence: bool,
) -> list[EvidenceBackedEdge]:
    results: list[EvidenceBackedEdge] = []
    for row in rows:
        evidence: dict[str, EvidenceItem] = {}
        for raw in row["evidence"]:
            item = _valid_evidence(raw)
            if item:
                evidence.setdefault(item.evidence_id, item)
        if evidence or not require_evidence:
            results.append(EvidenceBackedEdge(
                source=_entity_summary(row["source"]),
                edge=_graph_edge(row["edge"], len(evidence)),
                target=_entity_summary(row["target"]),
                evidence=list(evidence.values()),
                context_club_id=row["edge"].get("context_club_id"),
            ))
    return results


class Neo4jChatRepository:
    """Chat-facing, read-only repository over the active Neo4j snapshot."""

    def __init__(
        self,
        queries: Neo4jQueryService,
        *,
        expected_snapshot_id: str,
        require_snapshot_match: bool,
    ) -> None:
        self.queries = queries
        snapshot = queries.active_snapshot()
        if not snapshot or not snapshot.get("snapshot_id"):
            raise RuntimeError("Neo4j chưa có active graph snapshot")
        self.snapshot_id = str(snapshot["snapshot_id"])
        self.snapshot_created_at = snapshot.get("created_at")
        if require_snapshot_match and self.snapshot_id != expected_snapshot_id:
            raise RuntimeError(
                "Neo4j active snapshot không khớp snapshot của API: "
                f"{self.snapshot_id} != {expected_snapshot_id}"
            )

    def search_entities(self, terms: str, *, limit: int) -> list[RetrievedEntity]:
        rows = self.queries.search_any(terms, limit=limit)
        return [
            RetrievedEntity(summary=_entity_summary(row["entity"]), metrics=row["entity"])
            for row in rows
        ]

    @cached_property
    def entity_name_index(self) -> EntityNameIndex:
        return EntityNameIndex([
            RetrievedEntity(summary=_entity_summary(row["entity"]), metrics=row["entity"])
            for row in self.queries.entity_catalog(self.snapshot_id)
        ])

    def entity_profiles(self, entity_ids: list[str]) -> dict[str, EntityProfile]:
        """Hồ sơ infobox của các thực thể có hồ sơ, theo entity_id."""
        result: dict[str, EntityProfile] = {}
        for row in self.queries.entity_profiles(self.snapshot_id, entity_ids):
            data = row["entity"]
            entity = Entity.model_validate({key: data[key] for key in Entity.model_fields if key in data})
            if profile := EntityProfile.from_entity(entity):
                result[entity.entity_id] = profile
        return result

    def metric_results(self, query: MetricQuery) -> list[dict[str, Any]]:
        return self.queries.metric_results(
            snapshot_id=self.snapshot_id,
            metric=query.metric,
            descending=query.descending,
            limit=query.limit + (1 if query.exact_degree is not None else 0),
            exact_degree=query.exact_degree,
            entity_type=query.entity_type,
            players_only=query.players_only,
            teammates_of=query.teammates_of,
            entity_ids=query.displayed_ids,
        )

    def graph_analytics(self, *, limit: int) -> GraphAnalytics | None:
        data = self.queries.graph_analytics(limit=limit)
        if not data:
            return None

        def entities(key: str) -> list[RetrievedEntity]:
            return [
                RetrievedEntity(
                    summary=_entity_summary(row["entity"]),
                    metrics=row["entity"],
                )
                for row in data[key]
            ]

        return GraphAnalytics(
            snapshot=data["snapshot"],
            relation_counts=data["relation_counts"],
            top_degree=entities("top_degree"),
            top_pagerank=entities("top_pagerank"),
            communities=data["communities"],
        )

    def relation_totals(self, query: AggregateQuery) -> list[dict[str, Any]]:
        return self.queries.relation_totals(
            self.snapshot_id,
            edge_types=list(query.edge_types),
            entity_type=query.node_type,
            descending=query.descending,
            limit=query.limit,
        )

    def entities_matching_all(self, query: FindQuery) -> list[dict[str, Any]]:
        return self.queries.entities_matching_all(
            self.snapshot_id,
            entity_type=query.node_type,
            conditions=[
                {"target_id": target_id, "edge_types": list(edge_types)}
                for _, edge_types, target_id, _ in query.conditions
            ],
            limit=query.limit,
        )

    def teammate_counts(self, entity_ids: list[str]) -> list[dict[str, Any]]:
        return self.queries.teammate_counts(self.snapshot_id, entity_ids)

    def paths(
        self,
        source_id: str,
        target_id: str,
        *,
        max_hops: int,
        limit: int,
        direction: Literal["both", "outgoing"],
        excluded_ids: set[str] | None = None,
    ) -> list[PathResult]:
        rows = self.queries.paths(
            source_id,
            target_id,
            max_hops=max_hops,
            limit=limit,
            direction=direction,
            excluded_ids=excluded_ids,
        )
        return [
            PathResult(
                hops=int(row["hops"]),
                nodes=[_entity_summary(node) for node in row["nodes"]],
                edges=[_graph_edge(edge) for edge in row["edges"]],
            )
            for row in rows
        ]

    def club_teammates(
        self, player_id: str, club_id: str, *,
        other_id: str | None = None, seasons: tuple[str, ...] = (),
    ) -> list[EvidenceBackedEdge]:
        rows = self.queries.club_teammate_edges(
            player_id, club_id, other_id=other_id, seasons=seasons,
        )
        return _evidence_backed_edges(rows, require_evidence=True)

    def dated_club_memberships(
        self, player_id: str, club_id: str | None, *, other_id: str | None = None,
    ) -> list[EvidenceBackedEdge]:
        rows = self.queries.dated_club_memberships(player_id, club_id, other_id=other_id)
        return _evidence_backed_edges(rows, require_evidence=True)

    def club_edges(
        self, person_ids: list[str], relation_types: tuple[str, ...] = ("PLAYED_FOR", "LOANED_TO"),
    ) -> list[EvidenceBackedEdge]:
        rows = self.queries.club_edges(person_ids, relation_types)
        return _evidence_backed_edges(rows, require_evidence=True)

    def context_edges(
        self,
        entity_ids: list[str],
        path_edge_ids: list[str],
        *,
        limit: int,
        require_evidence: bool,
        relation_types: set[str],
        include_neighbors: bool,
        neighbor_ids: tuple[str, ...] = (),
    ) -> list[EvidenceBackedEdge]:
        rows = self.queries.context_edges(
            entity_ids,
            path_edge_ids,
            limit=limit,
            relation_types=relation_types,
            include_neighbors=include_neighbors,
            neighbor_ids=neighbor_ids,
        )
        return _evidence_backed_edges(rows, require_evidence=require_evidence)
