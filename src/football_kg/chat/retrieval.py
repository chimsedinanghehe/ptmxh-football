from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from football_kg.api.schemas import ChatCitation, CommunityReport, EntitySummary, PathResult
from football_kg.chat.club_teammates import (
    answer_club_teammates,
    answer_dated_teammates,
    answer_shared_club,
    asks_for_shared_club,
)
from football_kg.chat.entity_resolution import contains_phrase as _contains_phrase
from football_kg.chat.entity_resolution import is_season_title
from football_kg.chat.entity_resolution import normalize as _normalize
from football_kg.chat.neo4j_repository import EvidenceBackedEdge, Neo4jChatRepository, RetrievedEntity
from football_kg.chat.relation_scope import supports_country
from football_kg.config import ChatRetrievalSection

if TYPE_CHECKING:
    from football_kg.chat.understanding import QuestionPlan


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


def _expanded_question(question: str, settings: ChatRetrievalSection) -> str:
    normalized = _normalize(question)
    expansions = {
        _normalize(key): _normalize(value)
        for key, value in settings.query_expansions.items()
    }
    return " ".join(
        expansions.get(token, token)
        for token in normalized.split()
    )


@dataclass
class GroundedContext:
    text: str
    citations: list[ChatCitation] = field(default_factory=list)
    entities: list[EntitySummary] = field(default_factory=list)
    fact_count: int = 0
    analytics_fact_count: int = 0
    paths: list[PathResult] = field(default_factory=list)
    network_insights: list[str] = field(default_factory=list)
    search_mode: str = "none"
    community_reports: list[CommunityReport] = field(default_factory=list)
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


def _analytics_categories(
    question: str, settings: ChatRetrievalSection
) -> set[str]:
    normalized = _expanded_question(question, settings)
    requested = any(
        _contains_phrase(normalized, term)
        for raw_term in settings.analytics_terms
        if (term := _normalize(raw_term))
    )
    if not requested:
        return set()
    categories = {
        category
        for category, terms in settings.analytics_intents.items()
        if any(
            _contains_phrase(normalized, term)
            for raw_term in terms
            if (term := _normalize(raw_term))
        )
    }
    return categories or set(settings.analytics_intents)


def _relation_types_for_question(
    question: str, settings: ChatRetrievalSection
) -> set[str]:
    lead, separator, main = question.partition(",")
    if separator and _normalize(lead).startswith(("truoc khi ", "sau khi ", "sau thoi ")):
        main_types = _relation_types_for_question(main, settings)
        if main_types:
            return main_types
    normalized = _expanded_question(question, settings)
    relation_types: set[str] = set()
    for intent in settings.relation_intents.values():
        if any(
            _contains_phrase(normalized, term)
            for raw_term in intent.terms
            if (term := _normalize(raw_term))
        ):
            relation_types.update(intent.relation_types)
    return relation_types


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
    search_mode = "global" if analytics_requested and not entities else "local"
    scope = plan.scope if plan else None
    people = [entity for entity in entities if entity.entity_type == "Person"]
    clubs = [entity for entity in entities if entity.entity_type == "Club"]
    scoped = None
    semantic_intent = plan.semantic_intent if plan else None
    shared_club = (
        semantic_intent == "shared_club" if semantic_intent is not None
        else asks_for_shared_club(question)
    )
    if not analytics_requested and len(people) == len(entities) == 2 and shared_club:
        scoped = answer_shared_club(
            repo, people[0], people[1], max_citations=settings.max_citations,
            country=scope.country if scope else (),
        )
    elif (
        "TEAMMATE_OF" in relation_types
        and relation_types <= {"TEAMMATE_OF", "PLAYED_FOR", "LOANED_TO"}
        and not analytics_requested
        and len(clubs) == 1 and len(people) in {1, 2} and len(entities) == len(people) + 1
    ):
        scoped = answer_club_teammates(
            repo, question, people[0], clubs[0],
            other=people[1] if len(people) == 2 else None,
            max_citations=settings.max_citations,
            requested_seasons=plan.seasons if plan and semantic_intent is not None else None,
        )
    if scoped is not None:
        return GroundedContext(
            text="\n".join(scoped.facts), entities=entities, citations=scoped.citations,
            fact_count=len(scoped.facts), reasoning_type="direct" if scoped.facts else "none",
            verified_answer=scoped.answer if scoped.facts else None,
            insufficient_answer=scoped.answer if not scoped.facts else None,
            partial_answer=scoped.partial,
        )
    entity_ids = [item.entity_id for item in entities]
    named_ids = set(entity_ids)
    excluded_ids = plan.excluded_ids if plan else set()
    scoped_neighbors = scope is not None and scope.needs_neighbors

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

    path_edge_ids = list(
        dict.fromkeys(edge.edge_id for path in paths for edge in path.edges)
    )
    if analytics_only:
        edge_rows = []
    elif scope and scope.shared:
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
        if plan and plan.allowed_neighbors:
            shared_ids &= plan.allowed_neighbors
        edge_rows = [rows[identifier] for identifier in sorted(shared_ids) for rows in neighbors]
    else:
        people = [entity.entity_id for entity in entities if entity.entity_type == "Person"]
        centers = people if scoped_neighbors and len(people) == 1 else entity_ids
        edge_rows = repo.context_edges(
            centers,
            [] if scoped_neighbors else path_edge_ids,
            limit=100 if scoped_neighbors or (scope and scope.years) else settings.max_edges,
            require_evidence=settings.require_evidence,
            relation_types=relation_types,
            include_neighbors=(
                len(centers) == 1 or scoped_neighbors or settings.include_neighbors_for_multi_entity
            ),
        )

    citations: list[ChatCitation] = []
    citation_numbers: dict[str, int] = {}
    fact_lines: list[str] = []
    accepted_edge_ids: set[str] = set()
    edge_citations: dict[str, str] = {}
    direct_targets: dict[str, tuple[EntitySummary, set[int]]] = {}
    direct_relations: dict[str, list[str]] = {}  # nhãn quan hệ → id thực thể đích
    pair_facts: list[str] = []
    timed_rows: list[tuple[EvidenceBackedEdge, str]] = []
    has_temporal_evidence = False
    for row in edge_rows:
        if relation_types and row.edge.relation_type not in relation_types:
            continue
        edge = row.edge
        if {edge.source_id, edge.target_id} & excluded_ids:
            continue
        if relation_types and (is_season_title(row.source.name) or is_season_title(row.target.name)):
            continue
        if scope and scope.years:
            start, end = scope.years
            if edge.start_year is None and edge.end_year is None:
                continue
            if (start and (edge.end_year or edge.start_year or 0) < start) or (
                end and (edge.start_year or edge.end_year or 0) > end
            ):
                continue
        if scope and scope.country:
            clubs = [node for node in (row.source, row.target) if node.entity_type == "Club"]
            if not clubs or not any(
                supports_country(
                    node.country, [node.name, *node.aliases],
                    [item.sentence for item in row.evidence], scope.country,
                )
                for node in clubs
            ):
                continue
        if len(fact_lines) >= settings.max_edges:
            break
        markers: list[str] = []
        for evidence in row.evidence:
            if (
                evidence.evidence_id not in citation_numbers
                and len(citations) < settings.max_citations
            ):
                citation_numbers[evidence.evidence_id] = len(citations) + 1
                citations.append(
                    ChatCitation(
                        index=len(citations) + 1,
                        title=evidence.section or row.source.name,
                        url=evidence.source_url,
                        sentence=evidence.sentence,
                    )
                )
            citation_number = citation_numbers.get(evidence.evidence_id)
            if citation_number is not None:
                markers.append(f"[{citation_number}]")
        if settings.require_evidence and not markers:
            continue
        period = ""
        if edge.start_year or edge.end_year:
            period = f" ({edge.start_year or '?'}–{edge.end_year or '?'})"
            has_temporal_evidence = True
        elif edge.seasons:
            period = f" (seasons: {', '.join(edge.seasons)})"
            has_temporal_evidence = True
        suffix = f" {' '.join(dict.fromkeys(markers))}" if markers else ""
        fact_lines.append(
            f"- {row.source.name} --{edge.relation_type}--> {row.target.name}{period}{suffix}"
        )
        accepted_edge_ids.add(edge.edge_id)
        if markers:
            edge_citations[edge.edge_id] = markers[0]
        if markers and scope and scope.time_question:
            timed_rows.append((row, markers[0]))
        if (relation_types or len(entities) == 1) and (
            len(entities) == 1 or scoped_neighbors or (scope and scope.shared)
        ):
            outgoing = row.source.entity_id in named_ids
            target = row.target if outgoing else row.source
            if len(entities) > 1 and (not scoped_neighbors or target.entity_type != "Club"):
                if not (scope and scope.shared):
                    continue
            if not (scope and scope.shared) and target.entity_id in named_ids and len(entities) > 1:
                continue
            if target is not None:
                current = direct_targets.setdefault(target.entity_id, (target, set()))
                current[1].update(
                    citation_numbers[item.evidence_id]
                    for item in row.evidence
                    if item.evidence_id in citation_numbers
                )
                labels = RELATION_LABELS if outgoing else INCOMING_RELATION_LABELS
                listed = direct_relations.setdefault(
                    labels.get(edge.relation_type, "có liên kết với"), [],
                )
                if target.entity_id not in listed:
                    listed.append(target.entity_id)
        elif len(entities) >= 2 and {edge.source_id, edge.target_id} <= named_ids:
            relation = RELATION_LABELS.get(edge.relation_type)
            if relation and markers:
                pair_facts.append(f"{row.source.name} {relation} {row.target.name}{period} {markers[0]}.")

    if (
        not fact_lines and relation_types == {"TEAMMATE_OF"}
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
        return GroundedContext(
            text="\n".join(overlap.facts), entities=entities, citations=overlap.citations,
            fact_count=len(overlap.facts), reasoning_type="direct" if overlap.facts else "none",
            verified_answer=overlap.answer if overlap.facts else None,
            insufficient_answer=overlap.answer if not overlap.facts else None,
            partial_answer=overlap.partial,
        )

    paths = [
        path
        for path in paths
        if all(edge.edge_id in accepted_edge_ids for edge in path.edges)
    ]

    network_insights: list[str] = []
    if analytics_requested:
        for item in matched:
            metrics = item.metrics
            if metrics.get("pagerank") is None:
                continue
            insight = (
                f"{item.summary.name}: PageRank={float(metrics['pagerank']):.8f}, "
                f"degree={metrics.get('degree')}, core={metrics.get('core_number')}, "
                f"community={metrics.get('community_id')}, "
                f"community_size={metrics.get('community_size')}"
            )
            network_insights.append(insight)

    analytics_lines: list[str] = []
    community_reports: list[CommunityReport] = []
    analytics_answer = None
    if analytics_only and analytics_categories in ({"degree"}, {"pagerank"}) and matched:
        metric = next(iter(analytics_categories))
        if all(item.metrics.get(metric) is not None for item in matched):
            if metric == "degree":
                analytics_answer = "\n".join(
                    f"{item.summary.name} có {item.metrics['degree']} kết nối." for item in matched
                )
            else:
                analytics_answer = "\n".join(
                    f"{item.summary.name} có PageRank {float(item.metrics['pagerank']):.10g}."
                    for item in matched
                )
    if analytics_requested:
        normalized_question = _normalize(question)
        analytics = repo.graph_analytics(limit=settings.analytics_top_limit)
        if analytics is not None:
            snapshot = analytics.snapshot
            if "overview" in analytics_categories:
                overview_values = [
                    f"nodes={snapshot.get('node_count')}",
                    f"source_relationships={snapshot.get('edge_count')}",
                    f"evidence={snapshot.get('evidence_count')}",
                ]
                analytics_lines.append("Graph overview: " + ", ".join(overview_values))
                count_people_and_clubs = _contains_phrase(normalized_question, "bao nhieu nguoi va doi bong")
                if plan:
                    count_people_and_clubs = plan.requests_analytics_detail("people_and_clubs", count_people_and_clubs)
                if analytics_categories == {"overview"} and count_people_and_clubs:
                    nodes = [item.summary for item in repo.entity_name_index.by_id.values()]
                    people = sum(item.entity_type == "Person" for item in nodes)
                    clubs = sum(item.entity_type == "Club" and not is_season_title(item.name) for item in nodes)
                    analytics_answer = f"Dữ liệu ghi nhận {people} người và {clubs} CLB."
                elif analytics_categories == {"overview"}:
                    counts = [
                        f"{int(snapshot[key]):,} {label}".replace(",", ".")
                        for key, label, asked in (
                            ("node_count", "đỉnh", r"\b(?:so|bao nhieu)(?: \w+){0,2} (?:dinh|nut)\b"),
                            ("edge_count", "cạnh", r"\b(?:so|bao nhieu)(?: \w+){0,2} canh\b"),
                        )
                        if snapshot.get(key) is not None and re.search(asked, normalized_question)
                    ]
                    if counts:
                        analytics_answer = f"Đồ thị có {' và '.join(counts)}."

            projection_fields = (
                ("directed_edges", "projection_directed_edges"),
                ("undirected_edges", "projection_undirected_edges"),
                ("parallel_relations_collapsed", "projection_parallel_relations_collapsed"),
                ("self_loops", "projection_self_loops"),
            )
            projection_values = [
                f"{label}={snapshot[key]}"
                for label, key in projection_fields
                if snapshot.get(key) is not None
            ]
            if "overview" in analytics_categories and projection_values:
                analytics_lines.append("Projection: " + ", ".join(projection_values))

            if "relation_counts" in analytics_categories and analytics.relation_counts:
                most_common = _contains_phrase(normalized_question, "xuat hien nhieu nhat")
                if plan:
                    most_common = plan.requests_analytics_detail("most_common_relation", most_common)
                counts = ", ".join(
                    f"{row['relation_type']}={row['edge_count']}"
                    for row in analytics.relation_counts
                )
                analytics_lines.append("Relationship edge counts: " + counts)
                if analytics_categories == {"relation_counts"} and not entities and len(relation_types) == 1:
                    relation_type = next(iter(relation_types))
                    label = {
                        "TEAMMATE_OF": "quan hệ đồng đội",
                        "MANAGED_CLUB": "quan hệ dẫn dắt CLB",
                    }.get(relation_type, f"quan hệ {relation_type}")
                    count = next(
                        (row["edge_count"] for row in analytics.relation_counts if row["relation_type"] == relation_type),
                        0,
                    )
                    formatted = f"{int(count):,}".replace(",", ".")
                    analytics_answer = f"Đồ thị hiện ghi nhận {formatted} {label}."
                elif analytics_categories == {"relation_counts"} and most_common:
                    row = max(analytics.relation_counts, key=lambda item: item["edge_count"])
                    label = {
                        "PLAYED_FOR": "thi đấu cho CLB",
                        "TEAMMATE_OF": "đồng đội",
                        "LOANED_TO": "cho mượn",
                        "MANAGED_CLUB": "dẫn dắt CLB",
                    }.get(row["relation_type"], str(row["relation_type"]))
                    analytics_answer = f"Quan hệ {label} xuất hiện nhiều nhất, với {row['edge_count']} cạnh."

            if "degree" in analytics_categories and analytics.top_degree:
                values = ", ".join(
                    f"{item.summary.name} (degree={item.metrics.get('degree')}, "
                    f"degree_centrality={item.metrics.get('degree_centrality')})"
                    for item in analytics.top_degree
                )
                analytics_lines.append("Top nodes by degree: " + values)

            if "pagerank" in analytics_categories and analytics.top_pagerank:
                values = ", ".join(
                    f"{item.summary.name} (pagerank={item.metrics.get('pagerank')}, "
                    f"degree={item.metrics.get('degree')})"
                    for item in analytics.top_pagerank
                )
                analytics_lines.append("Top nodes by PageRank: " + values)

            community_values = [
                f"community_count={snapshot.get('community_count')}",
                f"modularity={snapshot.get('modularity')}",
            ]
            if analytics.communities:
                largest = ", ".join(
                    f"{row['community_id']} (size={row['size']})"
                    for row in analytics.communities
                )
                community_values.append(f"largest={largest}")
            if "community" in analytics_categories and any(
                value.split("=", 1)[1] != "None" for value in community_values[:2]
            ):
                analytics_lines.append("Communities: " + ", ".join(community_values))
                largest = "lon nhat" in normalized_question and "modularity" not in normalized_question
                if plan:
                    largest = plan.requests_analytics_detail("largest_community", largest)
                if (
                    analytics_categories == {"community"}
                    and snapshot.get("community_count") is not None
                    and analytics.communities
                    and largest
                ):
                    largest_size = max(int(row["size"]) for row in analytics.communities)
                    analytics_answer = (
                        f"Đồ thị có {snapshot['community_count']} cộng đồng. "
                        f"Cộng đồng lớn nhất có {largest_size} thành viên."
                    )

            shape_fields = (
                "giant_component_nodes",
                "giant_component_edges",
                "average_shortest_path",
                "diameter",
                "clustering_coefficient",
                "small_world_sigma",
                "is_small_world",
            )
            shape_values = [
                f"{key}={snapshot[key]}"
                for key in shape_fields
                if snapshot.get(key) is not None
            ]
            if "network_shape" in analytics_categories and shape_values:
                analytics_lines.append("Network shape: " + ", ".join(shape_values))
                diameter = _contains_phrase(normalized_question, "xa nhau nhat")
                small_world = _contains_phrase(normalized_question, "co duoc xem la mang the gioi nho")
                if plan:
                    diameter = plan.requests_analytics_detail("diameter", diameter)
                    small_world = plan.requests_analytics_detail("small_world", small_world)
                if analytics_categories == {"network_shape"} and diameter:
                    if snapshot.get("diameter") is not None:
                        analytics_answer = f"Đường kính thành phần liên thông lớn nhất là {snapshot['diameter']} bước."
                elif analytics_categories == {"network_shape"} and small_world and snapshot.get("is_small_world") is not None:
                    result = "có" if snapshot["is_small_world"] else "không có"
                    analytics_answer = f"Theo phép phân tích hiện tại, đồ thị {result} đặc tính mạng thế giới nhỏ."

        if search_mode == "global":
            report_loader = getattr(repo, "community_reports", None)
            community_reports = (
                report_loader(limit=min(settings.analytics_top_limit, 5))
                if callable(report_loader)
                else []
            )
            if community_reports:
                analytics_lines.append(
                    "Community reports selected for Global Search: "
                    + ", ".join(report.community_id for report in community_reports)
                )

    lines = [f"SNAPSHOT: {repo.snapshot_id}", "", "MATCHED ENTITIES:"]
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

    if community_reports:
        lines.extend(["", "COMMUNITY REPORTS (GLOBAL SEARCH):"])
        for report in community_reports:
            relation_counts = ", ".join(
                f"{item.relation_type}={item.edge_count}" for item in report.relation_counts[:5]
            ) or "none"
            nucleus = ", ".join(item.name for item in report.nucleus_nodes[:5]) or "none"
            lines.append(
                f"- {report.summary} Relations: {relation_counts}. Nucleus examples: {nucleus}."
            )

    lines.extend(["", "EVIDENCE-BACKED GRAPH FACTS:"])
    lines.extend(fact_lines or ["- none"])
    lines.extend(["", "EVIDENCE:"])
    if citations:
        for citation in citations:
            lines.append(f"[{citation.index}] {citation.sentence}\n    Source: {citation.url}")
    else:
        lines.append("- none")

    if network_insights or analytics_lines:
        reasoning_type = "network_analysis"
    elif paths and paths[0].hops > 1:
        reasoning_type = "multi_hop"
    elif fact_lines:
        reasoning_type = "direct"
    else:
        reasoning_type = "none"

    fallback_answer = None
    listed_targets = []
    short_scope = scope is None or not scope.time_question
    if direct_targets and short_scope:
        selected = list(direct_targets)[: scope.result_limit if scope else None]
        listed_targets = [direct_targets[identifier][0] for identifier in selected]
        groups = []
        for label, identifiers in direct_relations.items():
            values = []
            for identifier in identifiers:
                if identifier in selected:
                    target, indexes = direct_targets[identifier]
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
    elif pair_facts and (short_scope or has_temporal_evidence):
        fallback_answer = "\n".join(dict.fromkeys(pair_facts))

    verified_answer = None
    if plan and plan.compare_tenures:
        verified_answer = _tenure_answer(timed_rows, plan.compare_tenures)
    elif scope and scope.time_question and "TRANSFERRED_TO" in relation_types:
        verified_answer = _transfer_year_answer(timed_rows, citation_numbers)
    if not verified_answer and len(entities) == 2 and short_scope:
        if pair_facts and not analytics_requested and not relation_types:
            verified_answer = "\n".join(dict.fromkeys(pair_facts))
        elif not pair_facts and paths and paths[0].hops > 1:
            rendered = _verified_path_answer(paths[0], edge_citations)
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
        elif not relation_types and not pair_facts and not analytics_requested:
            # An incomplete path cannot justify a claim involving both endpoints.
            return GroundedContext(text="", entities=entities)

    return GroundedContext(
        text="\n".join(lines),
        citations=citations,
        entities=entities,
        fact_count=len(fact_lines),
        analytics_fact_count=len(network_insights) + len(analytics_lines),
        paths=paths,
        network_insights=network_insights,
        search_mode=search_mode,
        community_reports=community_reports,
        reasoning_type=reasoning_type,
        fallback_answer=fallback_answer,
        analytics_answer=analytics_answer,
        listed_targets=listed_targets,
        verified_answer=verified_answer,
    )
