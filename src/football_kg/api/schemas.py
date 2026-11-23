from typing import Literal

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


class NodeAnalytics(BaseModel):
    status: Literal["ready"] = "ready"
    snapshot_id: str
    degree: int
    degree_centrality: float
    pagerank: float
    core_number: int
    community_id: str
    community_size: int
    louvain_modularity: float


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


class AnalyticsStatusResponse(BaseModel):
    analytics: AnalyticsStatus
    source_snapshot_id: str
