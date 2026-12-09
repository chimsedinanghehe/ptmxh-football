from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from football_kg.api.schemas import ChatCitation, EntitySummary, PathResult
from football_kg.chat.club_teammates import (
    ClubAnswer,
    answer_club_teammates,
    answer_dated_teammates,
    answer_shared_club,
    asks_for_shared_club,
)
from football_kg.chat.entity_resolution import contains_phrase as _contains_phrase
from football_kg.chat.entity_resolution import is_season_title
from football_kg.chat.entity_resolution import normalize as _normalize
from football_kg.chat.neo4j_repository import EvidenceBackedEdge, Neo4jChatRepository, RetrievedEntity
from football_kg.chat.question_terms import (
    _analytics_categories,
    _expanded_question,
    _relation_types_for_question,
)
from football_kg.chat.retrieval_analytics import retrieve_analytics
from football_kg.chat.retrieval_facts import (
    INCOMING_RELATION_LABELS as INCOMING_RELATION_LABELS,
)
from football_kg.chat.retrieval_facts import RELATION_LABELS, EdgeFacts, collect_edge_facts
from football_kg.config import ChatRetrievalSection

if TYPE_CHECKING:
    from football_kg.chat.question_plan import QuestionPlan
    from football_kg.chat.relation_scope import RelationScope


@dataclass
class GroundedContext:
    text: str
    citations: list[ChatCitation] = field(default_factory=list)
    entities: list[EntitySummary] = field(default_factory=list)
    fact_count: int = 0
    analytics_fact_count: int = 0
    paths: list[PathResult] = field(default_factory=list)
    network_insights: list[str] = field(default_factory=list)
    reasoning_type: str = "none"
    fallback_answer: str | None = None
    analytics_answer: str | None = None
    listed_targets: list[EntitySummary] = field(default_factory=list)
    verified_answer: str | None = None
    insufficient_answer: str | None = None
    partial_answer: bool = False


def _verified_path_answer(path: PathResult, edge_citations: dict[str, str]) -> str | None:
    if any(edge.edge_id not in edge_citations for edge in path.edges):
        return None
    names = {node.entity_id: node.name for node in path.nodes}
    steps = []
    for index, edge in enumerate(path.edges, start=1):
        label = RELATION_LABELS.get(edge.relation_type, "có liên kết với")
        steps.append(
            f"{index}. {names[edge.source_id]} {label} {names[edge.target_id]}. "
            f"{edge_citations[edge.edge_id]}"
        )
    heading = (
        f"Đồ thị ghi nhận liên kết gián tiếp qua {path.hops} bước giữa "
        f"{path.nodes[0].name} và {path.nodes[-1].name}. "
        "Snapshot chưa xác nhận quan hệ trực tiếp."
    )
    return "\n".join([heading, *steps])


def _mentioned_entities(
    question: str,
    repo: Neo4jChatRepository,
    settings: ChatRetrievalSection,
    *,
    allow_fuzzy: bool = True,
) -> list[RetrievedEntity]:
    normalized = _expanded_question(question, settings)
    stopwords = {_normalize(item) for item in settings.stopwords}
    tokens = [
        token
        for token in normalized.split()
        if token not in stopwords and len(token) >= settings.min_token_length
    ]
    if not tokens:
        return []
    terms = " ".join(tokens)
    candidates = repo.search_entities(terms, limit=settings.candidate_limit)

    exact: list[tuple[int, str, RetrievedEntity]] = []
    for candidate in candidates:
        entity = candidate.summary
        values = {entity.name, entity.canonical_title or "", *entity.aliases}
        mentioned = [
            value
            for value in {_normalize(item) for item in values if item}
            if len(value) >= settings.min_token_length and _contains_phrase(normalized, value)
        ]
        if mentioned:
            longest = max(mentioned, key=len)
            exact.append((-len(longest), entity.name.casefold(), candidate))
    exact.sort(key=lambda item: (item[0], item[1]))
    if exact:
        return [item[2] for item in exact[: settings.entity_limit]]
    return candidates[: settings.entity_limit] if allow_fuzzy else []


def _shortest_unique_paths(paths: list[PathResult]) -> list[PathResult]:
    if not paths:
        return []
    shortest_hops = min(path.hops for path in paths)
    selected: list[PathResult] = []
    seen: set[tuple[tuple[str, str, str, str], ...]] = set()
    for path in paths:
        if path.hops != shortest_hops:
            continue
        signature = tuple(
            (
                path.nodes[index].entity_id,
                edge.relation_type,
                path.nodes[index + 1].entity_id,
                "forward" if edge.source_id == path.nodes[index].entity_id else "reverse",
            )
            for index, edge in enumerate(path.edges)
        )
        if signature not in seen:
            seen.add(signature)
            selected.append(path)
    return selected


def _tenure_answer(
    timed_rows: list[tuple[EvidenceBackedEdge, str]],
    operation: str,
) -> str | None:
    by_player: dict[str, list[tuple[EvidenceBackedEdge, str]]] = {}
    for row, citation in timed_rows:
        if row.edge.relation_type == "PLAYED_FOR" and row.edge.start_year is not None:
            by_player.setdefault(row.source.entity_id, []).append((row, citation))
    if len(by_player) != 2:
        return None
    first, second = by_player.values()
    if any(len({(row.target.entity_id, row.edge.start_year, row.edge.end_year) for row, _ in group}) != 1 for group in (first, second)):
        return None
    (left, left_citation), (right, right_citation) = first[0], second[0]
    if left.target.entity_id != right.target.entity_id:
        return None
    start_a, start_b = left.edge.start_year, right.edge.start_year
    references = " ".join(dict.fromkeys((left_citation, right_citation)))
    if operation == "start_year":
        return (
            f"Bảng sự nghiệp ghi {left.source.name} bắt đầu thi đấu cho {left.target.name} năm "
            f"{start_a}, còn {right.source.name} bắt đầu năm {start_b}. {references}"
        )
    if left.edge.end_year is None or right.edge.end_year is None:
        return None
    assert start_a is not None and start_b is not None
    start, end = max(start_a, start_b), min(left.edge.end_year, right.edge.end_year)
    if start > end:
        return f"Hai giai đoạn được ghi nhận tại {left.target.name} không giao nhau. {references}"
    return (
        f"Giai đoạn thi đấu được ghi nhận tại {left.target.name} giao nhau từ năm {start} đến {end}. "
        f"Nguồn chưa xác nhận từng mùa cụ thể. {references}"
    )


def _transfer_year_answer(
    timed_rows: list[tuple[EvidenceBackedEdge, str]], citation_numbers: dict[str, int],
) -> str | None:
    candidates: dict[tuple[str, str, int], str] = {}
    for row, citation in timed_rows:
        if row.edge.relation_type != "TRANSFERRED_TO":
            continue
        if row.edge.start_year:
            candidates[row.source.name, row.target.name, row.edge.start_year] = citation
            continue
        years = {
            int(year): citation_numbers[evidence.evidence_id]
            for evidence in row.evidence
            if evidence.evidence_id in citation_numbers
            if re.search(r"\b(?:transfer(?:red)?|joined|sign(?:ed|ing)?)\b", evidence.sentence.casefold())
            for year in re.findall(r"\b(?:19|20)\d{2}\b", evidence.sentence)
        }
        if len(years) == 1:
            year, index = next(iter(years.items()))
            candidates[row.source.name, row.target.name, year] = f"[{index}]"
    if len(candidates) != 1:
        return None
    (source, target, year), citation = next(iter(candidates.items()))
    return f"{source} chuyển đến {target} năm {year}. {citation}"


def retrieve_graph_context(
    question: str,
    repo: Neo4jChatRepository,
    settings: ChatRetrievalSection,
    *,
    plan: "QuestionPlan | None" = None,
) -> GroundedContext:
    if plan is None:
        analytics_categories = _analytics_categories(question, settings)
        matched = _mentioned_entities(question, repo, settings, allow_fuzzy=not analytics_categories)
        relation_types = _relation_types_for_question(question, settings)
    else:
        analytics_categories = plan.analytics_categories
        matched = plan.entities
        relation_types = plan.relation_types
    analytics_requested = bool(analytics_categories)
    entities = [item.summary for item in matched]
    scope = plan.scope if plan else None
    semantic_intent = plan.semantic_intent if plan else None
    if not analytics_requested:
        scoped = _scoped_club_answer(
            question, repo, settings, entities, relation_types,
            scope=scope, semantic_intent=semantic_intent,
            seasons=plan.seasons if plan and semantic_intent is not None else None,
        )
        if scoped is not None:
            return _club_context(scoped, entities)
    entity_ids = [item.entity_id for item in entities]
    excluded_ids = plan.excluded_ids if plan else set()

    path_requested = semantic_intent in {"path", "relationship"} if semantic_intent is not None else any(
        _contains_phrase(_normalize(question), term) for term in ("duong di", "duong lien ket", "lien he")
    )
    analytics_only = analytics_requested and not relation_types and not path_requested
    direct_only = bool(relation_types and not path_requested)
    paths: list[PathResult] = []
    if len(entity_ids) >= 2 and not analytics_only and not direct_only and not (scope and scope.shared):
        paths = _shortest_unique_paths(
            repo.paths(
                entity_ids[0],
                entity_ids[1],
                max_hops=settings.max_hops,
                limit=settings.path_limit,
                direction=settings.direction,
                **({"excluded_ids": excluded_ids} if excluded_ids else {}),
            )
        )

    edge_rows = [] if analytics_only else _retrieve_context_edges(
        repo, settings, entities, paths, scope=scope, relation_types=relation_types,
        allowed_neighbors=plan.allowed_neighbors if plan else None,
    )

    facts = collect_edge_facts(edge_rows, entities, relation_types, excluded_ids, scope, settings)

    if (
        not facts.fact_lines and relation_types == {"TEAMMATE_OF"}
        and len(entities) in {1, 2}
        and all(entity.entity_type == "Person" for entity in entities)
        and not (scope and (scope.shared or scope.years or scope.country or scope.time_question))
        and not (plan and plan.seasons)
    ):
        overlap = answer_dated_teammates(
            repo, entities[0], other=entities[1] if len(entities) == 2 else None,
            max_citations=settings.max_citations, result_limit=scope.result_limit if scope else None,
            excluded_ids=excluded_ids,
        )
        return _club_context(overlap, entities)

    paths = [
        path
        for path in paths
        if all(edge.edge_id in facts.accepted_edge_ids for edge in path.edges)
    ]

    network_insights, analytics_lines, analytics_answer = retrieve_analytics(
        question, repo, settings, analytics_categories=analytics_categories, matched=matched,
        relation_types=relation_types, analytics_only=analytics_only, plan=plan,
    )

    text = _render_context(
        repo.snapshot_id, entities, paths, network_insights, analytics_lines, facts,
    )

    if network_insights or analytics_lines:
        reasoning_type = "network_analysis"
    elif paths and paths[0].hops > 1:
        reasoning_type = "multi_hop"
    elif facts.fact_lines:
        reasoning_type = "direct"
    else:
        reasoning_type = "none"

    short_scope = scope is None or not scope.time_question
    fallback_answer, listed_targets = _list_fallback(entities, scope, short_scope, facts)

    verified_answer = None
    if plan and plan.compare_tenures:
        verified_answer = _tenure_answer(facts.timed_rows, plan.compare_tenures)
    elif scope and scope.time_question and "TRANSFERRED_TO" in relation_types:
        verified_answer = _transfer_year_answer(facts.timed_rows, facts.citation_numbers)
    if not verified_answer and len(entities) == 2 and short_scope:
        if facts.pair_facts and not analytics_requested and not relation_types:
            verified_answer = "\n".join(dict.fromkeys(facts.pair_facts))
        elif not facts.pair_facts and paths and paths[0].hops > 1:
            rendered = _verified_path_answer(paths[0], facts.edge_citations)
            if rendered:
                metrics = []
                for item in matched:
                    for kind, label in (("pagerank", "PageRank"), ("degree", "bậc")):
                        value = item.metrics.get(kind)
                        if kind in analytics_categories and value is not None:
                            metrics.append(f"{item.summary.name} có {label} {value}.")
                verified_answer = "\n".join([*metrics, rendered])
            elif not analytics_requested:
                return GroundedContext(text="", entities=entities)
        elif not relation_types and not facts.pair_facts and not analytics_requested:
            # An incomplete path cannot justify a claim involving both endpoints.
            return GroundedContext(text="", entities=entities)

    return GroundedContext(
        text=text,
        citations=facts.citations,
        entities=entities,
        fact_count=len(facts.fact_lines),
        analytics_fact_count=len(network_insights) + len(analytics_lines),
        paths=paths,
        network_insights=network_insights,
        reasoning_type=reasoning_type,
        fallback_answer=fallback_answer,
        analytics_answer=analytics_answer,
        listed_targets=listed_targets,
        verified_answer=verified_answer,
    )



def _scoped_club_answer(
    question: str,
    repo: Neo4jChatRepository,
    settings: ChatRetrievalSection,
    entities: list[EntitySummary],
    relation_types: set[str],
    *,
    scope: RelationScope | None,
    semantic_intent: str | None,
    seasons: tuple[str, ...] | None,
) -> ClubAnswer | None:
    people = [entity for entity in entities if entity.entity_type == "Person"]
    clubs = [entity for entity in entities if entity.entity_type == "Club"]
    shared_club = (
        semantic_intent == "shared_club" if semantic_intent is not None
        else asks_for_shared_club(question)
    )
    if len(people) == len(entities) == 2 and shared_club:
        return answer_shared_club(
            repo, people[0], people[1], max_citations=settings.max_citations,
            country=scope.country if scope else (),
        )
    if (
        "TEAMMATE_OF" in relation_types
        and relation_types <= {"TEAMMATE_OF", "PLAYED_FOR", "LOANED_TO"}
        and len(clubs) == 1 and len(people) in {1, 2} and len(entities) == len(people) + 1
    ):
        return answer_club_teammates(
            repo, question, people[0], clubs[0],
            other=people[1] if len(people) == 2 else None,
            max_citations=settings.max_citations,
            requested_seasons=seasons,
        )
    return None


def _club_context(answer: ClubAnswer, entities: list[EntitySummary]) -> GroundedContext:
    return GroundedContext(
        text="\n".join(answer.facts),
        entities=entities,
        citations=answer.citations,
        fact_count=len(answer.facts),
        reasoning_type="direct" if answer.facts else "none",
        verified_answer=answer.answer if answer.facts else None,
        insufficient_answer=answer.answer if not answer.facts else None,
        partial_answer=answer.partial,
    )


def _retrieve_context_edges(
    repo: Neo4jChatRepository,
    settings: ChatRetrievalSection,
    entities: list[EntitySummary],
    paths: list[PathResult],
    *,
    scope: RelationScope | None,
    relation_types: set[str],
    allowed_neighbors: set[str] | None,
) -> list[EvidenceBackedEdge]:
    entity_ids = [item.entity_id for item in entities]
    scoped_neighbors = scope is not None and scope.needs_neighbors
    path_edge_ids = list(
        dict.fromkeys(edge.edge_id for path in paths for edge in path.edges)
    )
    if scope and scope.shared:
        neighbors = []
        for entity_id in entity_ids:
            rows = repo.context_edges(
                [entity_id], [], limit=100, require_evidence=settings.require_evidence,
                relation_types=relation_types, include_neighbors=True,
            )
            neighbors.append({
                row.target.entity_id if row.source.entity_id == entity_id else row.source.entity_id: row
                for row in rows
                if not (is_season_title(row.source.name) or is_season_title(row.target.name))
            })
        shared_ids = neighbors[0].keys() & neighbors[1].keys()
        if allowed_neighbors:
            shared_ids &= allowed_neighbors
        return [rows[identifier] for identifier in sorted(shared_ids) for rows in neighbors]
    people = [entity.entity_id for entity in entities if entity.entity_type == "Person"]
    centers = people if scoped_neighbors and len(people) == 1 else entity_ids
    return repo.context_edges(
        centers,
        [] if scoped_neighbors else path_edge_ids,
        limit=100 if scoped_neighbors or (scope and scope.years) else settings.max_edges,
        require_evidence=settings.require_evidence,
        relation_types=relation_types,
        include_neighbors=(
            len(centers) == 1 or scoped_neighbors or settings.include_neighbors_for_multi_entity
        ),
    )


def _render_context(
    snapshot_id: str,
    entities: list[EntitySummary],
    paths: list[PathResult],
    network_insights: list[str],
    analytics_lines: list[str],
    facts: EdgeFacts,
) -> str:
    lines = [f"SNAPSHOT: {snapshot_id}", "", "MATCHED ENTITIES:"]
    if entities:
        for entity in entities:
            roles = ", ".join(entity.roles) or "unknown role"
            lines.append(
                f"- {entity.name} ({entity.entity_type}; {roles}; id={entity.entity_id})"
            )
    else:
        lines.append("- none")

    if paths:
        lines.extend(["", "EVIDENCE-BACKED PATHS:"])
        for index, path in enumerate(paths, start=1):
            chain = path.nodes[0].name
            for step, (edge, node) in enumerate(zip(path.edges, path.nodes[1:], strict=True)):
                current = path.nodes[step]
                if edge.source_id == current.entity_id:
                    chain += f" --{edge.relation_type}--> {node.name}"
                else:
                    chain += f" <--{edge.relation_type}-- {node.name}"
            lines.append(f"- Path {index} ({path.hops} hops): {chain}")

    if network_insights or analytics_lines:
        lines.extend(["", "VERIFIED SNAPSHOT ANALYTICS:"])
        lines.extend(f"- {insight}" for insight in network_insights)
        lines.extend(f"- {line}" for line in analytics_lines)

    lines.extend(["", "EVIDENCE-BACKED GRAPH FACTS:"])
    lines.extend(facts.fact_lines or ["- none"])
    lines.extend(["", "EVIDENCE:"])
    if facts.citations:
        for citation in facts.citations:
            lines.append(f"[{citation.index}] {citation.sentence}\n    Source: {citation.url}")
    else:
        lines.append("- none")
    return "\n".join(lines)



def _list_fallback(
    entities: list[EntitySummary],
    scope: RelationScope | None,
    short_scope: bool,
    facts: EdgeFacts,
) -> tuple[str | None, list[EntitySummary]]:
    fallback_answer = None
    listed_targets = []
    if facts.direct_targets and short_scope:
        selected = list(facts.direct_targets)[: scope.result_limit if scope else None]
        listed_targets = [facts.direct_targets[identifier][0] for identifier in selected]
        groups = []
        for label, identifiers in facts.direct_relations.items():
            values = []
            for identifier in identifiers:
                if identifier in selected:
                    target, indexes = facts.direct_targets[identifier]
                    values.append(f"{target.name} [{', '.join(map(str, sorted(indexes)))}]")
            if values:
                groups.append((label, ", ".join(values)))
        subject = "Cả hai" if scope and scope.shared else entities[0].name
        if len(groups) == 1:
            fallback_answer = f"{subject} {groups[0][0]}: {groups[0][1]}."
        else:
            fallback_answer = "\n".join([
                f"{subject}:",
                *(f"- {label[0].upper()}{label[1:]}: {values}." for label, values in groups),
            ])
    elif facts.pair_facts and (short_scope or facts.has_temporal_evidence):
        fallback_answer = "\n".join(dict.fromkeys(facts.pair_facts))
    return fallback_answer, listed_targets
