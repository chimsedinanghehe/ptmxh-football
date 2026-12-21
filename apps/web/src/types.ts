export type EntitySummary = {
  entity_id: string;
  entity_type: "Person" | "Club" | string;
  name: string;
  canonical_title: string | null;
  wikipedia_url: string | null;
  aliases: string[];
  roles: string[];
  country: string | null;
  team_level: string | null;
};

export type AnalyticsPlaceholder = {
  status: "placeholder";
  message: string;
  available_metrics: string[];
  planned_metrics: string[];
};

export type AnalyticsReady = {
  status: "ready";
  message: string;
  available_metrics: string[];
  planned_metrics: string[];
  generated_at: string;
  community_count: number;
  modularity: number;
  small_world: Record<string, number | boolean | string>;
};

export type NodeAnalytics = {
  status: "ready";
  snapshot_id: string;
  degree: number;
  degree_centrality: number;
  pagerank: number;
  core_number: number;
  community_id: string;
  community_size: number;
  community_modularity: number;
};

export type AnalyticsStatus = AnalyticsPlaceholder | AnalyticsReady;

export type OverviewResponse = {
  nodes: number;
  edges: number;
  evidence: number;
  participating_nodes: number;
  entity_types: Record<string, number>;
  roles: Record<string, number>;
  relation_types: Record<string, number>;
  data_status: {
    snapshot_id: string;
    loaded_at: string;
    source_modified_at: string;
    accepted_only: boolean;
    analytics: AnalyticsStatus;
  };
};

export type SearchResponse = {
  query: string;
  count: number;
  results: EntitySummary[];
};

export type NeighborSummary = {
  entity: EntitySummary;
  shared_edges: number;
  relation_types: string[];
};

export type EntityProfile = {
  full_name: string | null;
  birth_date: string | null;
  birth_place: string | null;
  death_date: string | null;
  death_place: string | null;
  height_cm: number | null;
  positions: string[];
  nationality: string | null;
  nicknames: string[];
  founded: string | null;
  ground: string | null;
  capacity: number | null;
  league: string | null;
  source_url: string;
};

export type NodePortrait = {
  entity: EntitySummary;
  profile: EntityProfile | null;
  description: string | null;
  image_url: string | null;
  direct_connections: number;
  edge_count: number;
  relation_distribution: Record<string, number>;
  top_neighbors: NeighborSummary[];
  analytics: AnalyticsPlaceholder | NodeAnalytics;
  data_gaps: string[];
};

export type GraphEdge = {
  edge_id: string;
  source_id: string;
  target_id: string;
  relation_type: string;
  seasons: string[];
  start_year: number | null;
  end_year: number | null;
  evidence_count: number;
  source_urls: string[];
};

export type GraphResponse = {
  center_id: string;
  hops: number;
  nodes: Array<{ data: EntitySummary; is_center: boolean }>;
  edges: GraphEdge[];
  truncated: boolean;
};

export type ExpandResponse = {
  entity_id: string;
  nodes: Array<{ data: EntitySummary; is_center: boolean }>;
  edges: GraphEdge[];
  remaining: number;
};

export type CommunitySummary = {
  community_id: string;
  /** The three most central clubs, e.g. "Chelsea · Watford · Barcelona". */
  label: string;
  /** Leading nationalities, dominant league and decade; descriptive, not a border. */
  description: string;
  /** Holds at least 1% of all nodes. The rest are mostly isolated nodes. */
  is_main: boolean;
  node_count: number;
  edge_count: number;
  density: number;
  max_core_number: number;
  nucleus_size: number;
  top_nodes: EntitySummary[];
};

export type CommunitiesResponse = {
  snapshot_id: string;
  modularity: number;
  count: number;
  node_count: number;
  main_count: number;
  main_node_count: number;
  communities: CommunitySummary[];
};

export type CommunityGraphNode = {
  data: EntitySummary;
  is_center: boolean;
  community_core_number: number;
  global_core_number: number;
  pagerank: number;
  is_nucleus: boolean;
};

export type CommunityGraphResponse = {
  community_id: string;
  node_count: number;
  edge_count: number;
  density: number;
  max_core_number: number;
  nucleus_size: number;
  nucleus_only: boolean;
  nodes: CommunityGraphNode[];
  edges: GraphEdge[];
  truncated: boolean;
};

export type EdgeDetail = {
  edge: GraphEdge;
  method: string;
  confidence_tier: string;
  rule_ids: string[];
  temporal_granularity: string;
  evidence: Array<{
    evidence_id: string;
    source_url: string;
    page_id: string | null;
    revision_id: string | null;
    section: string | null;
    sentence: string;
    retrieved_at: string;
  }>;
};

export type PathResult = {
  hops: number;
  nodes: EntitySummary[];
  edges: GraphEdge[];
};

export type PathsResponse = {
  source_id: string;
  target_id: string;
  max_hops: number;
  direction: "both" | "outgoing";
  paths: PathResult[];
  truncated: boolean;
};

export type ChatStateEntity = { entity_id: string; name: string };

/** Truy vấn server đã chạy ở lượt assistant; client gửi lại nguyên vẹn ở lượt sau. */
export type ChatState = {
  query?: Record<string, unknown> | null;
  entities?: ChatStateEntity[];
  results?: ChatStateEntity[];
};

export type ChatTurn = {
  role: "user" | "assistant";
  content: string;
  state?: ChatState | null;
};

export type ChatEntitySelection = { mention: string; entity_id: string };

export type ChatClarification = { mention: string; choices: EntitySummary[] };

export type ChatCitation = {
  index: number;
  title: string;
  url: string;
  sentence: string;
};

export type ReasoningEdge = {
  source: EntitySummary;
  target: EntitySummary;
  relation_type: string;
  start_year: number | null;
  end_year: number | null;
  citations: number[];
};

export type ChatResponse = {
  answer: string;
  state?: ChatState | null;
  snapshot_id: string;
  provider: string;
  model: string;
  grounded: boolean;
  grounding_status: "fully_grounded" | "partially_grounded" | "insufficient_evidence";
  reasoning_type: "direct" | "multi_hop" | "network_analysis" | "none";
  hops: number;
  entities: EntitySummary[];
  citations: ChatCitation[];
  paths: PathResult[];
  reasoning_edges?: ReasoningEdge[];
  network_insights: string[];
  clarification?: ChatClarification | null;
  follow_ups?: string[];
};

export type ChatStatus = {
  configured: boolean;
  provider: string;
  model: string;
  snapshot_id: string;
  parameter_count_b: number | null;
  meets_9b_requirement: boolean;
};

export type CareerStint = {
  edge_id: string;
  relation_type: "PLAYED_FOR" | "LOANED_TO";
  start_year: number | null;
  end_year: number | null;
  source_url: string | null;
};

export type SharedPlayer = {
  player: EntitySummary;
  stints_at_a: CareerStint[];
  stints_at_b: CareerStint[];
};

export type ClubPairInsight = {
  club_a: EntitySummary;
  club_b: EntitySummary;
  shared_count: number;
  club_a_players: number;
  club_b_players: number;
  jaccard: number;
  players: SharedPlayer[];
};

export type SharedPlayersResponse = {
  snapshot_id: string;
  include_loans: boolean;
  club_id: string | null;
  method_note: string;
  pairs: ClubPairInsight[];
};

export type SigningAtAge = {
  player: EntitySummary;
  age: number;
  start_year: number;
  edge_id: string;
  source_url: string | null;
};

export type ClubAgeInsight = {
  club: EntitySummary;
  median_age: number;
  q1_age: number;
  q3_age: number;
  signings: number;
  youngest: SigningAtAge[];
  oldest: SigningAtAge[];
};

export type RecruitmentAgeResponse = {
  snapshot_id: string;
  from_year: number;
  to_year: number;
  min_signings: number;
  overall_median_age: number | null;
  signings_used: number;
  method_note: string;
  youngest_clubs: ClubAgeInsight[];
  oldest_clubs: ClubAgeInsight[];
};

export type ValueCount = { value: string; count: number };

export type CompositionInsight = { counts: ValueCount[]; known: number; total: number };

export type CommunityRef = { community_id: string; label: string };

export type CommunityFlowLink = {
  community: CommunityRef;
  moves: number;
  players: number;
  median_age: number | null;
  examples: EntitySummary[];
};

export type BridgePlayer = { player: EntitySummary; communities: CommunityRef[] };

export type StructuralBridge = {
  entity: EntitySummary;
  degree: number;
  /** Participation coefficient: 0 when all links stay in one community, near 1 when spread evenly. */
  participation: number;
  links: Array<{ community: CommunityRef; links: number }>;
};

export type CommunityInsightsResponse = {
  snapshot_id: string;
  community_id: string;
  label: string;
  description: string;
  nationalities: CompositionInsight;
  leagues: CompositionInsight;
  era: [number, number, number] | null;
  moves_in: number;
  moves_out: number;
  moves_internal: number;
  median_age_in: number | null;
  median_age_out: number | null;
  sources: CommunityFlowLink[];
  destinations: CommunityFlowLink[];
  bridges: BridgePlayer[];
  structural_bridges: StructuralBridge[];
  relation_types: ValueCount[];
  method_note: string;
};

export type CommunityFlowPair = {
  source: CommunityRef;
  target: CommunityRef;
  moves: number;
  players: number;
  median_age: number | null;
};

export type CommunityFlowsResponse = {
  snapshot_id: string;
  moves_total: number;
  moves_internal: number;
  /** Moves that stay inside each community, by community id. */
  internal: Record<string, number>;
  pairs: CommunityFlowPair[];
  method_note: string;
};

export type ClubFlow = { from_club: EntitySummary; to_club: EntitySummary; moves: number };

export type FlowMove = {
  player: EntitySummary;
  from_club: EntitySummary;
  to_club: EntitySummary;
  year: number;
  age: number | null;
  left: CareerStint;
  joined: CareerStint;
};

export type CareerStep = { club: EntitySummary; community: CommunityRef | null; stint: CareerStint };

export type CommunityFlowDetailResponse = {
  snapshot_id: string;
  source: CommunityRef;
  target: CommunityRef;
  moves_total: number;
  players_total: number;
  median_age: number | null;
  reverse_moves: number;
  reverse_median_age: number | null;
  club_pairs: ClubFlow[];
  offset: number;
  limit: number;
  moves: FlowMove[];
  careers: Record<string, CareerStep[]>;
  method_note: string;
};

export type CoreNode = { entity: EntitySummary; pagerank: number };

export type CoreTransfer = {
  player: EntitySummary;
  from_club_id: string;
  to_club_id: string;
  year: number;
  source_url: string | null;
};

export type CoreRelation = {
  edge_id: string;
  source_id: string;
  relation_type: string;
  start_year: number | null;
  end_year: number | null;
  seasons: string[];
  context_club: EntitySummary | null;
  source_url: string | null;
};

export type TransferLink = {
  kind: "transfer";
  club_a: string;
  club_b: string;
  a_to_b: number;
  b_to_a: number;
  transfers: CoreTransfer[];
};

export type RelationLink = {
  kind: "career" | "personal";
  source_id: string;
  target_id: string;
  relations: CoreRelation[];
};

export type CoreLink = TransferLink | RelationLink;

export type CommunityCoreResponse = {
  snapshot_id: string;
  community_id: string;
  label: string;
  nodes: CoreNode[];
  links: CoreLink[];
  method_note: string;
};
