from __future__ import annotations

from typing import TYPE_CHECKING

from football_kg.chat.entity_resolution import is_season_title

if TYPE_CHECKING:
    from football_kg.chat.neo4j_repository import GraphAnalytics, Neo4jChatRepository, RetrievedEntity
    from football_kg.config import ChatRetrievalSection


GRAPH_STAT_TOPICS = frozenset({"overview", "relation_counts", "community", "network_shape"})


def retrieve_analytics(
    repo: Neo4jChatRepository,
    settings: ChatRetrievalSection,
    *,
    analytics_categories: set[str],
    matched: list[RetrievedEntity],
    analytics_only: bool,
) -> tuple[list[str], list[str], str | None]:
    if not analytics_categories:
        return [], [], None

    network_insights: list[str] = []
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

    analytics = repo.graph_analytics(limit=settings.analytics_top_limit)
    if analytics is None:
        return network_insights, analytics_lines, analytics_answer

    if analytics_categories & GRAPH_STAT_TOPICS:
        # Chủ đề planner chọn chỉ là nhãn: toàn bộ số liệu toàn đồ thị chỉ vài dòng, nên người
        # viết luôn thấy đủ và một chủ đề chọn lệch không làm mất con số được hỏi.
        analytics_lines.extend(_graph_stat_lines(analytics, repo))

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

    return network_insights, analytics_lines, analytics_answer


def _graph_stat_lines(analytics: GraphAnalytics, repo: Neo4jChatRepository) -> list[str]:
    snapshot = analytics.snapshot

    def present(fields: tuple[tuple[str, str], ...]) -> list[str]:
        return [f"{label}={snapshot[key]}" for label, key in fields if snapshot.get(key) is not None]

    nodes = [item.summary for item in repo.entity_name_index.by_id.values()]
    people = sum(item.entity_type == "Person" for item in nodes)
    clubs = sum(item.entity_type == "Club" and not is_season_title(item.name) for item in nodes)
    groups = (
        ("Graph overview", [
            *present((("nodes", "node_count"), ("source_edges_before_projection", "edge_count"),
                      ("evidence", "evidence_count"))),
            *([f"people={people}", f"clubs={clubs}"] if nodes else []),
        ]),
        ("Projection (simple graph used for the network metrics)", present((
            ("projected_directed_edges", "projection_directed_edges"),
            ("projected_undirected_edges", "projection_undirected_edges"),
            ("parallel_edges_merged_by_projection", "projection_parallel_relations_collapsed"),
            ("self_loops", "projection_self_loops"),
        ))),
        ("Relationship edge counts (and how many distinct people/clubs appear in them)", [
            f"{row['relation_type']}={row['edge_count']} edges between {row['entity_count']} distinct entities"
            for row in analytics.relation_counts
        ]),
        ("Communities", [
            *present((("community_count", "community_count"), ("modularity", "modularity"))),
            *([f"largest_community_size={max(int(row['size']) for row in analytics.communities)}"]
              if analytics.communities else []),
        ]),
        ("Network shape", present((
            ("largest_connected_component_nodes", "giant_component_nodes"),
            ("largest_connected_component_edges", "giant_component_edges"),
            ("average_shortest_path", "average_shortest_path"),
            ("diameter", "diameter"),
            ("clustering_coefficient", "clustering_coefficient"),
            ("small_world_sigma", "small_world_sigma"),
            ("is_small_world", "is_small_world"),
        ))),
    )
    return [f"{title}: {', '.join(values)}" for title, values in groups if values]
