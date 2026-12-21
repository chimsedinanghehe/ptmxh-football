from typing import Any, Literal

from pydantic import BaseModel, Field

from football_kg.models.entity import PROFILE_FIELDS, Entity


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


class EntityProfile(BaseModel):
    """Infobox facts as stated in one Wikipedia revision (source_url)."""

    full_name: str | None = None
    birth_date: str | None = None
    birth_place: str | None = None
    death_date: str | None = None
    death_place: str | None = None
    height_cm: int | None = None
    positions: list[str] = Field(default_factory=list)
    nationality: str | None = None
    nicknames: list[str] = Field(default_factory=list)
    founded: str | None = None
    ground: str | None = None
    capacity: int | None = None
    league: str | None = None
    source_url: str

    @classmethod
    def from_entity(cls, entity: Entity) -> "EntityProfile | None":
        if not entity.has_profile():
            return None
        return cls(**entity.model_dump(include=set(PROFILE_FIELDS)), source_url=entity.profile_source_url)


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
    profile: EntityProfile | None = None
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


class ExpandRequest(BaseModel):
    visible_ids: list[str] = Field(default_factory=list, max_length=5000)
    limit: int = Field(15, ge=1, le=50)
    relation_types: list[str] = Field(default_factory=list)


class ExpandResponse(BaseModel):
    """Neighbors of one node that are not on the client's canvas yet."""

    entity_id: str
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    remaining: int


class CommunitySummary(BaseModel):
    community_id: str
    label: str
    description: str
    is_main: bool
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
    node_count: int
    main_count: int
    main_node_count: int
    communities: list[CommunitySummary]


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


class ChatStateEntity(BaseModel):
    entity_id: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=200)


class ChatState(BaseModel):
    """Truy vấn đã thực thi ở lượt trước, để lượt sau tham chiếu mà không phải đoán từ text.

    Server tạo, client chỉ gửi lại nguyên vẹn trên lượt assistant tương ứng.
    """

    query: dict[str, Any] | None = None
    entities: list[ChatStateEntity] = Field(default_factory=list, max_length=3)
    results: list[ChatStateEntity] = Field(default_factory=list, max_length=20)

    def name_ids(self) -> list[tuple[str, str]]:
        return [(item.name, item.entity_id) for item in [*self.entities, *self.results]]

    def names(self) -> list[str]:
        return [name for name, _ in self.name_ids()]


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)
    state: ChatState | None = None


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


class ReasoningEdge(BaseModel):
    """Một cạnh có dẫn chứng mà câu trả lời dựa vào; ``citations`` là số nguồn trong câu trả lời."""

    source: EntitySummary
    target: EntitySummary
    relation_type: str
    start_year: int | None = None
    end_year: int | None = None
    citations: list[int] = Field(default_factory=list)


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
    # Đồ thị con của các cạnh mà câu trả lời trích dẫn: giao diện vẽ nó thành quá trình suy luận.
    reasoning_edges: list[ReasoningEdge] = Field(default_factory=list)
    network_insights: list[str] = Field(default_factory=list)
    clarification: ChatClarification | None = None
    state: ChatState | None = None
    # Câu hỏi tiếp theo gợi ý cho người dùng bấm hỏi luôn.
    follow_ups: list[str] = Field(default_factory=list)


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


class CareerStint(BaseModel):
    edge_id: str
    relation_type: Literal["PLAYED_FOR", "LOANED_TO"]
    start_year: int | None = None
    end_year: int | None = None
    source_url: str | None = None


class SharedPlayer(BaseModel):
    player: EntitySummary
    stints_at_a: list[CareerStint]
    stints_at_b: list[CareerStint]


class ClubPairInsight(BaseModel):
    club_a: EntitySummary
    club_b: EntitySummary
    shared_count: int
    club_a_players: int
    club_b_players: int
    jaccard: float
    players: list[SharedPlayer]


class SharedPlayersResponse(BaseModel):
    snapshot_id: str
    include_loans: bool
    club_id: str | None = None
    method_note: str
    pairs: list[ClubPairInsight]


class SigningAtAge(BaseModel):
    player: EntitySummary
    age: int
    start_year: int
    edge_id: str
    source_url: str | None = None


class ClubAgeInsight(BaseModel):
    club: EntitySummary
    median_age: float
    q1_age: float
    q3_age: float
    signings: int
    youngest: list[SigningAtAge]
    oldest: list[SigningAtAge]


class RecruitmentAgeResponse(BaseModel):
    snapshot_id: str
    from_year: int
    to_year: int
    min_signings: int
    overall_median_age: float | None
    signings_used: int
    method_note: str
    youngest_clubs: list[ClubAgeInsight]
    oldest_clubs: list[ClubAgeInsight]


class ValueCount(BaseModel):
    value: str
    count: int


class CompositionInsight(BaseModel):
    """Values stated by `known` of the `total` members; the rest have no such infobox row."""

    counts: list[ValueCount]
    known: int
    total: int


class CommunityRef(BaseModel):
    community_id: str
    label: str


class CommunityFlowLink(BaseModel):
    community: CommunityRef
    moves: int
    players: int
    median_age: float | None = None
    examples: list[EntitySummary]


class BridgePlayer(BaseModel):
    player: EntitySummary
    communities: list[CommunityRef]


class CommunityLinkCount(BaseModel):
    community: CommunityRef
    links: int


class StructuralBridge(BaseModel):
    """A member whose graph links spread over several communities, whatever the relation."""

    entity: EntitySummary
    degree: int
    participation: float
    links: list[CommunityLinkCount]


class CommunityInsightsResponse(BaseModel):
    snapshot_id: str
    community_id: str
    label: str
    description: str
    nationalities: CompositionInsight
    leagues: CompositionInsight
    era: tuple[int, int, int] | None = None
    moves_in: int
    moves_out: int
    moves_internal: int
    median_age_in: float | None = None
    median_age_out: float | None = None
    sources: list[CommunityFlowLink]
    destinations: list[CommunityFlowLink]
    bridges: list[BridgePlayer]
    structural_bridges: list[StructuralBridge]
    relation_types: list[ValueCount]
    method_note: str


class CommunityFlowPair(BaseModel):
    source: CommunityRef
    target: CommunityRef
    moves: int
    players: int
    median_age: float | None = None


class CommunityFlowsResponse(BaseModel):
    snapshot_id: str
    moves_total: int
    moves_internal: int
    internal: dict[str, int]
    pairs: list[CommunityFlowPair]
    method_note: str


class ClubFlow(BaseModel):
    from_club: EntitySummary
    to_club: EntitySummary
    moves: int


class FlowMove(BaseModel):
    player: EntitySummary
    from_club: EntitySummary
    to_club: EntitySummary
    year: int
    age: int | None = None
    left: CareerStint
    joined: CareerStint


class CareerStep(BaseModel):
    club: EntitySummary
    community: CommunityRef | None = None
    stint: CareerStint


class CommunityFlowDetailResponse(BaseModel):
    """The moves from one community to another, newest first, one page at a time."""

    snapshot_id: str
    source: CommunityRef
    target: CommunityRef
    moves_total: int
    players_total: int
    median_age: float | None = None
    reverse_moves: int
    reverse_median_age: float | None = None
    club_pairs: list[ClubFlow]
    offset: int
    limit: int
    moves: list[FlowMove]
    careers: dict[str, list[CareerStep]]
    method_note: str


class CoreNode(BaseModel):
    entity: EntitySummary
    pagerank: float


class CoreTransfer(BaseModel):
    player: EntitySummary
    from_club_id: str
    to_club_id: str
    year: int
    source_url: str | None = None


class CoreRelation(BaseModel):
    edge_id: str
    source_id: str
    relation_type: str
    start_year: int | None = None
    end_year: int | None = None
    seasons: list[str] = Field(default_factory=list)
    context_club: EntitySummary | None = None
    source_url: str | None = None


class TransferLink(BaseModel):
    """Players who moved straight from one of two clubs to the other, in either direction."""

    kind: Literal["transfer"] = "transfer"
    club_a: str
    club_b: str
    a_to_b: int
    b_to_a: int
    transfers: list[CoreTransfer]


class RelationLink(BaseModel):
    """Graph edges between a person and a club (career) or between two people (personal)."""

    kind: Literal["career", "personal"]
    source_id: str
    target_id: str
    relations: list[CoreRelation]


class CommunityCoreResponse(BaseModel):
    """How the most central clubs of a community and the people tied to them interact."""

    snapshot_id: str
    community_id: str
    label: str
    nodes: list[CoreNode]
    links: list[TransferLink | RelationLink] = Field(default_factory=list)
    method_note: str
