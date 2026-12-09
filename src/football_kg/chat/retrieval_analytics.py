from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from football_kg.chat.entity_resolution import contains_phrase, is_season_title, normalize

if TYPE_CHECKING:
    from football_kg.chat.neo4j_repository import GraphAnalytics, Neo4jChatRepository, RetrievedEntity
    from football_kg.chat.question_plan import QuestionPlan
    from football_kg.config import ChatRetrievalSection


def retrieve_analytics(
    question: str,
    repo: Neo4jChatRepository,
    settings: ChatRetrievalSection,
    *,
    analytics_categories: set[str],
    matched: list[RetrievedEntity],
    relation_types: set[str],
    analytics_only: bool,
    plan: QuestionPlan | None,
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

    normalized_question = normalize(question)
    analytics = repo.graph_analytics(limit=settings.analytics_top_limit)
    if analytics is None:
        return network_insights, analytics_lines, analytics_answer

    overview = _collect_overview(
        analytics.snapshot, analytics_categories, normalized_question, plan, repo, analytics_lines,
    )
    if overview is not None:
        analytics_answer = overview
    relation_count = _collect_relation_counts(
        analytics, analytics_categories, normalized_question, plan,
        bool(matched), relation_types, analytics_lines,
    )
    if relation_count is not None:
        analytics_answer = relation_count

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

    communities = _collect_communities(
        analytics, analytics_categories, normalized_question, plan, analytics_lines,
    )
    if communities is not None:
        analytics_answer = communities
    shape = _collect_network_shape(
        analytics.snapshot, analytics_categories, normalized_question, plan, analytics_lines,
    )
    if shape is not None:
        analytics_answer = shape
    return network_insights, analytics_lines, analytics_answer


def _collect_overview(
    snapshot: dict[str, Any],
    analytics_categories: set[str],
    normalized_question: str,
    plan: QuestionPlan | None,
    repo: Neo4jChatRepository,
    analytics_lines: list[str],
) -> str | None:
    analytics_answer = None
    if "overview" in analytics_categories:
        overview_values = [
            f"nodes={snapshot.get('node_count')}",
            f"source_relationships={snapshot.get('edge_count')}",
            f"evidence={snapshot.get('evidence_count')}",
        ]
        analytics_lines.append("Graph overview: " + ", ".join(overview_values))
        count_people_and_clubs = contains_phrase(normalized_question, "bao nhieu nguoi va doi bong")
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
    return analytics_answer


def _collect_relation_counts(
    analytics: GraphAnalytics,
    analytics_categories: set[str],
    normalized_question: str,
    plan: QuestionPlan | None,
    has_entities: bool,
    relation_types: set[str],
    analytics_lines: list[str],
) -> str | None:
    analytics_answer = None
    if "relation_counts" in analytics_categories and analytics.relation_counts:
        most_common = contains_phrase(normalized_question, "xuat hien nhieu nhat")
        if plan:
            most_common = plan.requests_analytics_detail("most_common_relation", most_common)
        counts = ", ".join(
            f"{row['relation_type']}={row['edge_count']}"
            for row in analytics.relation_counts
        )
        analytics_lines.append("Relationship edge counts: " + counts)
        if analytics_categories == {"relation_counts"} and not has_entities and len(relation_types) == 1:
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
    return analytics_answer


def _collect_communities(
    analytics: GraphAnalytics,
    analytics_categories: set[str],
    normalized_question: str,
    plan: QuestionPlan | None,
    analytics_lines: list[str],
) -> str | None:
    snapshot = analytics.snapshot
    analytics_answer = None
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
    return analytics_answer


def _collect_network_shape(
    snapshot: dict[str, Any],
    analytics_categories: set[str],
    normalized_question: str,
    plan: QuestionPlan | None,
    analytics_lines: list[str],
) -> str | None:
    analytics_answer = None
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
        diameter = contains_phrase(normalized_question, "xa nhau nhat")
        small_world = contains_phrase(normalized_question, "co duoc xem la mang the gioi nho")
        if plan:
            diameter = plan.requests_analytics_detail("diameter", diameter)
            small_world = plan.requests_analytics_detail("small_world", small_world)
        if analytics_categories == {"network_shape"} and diameter:
            if snapshot.get("diameter") is not None:
                analytics_answer = f"Đường kính thành phần liên thông lớn nhất là {snapshot['diameter']} bước."
        elif analytics_categories == {"network_shape"} and small_world and snapshot.get("is_small_world") is not None:
            result = "có" if snapshot["is_small_world"] else "không có"
            analytics_answer = f"Theo phép phân tích hiện tại, đồ thị {result} đặc tính mạng thế giới nhỏ."
    return analytics_answer
