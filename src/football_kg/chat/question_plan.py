from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from football_kg.api.schemas import ChatClarification
from football_kg.chat.metric_queries import Metric, MetricClarification, MetricQuery
from football_kg.chat.neo4j_repository import RetrievedEntity
from football_kg.chat.relation_scope import RelationScope


AnalyticsDetail = Literal[
    "people_and_clubs", "most_common_relation", "largest_community", "diameter", "small_world",
]
ANALYTICS_DETAIL_CATEGORY = {
    "people_and_clubs": "overview",
    "most_common_relation": "relation_counts",
    "largest_community": "community",
    "diameter": "network_shape",
    "small_world": "network_shape",
}


@dataclass(frozen=True)
class AggregateQuery:
    """Đếm số thực thể nối với mỗi nút qua ``edge_types``; ``entity_ids`` rỗng là toàn đồ thị."""

    relation: str
    edge_types: tuple[str, ...]
    node_type: Literal["Person", "Club"] | None
    descending: bool
    limit: int
    entity_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class FindQuery:
    """Nút thỏa mọi điều kiện (relation, edge_types, target_id, target_name)."""

    node_type: Literal["Person", "Club"]
    conditions: tuple[tuple[str, tuple[str, ...], str, str], ...]
    limit: int


@dataclass
class QuestionPlan:
    entities: list[RetrievedEntity] = field(default_factory=list)
    relation_types: set[str] = field(default_factory=set)
    analytics_categories: set[str] = field(default_factory=set)
    clarification: ChatClarification | None = None
    missing_mention: str | None = None
    classified: bool = False
    metric_query: MetricQuery | None = None
    metric_clarification: MetricClarification | None = None
    response_note: str | None = None
    scope: RelationScope | None = None
    excluded_ids: set[str] = field(default_factory=set)
    teammate_counts: bool = False
    history_source: tuple[int, str] | None = None
    snapshot_date_requested: bool = False
    allowed_neighbors: set[str] = field(default_factory=set)
    compare_tenures: Literal["overlap", "start_year"] | None = None
    semantic_intent: str | None = None
    wants_list: bool = False
    seasons: tuple[str, ...] = ()
    analytics_detail: AnalyticsDetail | None = None
    metric_comparison: Metric | None = None
    aggregate: AggregateQuery | None = None
    find: FindQuery | None = None

    def requests_analytics_detail(self, detail: AnalyticsDetail, legacy_match: bool) -> bool:
        if self.analytics_detail is None:
            return legacy_match
        return self.analytics_detail == detail
