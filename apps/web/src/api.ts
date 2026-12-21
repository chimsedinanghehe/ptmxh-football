import type {
  ChatResponse,
  ChatEntitySelection,
  ChatStatus,
  ChatTurn,
  CommunitiesResponse,
  CommunityCoreResponse,
  CommunityFlowDetailResponse,
  CommunityFlowsResponse,
  CommunityInsightsResponse,
  CommunityGraphResponse,
  AnalyticsReady,
  EdgeDetail,
  ExpandResponse,
  GraphResponse,
  NodePortrait,
  OverviewResponse,
  PathsResponse,
  RecruitmentAgeResponse,
  SearchResponse,
  SharedPlayersResponse,
} from "./types";

const API_BASE = import.meta.env.VITE_API_URL ?? "";

async function request<T>(
  path: string,
  signal?: AbortSignal,
  init: RequestInit = {},
): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { Accept: "application/json", ...init.headers },
    signal,
  });
  if (!response.ok) {
    const payload = (await response.json().catch(() => null)) as { detail?: string } | null;
    throw new Error(payload?.detail ?? `API trả về lỗi ${response.status}`);
  }
  return response.json() as Promise<T>;
}

export const api = {
  overview: (signal?: AbortSignal) => request<OverviewResponse>("/api/overview", signal),
  runAnalytics: () => request<AnalyticsReady>("/api/analytics/run", undefined, { method: "POST" }),
  search: (query: string, signal?: AbortSignal) =>
    request<SearchResponse>(`/api/search?q=${encodeURIComponent(query)}&limit=12`, signal),
  portrait: (entityId: string, signal?: AbortSignal) =>
    request<NodePortrait>(`/api/nodes/${encodeURIComponent(entityId)}`, signal),
  /** The center plus its most important direct neighbors; more come from expand(). */
  graph: (entityId: string, relationTypes: string[], signal?: AbortSignal) => {
    const filters = relationTypes
      .map((item) => `&relation_type=${encodeURIComponent(item)}`)
      .join("");
    return request<GraphResponse>(
      `/api/nodes/${encodeURIComponent(entityId)}/graph?hops=1&limit=20${filters}`,
      signal,
    );
  },
  expand: (entityId: string, knownIds: string[], relationTypes: string[] = [], limit = 15) =>
    request<ExpandResponse>(`/api/nodes/${encodeURIComponent(entityId)}/expand`, undefined, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ visible_ids: knownIds, limit, relation_types: relationTypes }),
    }),
  communities: (signal?: AbortSignal) =>
    request<CommunitiesResponse>("/api/communities", signal),
    communityGraph: (communityId: string, nucleusOnly: boolean, signal?: AbortSignal, limit = 300) =>
    request<CommunityGraphResponse>(
        `/api/communities/${encodeURIComponent(communityId)}/graph?nucleus_only=${nucleusOnly}&limit=${limit}`,
      signal,
    ),
  communityCore: (communityId: string, size: number, signal?: AbortSignal) =>
    request<CommunityCoreResponse>(`/api/communities/${encodeURIComponent(communityId)}/core?size=${size}`, signal),
  communityInsights: (communityId: string, signal?: AbortSignal) =>
    request<CommunityInsightsResponse>(`/api/communities/${encodeURIComponent(communityId)}/insights`, signal),
  communityFlows: (signal?: AbortSignal) =>
    request<CommunityFlowsResponse>("/api/communities/flows", signal),
  communityFlowDetail: (source: string, target: string, offset: number, limit: number, signal?: AbortSignal) =>
    request<CommunityFlowDetailResponse>(
      `/api/communities/flows/detail?${new URLSearchParams({ source, target, offset: String(offset), limit: String(limit) })}`,
      signal,
    ),
  edge: (edgeId: string, signal?: AbortSignal) =>
    request<EdgeDetail>(`/api/edges/${encodeURIComponent(edgeId)}`, signal),
  paths: (
    sourceId: string,
    targetId: string,
    maxHops: number,
    direction: "both" | "outgoing",
    signal?: AbortSignal,
  ) =>
    request<PathsResponse>(
      `/api/paths?source_id=${encodeURIComponent(sourceId)}&target_id=${encodeURIComponent(targetId)}&max_hops=${maxHops}&limit=5&direction=${direction}`,
      signal,
    ),
  health: (signal?: AbortSignal) =>
    request<{ status: string; snapshot_id: string; nodes: number; edges: number }>(
      "/api/health",
      signal,
    ),
  sharedPlayers: (
    params: { clubId?: string; communityId?: string; includeLoans: boolean; minShared?: number; limit?: number },
    signal?: AbortSignal,
  ) => {
    const query = new URLSearchParams({ include_loans: String(params.includeLoans) });
    if (params.clubId) query.set("club_id", params.clubId);
    if (params.communityId) query.set("community_id", params.communityId);
    if (params.minShared !== undefined) query.set("min_shared", String(params.minShared));
    if (params.limit !== undefined) query.set("limit", String(params.limit));
    return request<SharedPlayersResponse>(`/api/insights/shared-players?${query}`, signal);
  },
  recruitmentAge: (
    params: { fromYear: number; toYear: number; minSignings?: number; limit?: number; examples?: number },
    signal?: AbortSignal,
  ) => {
    const query = new URLSearchParams({
      from_year: String(params.fromYear),
      to_year: String(params.toYear),
    });
    if (params.minSignings !== undefined) query.set("min_signings", String(params.minSignings));
    if (params.limit !== undefined) query.set("limit", String(params.limit));
    if (params.examples !== undefined) query.set("examples", String(params.examples));
    return request<RecruitmentAgeResponse>(`/api/insights/recruitment-age?${query}`, signal);
  },
  chatStatus: (signal?: AbortSignal) =>
    request<ChatStatus>("/api/chat/status", signal),
  chat: (
    message: string,
    history: ChatTurn[],
    signal?: AbortSignal,
    entitySelections: ChatEntitySelection[] = [],
  ) =>
    request<ChatResponse>("/api/chat", signal, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message, history, entity_selections: entitySelections }),
    }),
};
