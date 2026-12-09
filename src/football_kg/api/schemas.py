from typing import Any, Literal

from pydantic import BaseModel, Field


class EntitySummary(BaseModel):
    entity_id: str
    entity_type: str
    name: str
    canonical_title: str | None = None
    wikipedia_url: str | None = None
    aliases: list[str] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
    country: str | None = None
    team_level: str | None = None


class SearchResponse(BaseModel):
    query: str
    count: int
    results: list[EntitySummary]


class AnalyticsPlaceholder(BaseModel):
    status: Literal["placeholder"] = "placeholder"
    message: str = "Snapshot chưa có analytics batch."
    available_metrics: list[str] = Field(default_factory=list)
    planned_metrics: list[str] = Field(
        default_factory=lambda: ["degree_centrality", "pagerank", "core_number", "community"]
    )


class AnalyticsReady(BaseModel):
    status: Literal["ready"] = "ready"
    message: str = "Analytics batch đã sẵn sàng."
    available_metrics: list[str] = Field(
        default_factory=lambda: ["degree_centrality", "pagerank", "core_number", "community"]
    )
    planned_metrics: list[str] = Field(default_factory=list)
    generated_at: str
    community_count: int
    modularity: float
    small_world: dict[str, float | int | bool | str] = Field(default_factory=dict)


class NodeAnalytics(BaseModel):
    status: Literal["ready"] = "ready"
    snapshot_id: str
    degree: int
    degree_centrality: float
    pagerank: float
    core_number: int
    community_id: str
    community_size: int
    community_modularity: float


AnalyticsStatus = AnalyticsPlaceholder | AnalyticsReady
NodeAnalyticsStatus = AnalyticsPlaceholder | NodeAnalytics


class DataStatus(BaseModel):
    snapshot_id: str
    loaded_at: str
    source_modified_at: str
    accepted_only: bool = True
    analytics: AnalyticsStatus = Field(default_factory=AnalyticsPlaceholder)


class OverviewResponse(BaseModel):
    nodes: int
    edges: int
    evidence: int
    participating_nodes: int
    entity_types: dict[str, int]
    roles: dict[str, int]
    relation_types: dict[str, int]
    data_status: DataStatus


class NeighborSummary(BaseModel):
    entity: EntitySummary
    shared_edges: int
    relation_types: list[str]


class NodePortraitResponse(BaseModel):
    entity: EntitySummary
    description: str | None = None
    image_url: str | None = None
    direct_connections: int
    edge_count: int
    relation_distribution: dict[str, int]
    top_neighbors: list[NeighborSummary]
    analytics: NodeAnalyticsStatus
    data_gaps: list[str]


class GraphNode(BaseModel):
    data: EntitySummary
    is_center: bool = False


class GraphEdge(BaseModel):
    edge_id: str
    source_id: str
    target_id: str
    relation_type: str
    seasons: list[str] = Field(default_factory=list)
    start_year: int | None = None
    end_year: int | None = None
    evidence_count: int = 0
    source_urls: list[str] = Field(default_factory=list)


class GraphResponse(BaseModel):
    center_id: str
    hops: int
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    truncated: bool = False


class CommunitySummary(BaseModel):
    community_id: str
    node_count: int
    edge_count: int
    density: float
    max_core_number: int
    nucleus_size: int
    top_nodes: list[EntitySummary] = Field(default_factory=list)


class CommunitiesResponse(BaseModel):
    snapshot_id: str
    modularity: float
    count: int
    communities: list[CommunitySummary]


class CommunityRelationCount(BaseModel):
    relation_type: str
    edge_count: int = Field(ge=0)


class CommunityReport(BaseModel):
    community_id: str
    node_count: int = Field(ge=1)
    edge_count: int = Field(ge=0)
    density: float = Field(ge=0)
    max_core_number: int = Field(ge=0)
    nucleus_size: int = Field(ge=1)
    top_nodes: list[EntitySummary] = Field(default_factory=list)
    nucleus_nodes: list[EntitySummary] = Field(default_factory=list)
    relation_counts: list[CommunityRelationCount] = Field(default_factory=list)
    summary: str


class CommunityReportsResponse(BaseModel):
    snapshot_id: str
    count: int = Field(ge=0)
    reports: list[CommunityReport] = Field(default_factory=list)


class CommunityGraphNode(BaseModel):
    data: EntitySummary
    is_center: bool = False
    community_core_number: int
    global_core_number: int
    pagerank: float
    is_nucleus: bool = False


class CommunityGraphResponse(BaseModel):
    community_id: str
    node_count: int
    edge_count: int
    density: float
    max_core_number: int
    nucleus_size: int
    nucleus_only: bool = False
    nodes: list[CommunityGraphNode]
    edges: list[GraphEdge]
    truncated: bool = False


class EvidenceItem(BaseModel):
    evidence_id: str
    source_url: str
    page_id: str | None = None
    revision_id: str | None = None
    section: str | None = None
    sentence: str
    retrieved_at: str


class EdgeDetailResponse(BaseModel):
    edge: GraphEdge
    method: str
    confidence_tier: str
    rule_ids: list[str] = Field(default_factory=list)
    temporal_granularity: str
    evidence: list[EvidenceItem]


class PathResult(BaseModel):
    hops: int
    nodes: list[EntitySummary]
    edges: list[GraphEdge]


class PathsResponse(BaseModel):
    source_id: str
    target_id: str
    max_hops: int
    direction: Literal["both", "outgoing"]
    paths: list[PathResult]
    truncated: bool = False


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class ChatEntitySelection(BaseModel):
    mention: str = Field(min_length=1, max_length=160)
    entity_id: str = Field(min_length=1, max_length=200)


class ChatClarification(BaseModel):
    mention: str
    choices: list[EntitySummary]


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    history: list[ChatTurn] = Field(default_factory=list)
    entity_selections: list[ChatEntitySelection] = Field(default_factory=list, max_length=3)


class ChatCitation(BaseModel):
    index: int = Field(ge=1)
    title: str
    url: str
    sentence: str


class ChatResponse(BaseModel):
    answer: str
    snapshot_id: str
    provider: str
    model: str
    grounded: bool
    grounding_status: Literal[
        "fully_grounded", "partially_grounded", "insufficient_evidence"
    ] = "insufficient_evidence"
    reasoning_type: Literal["direct", "multi_hop", "network_analysis", "none"] = "none"
    hops: int = 0
    entities: list[EntitySummary] = Field(default_factory=list)
    citations: list[ChatCitation] = Field(default_factory=list)
    paths: list[PathResult] = Field(default_factory=list)
    network_insights: list[str] = Field(default_factory=list)
    search_mode: Literal["local", "global", "none"] = "none"
    community_reports: list[CommunityReport] = Field(default_factory=list)
    clarification: ChatClarification | None = None


class ChatStatusResponse(BaseModel):
    configured: bool
    provider: str
    model: str
    snapshot_id: str
    parameter_count_b: float | None = None
    meets_9b_requirement: bool = False


class AnalyticsStatusResponse(BaseModel):
    analytics: AnalyticsStatus
    source_snapshot_id: str


class QualityEvaluationResponse(BaseModel):
    snapshot_id: str
    schema_quality: dict[str, Any]
    manual_evaluation_status: Literal["ready", "missing"]
    manual_metrics: dict[str, Any] | None = None
