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
  small_world: Record<string, number | boolean>;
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
  nicknames: string[];
  founded: string | null;
  ground: string | null;
  capacity: number | null;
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

export type CommunitySummary = {
  community_id: string;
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
  network_insights: string[];
  clarification?: ChatClarification | null;
};

export type ChatStatus = {
  configured: boolean;
  provider: string;
  model: string;
  snapshot_id: string;
  parameter_count_b: number | null;
  meets_9b_requirement: boolean;
};

export type SchemaQuality = {
  entities: number;
  relations: number;
  evidence: number;
  valid: boolean;
  class_assignment_rate: number | null;
  schema_compliance_rate: number | null;
  evidence_coverage_rate: number | null;
  invalid_edges: number;
  violations_by_reason: Record<string, number>;
  unique_spo_triples: number;
  repeated_spo_rows: number;
  repeated_spo_note: string;
  duplicate_wikidata_entities: number;
};

export type QualityEvaluationResponse = {
  snapshot_id: string;
  schema_quality: SchemaQuality;
  manual_evaluation_status: "ready" | "missing";
  manual_metrics: {
    relation_extraction?: {
      gold_triples: number;
      predicted_triples: number;
      tp: number;
      fp: number;
      fn: number;
      micro_precision: number | null;
      micro_recall: number | null;
      micro_f1: number | null;
      macro_precision: number | null;
      macro_recall: number | null;
      macro_f1: number | null;
      per_type: Record<string, Record<string, number | number[] | null>>;
    };
    ner?: Record<string, number | string | null>;
    entity_linking?: Record<string, number | null>;
  } | null;
};
