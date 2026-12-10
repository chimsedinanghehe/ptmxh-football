from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from football_kg.api.schemas import ChatClarification
from football_kg.chat.metric_queries import Metric, MetricClarification, MetricQuery
from football_kg.chat.neo4j_repository import RetrievedEntity
from football_kg.chat.relation_scope import RelationScope

if TYPE_CHECKING:
    from football_kg.chat.claims import Claim


@dataclass(frozen=True)
class AggregateQuery:
    """Xếp hạng nút toàn đồ thị theo số thực thể nối với nó qua ``edge_types``."""

    relation: str
    edge_types: tuple[str, ...]
    node_type: Literal["Person", "Club"] | None
    descending: bool
    limit: int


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
    # Câu "X có bao nhiêu ..." về MỘT thực thể: đếm chính danh sách có dẫn chứng của quan hệ này.
    count_relation: str | None = None
    history_source: tuple[int, str] | None = None
    snapshot_date_requested: bool = False
    # Tập kết quả đã biết (find), theo thứ tự hiển thị: dẫn chứng chỉ lấy cạnh tới các nút này.
    allowed_neighbors: tuple[str, ...] = ()
    compare_tenures: Literal["overlap", "start_year"] | None = None
    semantic_intent: str | None = None
    wants_list: bool = False
    seasons: tuple[str, ...] = ()
    metric_comparison: Metric | None = None
    aggregate: AggregateQuery | None = None
    find: FindQuery | None = None
    # Trường hồ sơ infobox được hỏi về ``entities``, theo thứ tự người dùng hỏi.
    profile_facts: tuple[str, ...] = ()
    # Mệnh đề người dùng hỏi / khẳng định / ngầm định: code kết luận đúng sai từ đồ thị.
    claims: tuple[Claim, ...] = ()

