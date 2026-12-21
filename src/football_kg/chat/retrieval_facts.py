from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from football_kg.api.schemas import ChatCitation, EntitySummary, ReasoningEdge
from football_kg.chat.entity_resolution import is_season_title
from football_kg.chat.neo4j_repository import cite_edge
from football_kg.chat.relation_scope import supports_country

if TYPE_CHECKING:
    from football_kg.chat.neo4j_repository import EvidenceBackedEdge
    from football_kg.chat.relation_scope import RelationScope
    from football_kg.config import ChatRetrievalSection


RELATION_LABELS = {
    "PLAYED_FOR": "từng thi đấu cho",
    "LOANED_TO": "từng được cho mượn đến",
    "MANAGED_CLUB": "từng dẫn dắt",
    "TEAMMATE_OF": "từng là đồng đội của",
    "COACHED_PLAYER": "từng huấn luyện",
    "TRANSFERRED_TO": "từng chuyển đến",
    "ASSISTANT_TO": "từng làm trợ lý cho",
    "TACTICALLY_INFLUENCED_BY": "chịu ảnh hưởng chiến thuật từ",
    "REPRESENTED_BY": "được đại diện bởi",
    "BROKERED_TRANSFER": "từng môi giới chuyển nhượng cho",
    "CONFLICTED_WITH": "từng có mâu thuẫn với",
    "LEFT_CLUB_DUE_TO_CONFLICT": "từng rời CLB",
}
# Nhãn khi thực thể được hỏi nằm ở đầu cuối của cạnh (Haaland ← COACHED_PLAYER ← Pep).
INCOMING_RELATION_LABELS = {
    "PLAYED_FOR": "có cầu thủ",
    "LOANED_TO": "từng nhận cho mượn",
    "MANAGED_CLUB": "từng được dẫn dắt bởi",
    "TEAMMATE_OF": "từng là đồng đội của",
    "COACHED_PLAYER": "từng được huấn luyện bởi",
    "TRANSFERRED_TO": "từng chiêu mộ",
    "ASSISTANT_TO": "từng có trợ lý",
    "TACTICALLY_INFLUENCED_BY": "từng ảnh hưởng chiến thuật đến",
    "REPRESENTED_BY": "từng là người đại diện của",
    "BROKERED_TRANSFER": "từng được môi giới chuyển nhượng bởi",
    "CONFLICTED_WITH": "từng có mâu thuẫn với",
    "LEFT_CLUB_DUE_TO_CONFLICT": "từng có người rời CLB vì mâu thuẫn",
}


@dataclass
class EdgeFacts:
    fact_lines: list[str] = field(default_factory=list)
    citations: list[ChatCitation] = field(default_factory=list)
    citation_numbers: dict[str, int] = field(default_factory=dict)
    cited_edges: dict[str, ReasoningEdge] = field(default_factory=dict)
    accepted_edge_ids: set[str] = field(default_factory=set)
    edge_citations: dict[str, str] = field(default_factory=dict)
    direct_targets: dict[str, tuple[EntitySummary, set[int]]] = field(default_factory=dict)
    direct_relations: dict[str, list[str]] = field(default_factory=dict)
    pair_facts: list[str] = field(default_factory=list)
    timed_rows: list[tuple[EvidenceBackedEdge, str]] = field(default_factory=list)
    has_temporal_evidence: bool = False


def collect_edge_facts(
    edge_rows: list[EvidenceBackedEdge],
    entities: list[EntitySummary],
    relation_types: set[str],
    excluded_ids: set[str],
    scope: RelationScope | None,
    settings: ChatRetrievalSection,
) -> EdgeFacts:
    facts = EdgeFacts()
    named_ids = {entity.entity_id for entity in entities}
    scoped_neighbors = scope is not None and scope.needs_neighbors
    for row in edge_rows:
        if not _edge_matches_scope(row, relation_types, excluded_ids, scope):
            continue
        if len(facts.fact_lines) >= settings.max_edges:
            break
        markers = _register_citations(row, facts, settings.max_citations)
        if settings.require_evidence and not markers:
            continue
        edge = row.edge
        period = ""
        if edge.start_year or edge.end_year:
            period = f" ({edge.start_year or '?'}–{edge.end_year or '?'})"
            facts.has_temporal_evidence = True
        elif edge.seasons:
            period = f" (seasons: {', '.join(edge.seasons)})"
            facts.has_temporal_evidence = True
        suffix = f" {' '.join(dict.fromkeys(markers))}" if markers else ""
        facts.fact_lines.append(
            f"- {row.source.name} --{edge.relation_type}--> {row.target.name}{period}{suffix}"
        )
        facts.accepted_edge_ids.add(edge.edge_id)
        if markers:
            facts.edge_citations[edge.edge_id] = markers[0]
        if markers and scope and scope.time_question:
            facts.timed_rows.append((row, markers[0]))
        if (relation_types or len(entities) == 1) and (
            len(entities) == 1 or scoped_neighbors or (scope and scope.shared)
        ):
            _record_direct_target(row, facts, named_ids, len(entities), scoped_neighbors, scope)
        elif len(entities) >= 2 and {edge.source_id, edge.target_id} <= named_ids:
            relation = RELATION_LABELS.get(edge.relation_type)
            if relation and markers:
                facts.pair_facts.append(f"{row.source.name} {relation} {row.target.name}{period} {markers[0]}.")
    return facts


def _edge_matches_scope(
    row: EvidenceBackedEdge,
    relation_types: set[str],
    excluded_ids: set[str],
    scope: RelationScope | None,
) -> bool:
    if relation_types and row.edge.relation_type not in relation_types:
        return False
    edge = row.edge
    if {edge.source_id, edge.target_id} & excluded_ids:
        return False
    if relation_types and (is_season_title(row.source.name) or is_season_title(row.target.name)):
        return False
    if scope and scope.years:
        start, end = scope.years
        if edge.start_year is None and edge.end_year is None:
            return False
        if (start and (edge.end_year or edge.start_year or 0) < start) or (
            end and (edge.start_year or edge.end_year or 0) > end
        ):
            return False
    if scope and scope.country:
        clubs = [node for node in (row.source, row.target) if node.entity_type == "Club"]
        if not clubs or not any(
            supports_country(
                node.country, [node.name, *node.aliases],
                [item.sentence for item in row.evidence], scope.country,
            )
            for node in clubs
        ):
            return False
    return True


def _register_citations(row: EvidenceBackedEdge, facts: EdgeFacts, limit: int) -> list[str]:
    markers: list[str] = []
    for evidence in row.evidence:
        if (
            evidence.evidence_id not in facts.citation_numbers
            and len(facts.citations) < limit
        ):
            facts.citation_numbers[evidence.evidence_id] = len(facts.citations) + 1
            facts.citations.append(
                ChatCitation(
                    index=len(facts.citations) + 1,
                    title=evidence.section or row.source.name,
                    url=evidence.source_url,
                    sentence=evidence.sentence,
                )
            )
        citation_number = facts.citation_numbers.get(evidence.evidence_id)
        if citation_number is not None:
            markers.append(f"[{citation_number}]")
            cite_edge(facts.cited_edges, row, citation_number)
    return markers


def _record_direct_target(
    row: EvidenceBackedEdge,
    facts: EdgeFacts,
    named_ids: set[str],
    entity_count: int,
    scoped_neighbors: bool,
    scope: RelationScope | None,
) -> None:
    edge = row.edge
    outgoing = row.source.entity_id in named_ids
    target = row.target if outgoing else row.source
    if entity_count > 1 and (not scoped_neighbors or target.entity_type != "Club"):
        if not (scope and scope.shared):
            return
    if not (scope and scope.shared) and target.entity_id in named_ids and entity_count > 1:
        return
    if target is not None:
        current = facts.direct_targets.setdefault(target.entity_id, (target, set()))
        current[1].update(
            facts.citation_numbers[item.evidence_id]
            for item in row.evidence
            if item.evidence_id in facts.citation_numbers
        )
        labels = RELATION_LABELS if outgoing else INCOMING_RELATION_LABELS
        listed = facts.direct_relations.setdefault(
            labels.get(edge.relation_type, "có liên kết với"), [],
        )
        if target.entity_id not in listed:
            listed.append(target.entity_id)
