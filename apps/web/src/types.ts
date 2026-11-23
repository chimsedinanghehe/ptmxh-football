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
  louvain_modularity: number;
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

export type NodePortrait = {
  entity: EntitySummary;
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
