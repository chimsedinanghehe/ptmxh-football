from collections import Counter
from datetime import datetime, timezone
from urllib.parse import urlparse

import networkx as nx

from football_kg.analysis.projections import social_people
from football_kg.models.entity import Entity
from football_kg.models.enums import RelationType
from football_kg.models.relation import Relation


def build_graph_summary(entities: list[Entity], relations: list[Relation]) -> dict[str, object]:
    social = social_people(entities, relations)
    degrees = [degree for _, degree in social.degree()]
    components = list(nx.connected_components(social)) if social.number_of_nodes() else []
    names = {entity.entity_id: entity.name for entity in entities}
    top_degree = sorted(social.degree(), key=lambda item: (-item[1], item[0]))[:20]
    source_domains = Counter(
        urlparse(source).hostname or "unknown"
        for edge in relations
        for source in edge.source_urls
        if source
    )
    return {
        "total_nodes": len(entities),
        "total_edges": len(relations),
        "populated_relation_types": len({str(edge.relation_type) for edge in relations}),
        "entity_types": dict(sorted(Counter(str(entity.entity_type) for entity in entities).items())),
        "relation_types": dict(sorted(Counter(str(edge.relation_type) for edge in relations).items())),
        "extraction_methods": dict(sorted(Counter(edge.method for edge in relations).items())),
        "verification_status": dict(
            sorted(Counter(str(edge.verification_status) for edge in relations).items())
        ),
        "source_domains": dict(sorted(source_domains.items())),
        "participating_nodes": len(
            {node for edge in relations for node in (edge.source_id, edge.target_id)}
        ),
        "social_projection": {
            "nodes": social.number_of_nodes(),
            "edges": social.number_of_edges(),
            "connected_components": len(components),
            "isolated_nodes": len(list(nx.isolates(social))),
            "density": nx.density(social) if social.number_of_nodes() > 1 else 0.0,
            "degree_min": min(degrees, default=0),
            "degree_max": max(degrees, default=0),
            "degree_mean": sum(degrees) / len(degrees) if degrees else 0.0,
            "top_20_degree": [
                {"entity_id": entity_id, "name": names.get(entity_id), "degree": degree}
                for entity_id, degree in top_degree
            ],
        },
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
    }


def relation_summary(candidates: list[Relation], edges: list[Relation]) -> list[dict[str, object]]:
    result = []
    for relation_type in RelationType:
        matching = [row for row in candidates if str(row.relation_type) == relation_type.value]
        edge_count = sum(str(row.relation_type) == relation_type.value for row in edges)
        statuses = Counter(str(row.verification_status) for row in matching)
        result.append(
            {
                "relation_type": relation_type.value,
                "candidates": len(matching),
                "accepted": statuses["accepted"],
                "reviewed": statuses["reviewed"],
                "rejected": statuses["rejected"],
                "needs_review": statuses["candidate"],
                "edge_count_after_dedupe": edge_count,
            }
        )
    return result


def source_summary(relations: list[Relation]) -> list[dict[str, object]]:
    counter: Counter[str] = Counter()
    for relation in relations:
        for source in relation.source_urls:
            counter[source] += 1
    return [{"source_url": source, "edges": count} for source, count in counter.most_common()]


def entity_summary(entities: list[Entity]) -> list[dict[str, object]]:
    categories: Counter[str] = Counter()
    resolved = 0
    for entity in entities:
        categories[str(entity.entity_type)] += 1
        for role in entity.roles:
            categories[f"role:{role}"] += 1
        resolved += int(entity.entity_id.startswith(("wd:", "enwiki:")))
    rows = [{"category": key, "count": value} for key, value in sorted(categories.items())]
    rows.append(
        {
            "category": "resolved_id_rate",
            "count": resolved / len(entities) if entities else 0.0,
        }
    )
    return rows


def temporal_summary(relations: list[Relation]) -> list[dict[str, object]]:
    counts: Counter[tuple[str, str, str]] = Counter()
    for relation in relations:
        periods = relation.seasons or [
            str(relation.start_year or relation.start_date or "unknown")
        ]
        for period in periods:
            counts[(str(relation.relation_type), period, str(relation.temporal_granularity))] += 1
    return [
        {
            "relation_type": relation_type,
            "period": period,
            "temporal_granularity": granularity,
            "edges": count,
        }
        for (relation_type, period, granularity), count in sorted(counts.items())
    ]
