from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from football_kg.api.repository import GraphRepository
from football_kg.api.schemas import ChatCitation, EntitySummary, PathResult


_STOPWORDS = {
    "ai", "and", "are", "cho", "club", "cua", "của", "do", "does", "for",
    "gi", "gì", "how", "la", "là", "nhung", "những", "the", "thi", "thì",
    "to", "tung", "từng", "va", "và", "what", "which", "who",
}


def _normalize(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(re.findall(r"[a-z0-9]+", plain))


def _contains_phrase(text: str, phrase: str) -> bool:
    return bool(re.search(rf"(?:^| ){re.escape(phrase)}(?:$| )", text))


@dataclass
class GroundedContext:
    text: str
    citations: list[ChatCitation] = field(default_factory=list)
    entities: list[EntitySummary] = field(default_factory=list)
    fact_count: int = 0
    paths: list[PathResult] = field(default_factory=list)
    network_insights: list[str] = field(default_factory=list)
    reasoning_type: str = "none"


def _mentioned_entities(
    question: str, repo: GraphRepository, limit: int = 3
) -> list[str]:
    normalized = _normalize(question)
    matches: list[tuple[int, str, str]] = []
    for entity_id, entity in repo.entities.items():
        values = {entity.name, entity.canonical_title or "", *entity.aliases}
        normalized_values = {_normalize(value) for value in values if value}
        mentioned = [
            value
            for value in normalized_values
            if len(value) >= 3 and _contains_phrase(normalized, value)
        ]
        if mentioned:
            longest = max(mentioned, key=len)
            matches.append((-len(longest), entity.name.casefold(), entity_id))
    matches.sort()
    selected: list[str] = []
    for _, _, entity_id in matches:
        if entity_id not in selected:
            selected.append(entity_id)
        if len(selected) >= limit:
            return selected
    if selected:
        return selected

    tokens = [token for token in normalized.split() if token not in _STOPWORDS and len(token) > 2]
    for width in range(min(4, len(tokens)), 0, -1):
        for start in range(0, len(tokens) - width + 1):
            phrase = " ".join(tokens[start : start + width])
            for result in repo.search(phrase, limit=2).results:
                if result.entity_id not in selected:
                    selected.append(result.entity_id)
                if len(selected) >= limit:
                    return selected
    return selected


def retrieve_graph_context(
    question: str,
    repo: GraphRepository,
    *,
    max_edges: int = 30,
    max_citations: int = 12,
) -> GroundedContext:
    entity_ids = _mentioned_entities(question, repo)
    entities = [repo.entity_summary(entity_id) for entity_id in entity_ids]
    lines = [f"SNAPSHOT: {repo.snapshot_id}"]
    citations: list[ChatCitation] = []
    citation_numbers: dict[str, int] = {}
    paths: list[PathResult] = []
    network_insights: list[str] = []

    if len(entity_ids) >= 2:
        candidate_paths = repo.paths(
            entity_ids[0], entity_ids[1], max_hops=4, limit=3, direction="both"
        ).paths
        if candidate_paths:
            shortest_hops = min(path.hops for path in candidate_paths)
            seen_paths: set[tuple[tuple[str, str, str, str], ...]] = set()
            for path in candidate_paths:
                if path.hops != shortest_hops:
                    continue
                signature = tuple(
                    (
                        path.nodes[index].entity_id,
                        edge.relation_type,
                        path.nodes[index + 1].entity_id,
                        "forward"
                        if edge.source_id == path.nodes[index].entity_id
                        else "reverse",
                    )
                    for index, edge in enumerate(path.edges)
                )
                if signature not in seen_paths:
                    seen_paths.add(signature)
                    paths.append(path)

    normalized_question = _normalize(question)
    analytics_requested = any(
        phrase in normalized_question
        for phrase in (
            "pagerank", "xep hang", "cong dong", "hat nhan", "core number",
            "the gioi nho", "khoang cach ngan nhat", "small world", "community",
        )
    )

    lines.append("\nMATCHED ENTITIES:")
    if entities:
        for entity in entities:
            roles = ", ".join(entity.roles) or "unknown role"
            lines.append(f"- {entity.name} ({entity.entity_type}; {roles}; id={entity.entity_id})")
    else:
        lines.append("- none")

    lines.append("\nMULTI-HOP PATHS:")
    if paths:
        for index, path in enumerate(paths, start=1):
            chain = path.nodes[0].name
            for step, (edge, node) in enumerate(
                zip(path.edges, path.nodes[1:], strict=True)
            ):
                current = path.nodes[step]
                if edge.source_id == current.entity_id:
                    chain += f" --{edge.relation_type}--> {node.name}"
                else:
                    chain += f" <--{edge.relation_type}-- {node.name}"
            lines.append(f"- Path {index} ({path.hops} hops): {chain}")
    else:
        lines.append("- No path of at most 4 hops was found between the matched entities.")

    lines.append("\nNETWORK ANALYTICS:")
    for entity_id in entity_ids:
        metric = repo.node_metrics.get(entity_id)
        if metric:
            entity = repo.entities[entity_id]
            insight = (
                f"{entity.name}: PageRank={metric.pagerank:.8f}, degree={metric.degree}, "
                f"core={metric.core_number}, community={metric.community_id}, "
                f"community_size={metric.community_size}"
            )
            network_insights.append(insight)
            lines.append(f"- {insight}")
    if analytics_requested and repo.analytics_manifest:
        small_world = repo.analytics_manifest.small_world
        if small_world:
            insight = (
                "Small-world: average_shortest_path="
                f"{small_world.get('average_shortest_path', 0):.4f}, "
                f"diameter={small_world.get('diameter', 0)}, "
                f"clustering={small_world.get('clustering_coefficient', 0):.6f}, "
                f"sigma={small_world.get('small_world_sigma', 0):.4f}, "
                f"is_small_world={small_world.get('is_small_world', False)}"
            )
            network_insights.append(insight)
            lines.append(f"- {insight}")
        ranked = sorted(
            repo.node_metrics.values(), key=lambda item: item.pagerank, reverse=True
        )[:10]
        lines.append("- Top PageRank nodes:")
        for rank, metric in enumerate(ranked, start=1):
            entity = repo.entities[metric.entity_id]
            lines.append(f"  {rank}. {entity.name}: {metric.pagerank:.8f}")

    edge_ids: list[str] = []
    path_edge_ids = [edge.edge_id for path in paths for edge in path.edges]
    for edge_id in path_edge_ids:
        if edge_id not in edge_ids:
            edge_ids.append(edge_id)
    for entity_id in entity_ids:
        for edge_id in repo.adjacency.get(entity_id, []):
            if edge_id not in edge_ids:
                edge_ids.append(edge_id)
    mentioned_ids = set(entity_ids)
    edge_ids.sort(
        key=lambda edge_id: (
            0 if edge_id in path_edge_ids else 1,
            0
            if {
                repo.edges[edge_id].source_id,
                repo.edges[edge_id].target_id,
            }.issubset(mentioned_ids)
            else 1,
            -len(repo.edges[edge_id].evidence_refs),
            str(repo.edges[edge_id].relation_type),
            edge_id,
        )
    )
    edge_ids = edge_ids[:max_edges]

    lines.append("\nGRAPH FACTS:")
    for edge_id in edge_ids:
        edge = repo.edges[edge_id]
        source = repo.entities[edge.source_id].name
        target = repo.entities[edge.target_id].name
        period = ""
        if edge.start_year or edge.end_year:
            period = f" ({edge.start_year or '?'}–{edge.end_year or '?'})"
        elif edge.seasons:
            period = f" (seasons: {', '.join(edge.seasons)})"

        markers: list[str] = []
        for evidence_id in edge.evidence_refs:
            evidence = repo.evidence.get(evidence_id)
            if evidence is None:
                continue
            if evidence_id not in citation_numbers and len(citations) < max_citations:
                citation_numbers[evidence_id] = len(citations) + 1
                citations.append(
                    ChatCitation(
                        index=len(citations) + 1,
                        title=evidence.section or source,
                        url=evidence.source_url,
                        sentence=evidence.sentence,
                    )
                )
            if evidence_id in citation_numbers:
                markers.append(f"[{citation_numbers[evidence_id]}]")
        suffix = f" {' '.join(markers)}" if markers else ""
        lines.append(f"- {source} --{edge.relation_type}--> {target}{period}{suffix}")

    if not edge_ids:
        overview = repo.overview()
        lines.extend(
            [
                "- No entity-specific edges were retrieved.",
                f"- Snapshot totals: {overview.nodes} nodes, {overview.edges} edges.",
                f"- Relation counts: {overview.relation_types}.",
            ]
        )
        if repo.node_metrics:
            ranked = sorted(
                repo.node_metrics.values(), key=lambda item: item.pagerank, reverse=True
            )[:10]
            lines.append("- Highest PageRank entities:")
            for metric in ranked:
                entity = repo.entities.get(metric.entity_id)
                if entity:
                    lines.append(f"  - {entity.name}: {metric.pagerank:.8f}")

    lines.append("\nEVIDENCE:")
    if citations:
        for citation in citations:
            lines.append(f"[{citation.index}] {citation.sentence}\n    Source: {citation.url}")
    else:
        lines.append("- No source sentence was retrieved.")

    return GroundedContext(
        text="\n".join(lines),
        citations=citations,
        entities=entities,
        fact_count=len(edge_ids),
        paths=paths,
        network_insights=network_insights,
        reasoning_type=(
            "multi_hop"
            if paths and paths[0].hops > 1
            else "direct"
            if paths
            else "network_analysis"
            if analytics_requested and network_insights
            else "none"
        ),
    )
