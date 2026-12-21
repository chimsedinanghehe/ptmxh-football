from __future__ import annotations

import hashlib
import unicodedata
from collections import Counter, defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path

import networkx as nx

from football_kg.analysis.batch import AnalyticsManifest, NodeMetrics, load_node_metrics
from football_kg.analysis.community_insights import (
    CommunityProfile,
    Composition,
    Move,
    bridge_players,
    career_moves,
    community_profile,
    flows_between,
    main_communities,
    median_age,
    participation,
)
from football_kg.analysis.insights import (
    STRUCTURED_METHODS,
    ClubAgeProfile,
    Signing,
    Stint,
    career_stints,
    recruitment_ages,
    shared_player_pairs,
)
from football_kg.api.schemas import (
    AnalyticsPlaceholder,
    AnalyticsReady,
    CareerStep,
    CareerStint,
    ClubAgeInsight,
    ClubFlow,
    ClubPairInsight,
    BridgePlayer,
    CommunitiesResponse,
    CommunityCoreResponse,
    CommunityFlowDetailResponse,
    CommunityFlowLink,
    CommunityFlowPair,
    CommunityFlowsResponse,
    CommunityInsightsResponse,
    CommunityLinkCount,
    CommunityRef,
    CompositionInsight,
    CoreNode,
    CoreRelation,
    CoreTransfer,
    CommunityGraphNode,
    CommunityGraphResponse,
    CommunitySummary,
    DataStatus,
    EdgeDetailResponse,
    EntityProfile,
    EntitySummary,
    EvidenceItem,
    ExpandResponse,
    FlowMove,
    GraphEdge,
    GraphNode,
    GraphResponse,
    NeighborSummary,
    NodeAnalytics,
    NodePortraitResponse,
    OverviewResponse,
    PathResult,
    PathsResponse,
    RelationLink,
    RecruitmentAgeResponse,
    SearchResponse,
    SharedPlayer,
    SharedPlayersResponse,
    SigningAtAge,
    StructuralBridge,
    TransferLink,
    ValueCount,
)
from football_kg.models.entity import Entity
from football_kg.models.evidence import Evidence
from football_kg.models.relation import Relation
from football_kg.snapshot import accepted_graph, resolve_snapshot_dir, validate_snapshot


# Structural bridges need enough links for their spread over communities to mean something.
MIN_BRIDGE_DEGREE = 10
# Person-to-club edges that place a person at a club.
CAREER_RELATIONS = frozenset({"PLAYED_FOR", "LOANED_TO", "MANAGED_CLUB"})

_MOVE_NOTE = (
    "Một lượt di chuyển là hai giai đoạn thi đấu chính thức liên tiếp có ghi năm (không tính cho "
    "mượn) của cùng cầu thủ ở hai CLB khác nhau, theo infobox cầu thủ hoặc danh sách đội hình trên "
    "trang CLB (infobox được ưu tiên khi có cả hai). Giai đoạn không ghi năm bị bỏ qua."
)


def _career_stint(stint: Stint) -> CareerStint:
    return CareerStint(
        edge_id=stint.edge_id,
        relation_type=stint.relation_type,
        start_year=stint.start_year,
        end_year=stint.end_year,
        source_url=stint.source_url,
    )


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _normalize_search(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    return " ".join("".join(char for char in decomposed if not unicodedata.combining(char)).split())


class GraphRepository:
    """In-memory read model built from the accepted Parquet snapshot."""

    def __init__(self, data_dir: str | Path) -> None:
        self.data_dir = Path(data_dir)
        self.loaded_at = _utc_now()
        self.entities: dict[str, Entity] = {}
        self.edges: dict[str, Relation] = {}
        self.evidence: dict[str, Evidence] = {}
        self.adjacency: dict[str, list[str]] = defaultdict(list)
        self.outgoing: dict[str, list[str]] = defaultdict(list)
        self.search_index: dict[str, tuple[str, list[str]]] = {}
        self.analytics_manifest: AnalyticsManifest | None = None
        self.node_metrics: dict[str, NodeMetrics] = {}
        self.snapshot_id = ""
        self.source_modified_at = ""
        self._community_cache: dict[str, tuple[nx.Graph, dict[str, int]]] = {}
        self._stints_cache: dict[bool, list[Stint]] = {}
        self._profiles_cache: dict[str, CommunityProfile] | None = None
        self._moves_cache: list[Move] | None = None
        self._participation_cache: dict[str, tuple[float, Counter[str]]] | None = None
        self._load()

    def _load(self) -> None:
        is_snapshot = (self.data_dir / "manifest.json").is_file() or (
            self.data_dir / "latest.json"
        ).is_file()
        if is_snapshot:
            snapshot_dir = resolve_snapshot_dir(self.data_dir)
            snapshot = validate_snapshot(snapshot_dir)
            entities = snapshot.entities
            accepted_edges = snapshot.relations
            evidence_rows = snapshot.evidence
            self.snapshot_id = snapshot.manifest.snapshot_id
            self.source_modified_at = snapshot.manifest.created_at
            try:
                self.analytics_manifest, self.node_metrics = load_node_metrics(snapshot_dir)
            except FileNotFoundError:
                pass
            required = {
                "nodes": snapshot_dir / "nodes.parquet",
                "edges": snapshot_dir / "edges.parquet",
                "evidence": snapshot_dir / "evidence.parquet",
            }
        else:
            entities, accepted_edges, evidence_rows, _ = accepted_graph(self.data_dir)
            required = {
                "nodes": self.data_dir / "nodes.parquet",
                "edges": self.data_dir / "edges.parquet",
                "evidence": self.data_dir / "evidence.parquet",
            }
        accepted_entities = {item.entity_id: item for item in entities}

        self.entities = accepted_entities
        self.edges = {str(edge.edge_id): edge for edge in accepted_edges}
        self.evidence = {str(item.evidence_id): item for item in evidence_rows if item.evidence_id}

        for edge_id, edge in self.edges.items():
            self.adjacency[edge.source_id].append(edge_id)
            self.adjacency[edge.target_id].append(edge_id)
            self.outgoing[edge.source_id].append(edge_id)
        for mapping in (self.adjacency, self.outgoing):
            for edge_ids in mapping.values():
                edge_ids.sort(key=lambda item: (str(self.edges[item].relation_type), item))

        self.search_index = {
            entity_id: (
                _normalize_search(entity.name),
                sorted(
                    {
                        _normalize_search(value)
                        for value in [entity.canonical_title or "", *entity.aliases]
                        if value
                    }
                ),
            )
            for entity_id, entity in self.entities.items()
        }

        if not is_snapshot:
            latest = max(path.stat().st_mtime for path in required.values())
            self.source_modified_at = datetime.fromtimestamp(latest, timezone.utc).replace(
                microsecond=0
            ).isoformat()
            fingerprint = "|".join(
                f"{name}:{path.stat().st_size}:{path.stat().st_mtime_ns}"
                for name, path in sorted(required.items())
            )
            self.snapshot_id = hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()[:12]

    def analytics_status(self) -> AnalyticsPlaceholder | AnalyticsReady:
        if not self.analytics_manifest:
            return AnalyticsPlaceholder()
        return AnalyticsReady(
            generated_at=self.analytics_manifest.generated_at,
            community_count=self.analytics_manifest.community_count,
            modularity=self.analytics_manifest.modularity,
            small_world=self.analytics_manifest.small_world,
        )

    def node_analytics(self, entity_id: str) -> AnalyticsPlaceholder | NodeAnalytics:
        metrics = self.node_metrics.get(entity_id)
        if not metrics:
            return AnalyticsPlaceholder()
        return NodeAnalytics(**metrics.model_dump(mode="json"))

    def community_ids(self) -> set[str]:
        return {metric.community_id for metric in self.node_metrics.values()}

    def _community_analysis(self, community_id: str) -> tuple[nx.Graph, dict[str, int]]:
        cached = self._community_cache.get(community_id)
        if cached:
            return cached
        node_ids = {
            entity_id
            for entity_id, metric in self.node_metrics.items()
            if metric.community_id == community_id
        }
        graph = nx.Graph()
        graph.add_nodes_from(node_ids)
        graph.add_edges_from(
            (edge.source_id, edge.target_id)
            for edge in self.edges.values()
            if edge.source_id in node_ids
            and edge.target_id in node_ids
            and edge.source_id != edge.target_id
        )
        core_numbers = nx.core_number(graph) if graph.number_of_nodes() else {}
        result = (graph, core_numbers)
        self._community_cache[community_id] = result
        return result

    def communities(self) -> CommunitiesResponse:
        rows: list[CommunitySummary] = []
        main = self._main_communities()
        for community_id in self.community_ids():
            graph, core_numbers = self._community_analysis(community_id)
            max_core = max(core_numbers.values(), default=0)
            ranked = sorted(
                graph.nodes,
                key=lambda node_id: (
                    -core_numbers.get(node_id, 0),
                    -self.node_metrics[node_id].pagerank,
                    self.entities[node_id].name.casefold(),
                ),
            )
            rows.append(
                CommunitySummary(
                    community_id=community_id,
                    node_count=graph.number_of_nodes(),
                    edge_count=graph.number_of_edges(),
                    density=float(nx.density(graph)),
                    max_core_number=max_core,
                    nucleus_size=sum(value == max_core for value in core_numbers.values()),
                    label=self._community_profiles()[community_id].name,
                    description=self._community_profiles()[community_id].description,
                    is_main=community_id in main,
                    top_nodes=[self.entity_summary(node_id) for node_id in ranked[:5]],
                )
            )
        rows.sort(key=lambda row: (-row.node_count, row.community_id))
        return CommunitiesResponse(
            snapshot_id=self.snapshot_id,
            modularity=self.analytics_manifest.modularity if self.analytics_manifest else 0.0,
            count=len(rows),
            node_count=sum(row.node_count for row in rows),
            main_count=len(main),
            main_node_count=sum(row.node_count for row in rows if row.is_main),
            communities=rows,
        )

    def community_graph(
        self, community_id: str, *, nucleus_only: bool = False, limit: int = 300
    ) -> CommunityGraphResponse:
        graph, core_numbers = self._community_analysis(community_id)
        max_core = max(core_numbers.values(), default=0)
        nucleus = {node_id for node_id, value in core_numbers.items() if value == max_core}
        candidates = nucleus if nucleus_only else set(graph.nodes)
        ranked = sorted(
            candidates,
            key=lambda node_id: (
                -core_numbers.get(node_id, 0),
                -self.node_metrics[node_id].pagerank,
                self.entities[node_id].name.casefold(),
            ),
        )
        selected = set(ranked[:limit])
        edge_ids = [
            edge_id
            for edge_id, edge in self.edges.items()
            if edge.source_id in selected and edge.target_id in selected
        ]
        return CommunityGraphResponse(
            community_id=community_id,
            node_count=graph.number_of_nodes(),
            edge_count=graph.number_of_edges(),
            density=float(nx.density(graph)),
            max_core_number=max_core,
            nucleus_size=len(nucleus),
            nucleus_only=nucleus_only,
            nodes=[
                CommunityGraphNode(
                    data=self.entity_summary(node_id),
                    community_core_number=core_numbers.get(node_id, 0),
                    global_core_number=self.node_metrics[node_id].core_number,
                    pagerank=self.node_metrics[node_id].pagerank,
                    is_nucleus=node_id in nucleus,
                )
                for node_id in ranked[:limit]
            ],
            edges=[self.edge_summary(edge_id) for edge_id in sorted(edge_ids)],
            truncated=len(candidates) > limit,
        )

    def _career_stints(self, *, include_loans: bool) -> list[Stint]:
        if include_loans not in self._stints_cache:
            self._stints_cache[include_loans] = career_stints(
                self.entities, self.edges.values(), include_loans=include_loans
            )
        return self._stints_cache[include_loans]

    def shared_players(
        self,
        *,
        club_id: str | None,
        include_loans: bool,
        min_shared: int,
        limit: int,
        community_id: str | None = None,
    ) -> SharedPlayersResponse:
        stints = self._career_stints(include_loans=include_loans)
        if community_id is not None:
            community_of = self._community_of()
            stints = [stint for stint in stints if community_of.get(stint.club_id) == community_id]
        pairs = shared_player_pairs(
            stints,
            club_id=club_id,
            min_shared=min_shared,
            limit=limit,
        )

        def stint_items(stints: list[Stint]) -> list[CareerStint]:
            return [
                _career_stint(stint)
                for stint in sorted(stints, key=lambda item: (item.start_year or 0, item.edge_id))
            ]

        return SharedPlayersResponse(
            snapshot_id=self.snapshot_id,
            include_loans=include_loans,
            club_id=club_id,
            method_note=(
                "Đếm cầu thủ được ghi nhận ở cả hai CLB, theo infobox của cầu thủ hoặc danh sách "
                "đội hình trên trang CLB (infobox được ưu tiên khi có cả hai). Câu văn tự do bị "
                "bỏ qua vì hay liên kết nhầm tên CLB. Bấm vào từng giai đoạn để mở trang nguồn."
            ),
            pairs=[
                ClubPairInsight(
                    club_a=self.entity_summary(pair.club_a),
                    club_b=self.entity_summary(pair.club_b),
                    shared_count=pair.shared_count,
                    club_a_players=pair.club_a_players,
                    club_b_players=pair.club_b_players,
                    jaccard=pair.jaccard,
                    players=[
                        SharedPlayer(
                            player=self.entity_summary(player_id),
                            stints_at_a=stint_items(at_a),
                            stints_at_b=stint_items(at_b),
                        )
                        for player_id, (at_a, at_b) in pair.shared.items()
                    ],
                )
                for pair in pairs
            ],
        )

    def recruitment_age(
        self, *, from_year: int, to_year: int, min_signings: int, limit: int, examples: int
    ) -> RecruitmentAgeResponse:
        result = recruitment_ages(
            self.entities,
            self._career_stints(include_loans=False),
            from_year=from_year,
            to_year=to_year,
            min_signings=min_signings,
        )

        def signing_items(signings: list[Signing]) -> list[SigningAtAge]:
            return [
                SigningAtAge(
                    player=self.entity_summary(signing.stint.player_id),
                    age=signing.age,
                    start_year=signing.stint.start_year,
                    edge_id=signing.stint.edge_id,
                    source_url=signing.stint.source_url,
                )
                for signing in signings
            ]

        def club_items(profiles: list[ClubAgeProfile]) -> list[ClubAgeInsight]:
            return [
                ClubAgeInsight(
                    club=self.entity_summary(profile.club_id),
                    median_age=profile.median_age,
                    q1_age=profile.q1_age,
                    q3_age=profile.q3_age,
                    signings=len(profile.signings),
                    youngest=signing_items(profile.signings[:examples]),
                    oldest=signing_items(profile.signings[::-1][:examples]),
                )
                for profile in profiles
            ]

        return RecruitmentAgeResponse(
            snapshot_id=self.snapshot_id,
            from_year=from_year,
            to_year=to_year,
            min_signings=min_signings,
            overall_median_age=result.overall_median_age,
            signings_used=result.signings_used,
            method_note=(
                "Tuổi = năm bắt đầu một giai đoạn thi đấu (không tính cho mượn) trừ năm sinh trong "
                "infobox. Mỗi giai đoạn là một lượt, nên một cầu thủ có thể có nhiều lượt ở cùng CLB; "
                "hai bản ghi cùng cầu thủ, cùng CLB, cùng năm chỉ tính một lượt."
            ),
            youngest_clubs=club_items(result.clubs[:limit]),
            oldest_clubs=club_items(result.clubs[::-1][:limit]),
        )

    def _community_of(self) -> dict[str, str]:
        return {entity_id: metric.community_id for entity_id, metric in self.node_metrics.items()}

    def _main_communities(self) -> set[str]:
        return main_communities(Counter(self._community_of().values()))

    def _community_profiles(self) -> dict[str, CommunityProfile]:
        if self._profiles_cache is None:
            members: dict[str, list[str]] = defaultdict(list)
            for entity_id, metric in self.node_metrics.items():
                members[metric.community_id].append(entity_id)
            stints = self._career_stints(include_loans=False)
            self._profiles_cache = {
                community_id: community_profile(
                    community_id,
                    sorted(
                        ids,
                        key=lambda node_id: (
                            -self.node_metrics[node_id].pagerank,
                            self.entities[node_id].name.casefold(),
                        ),
                    ),
                    self.entities,
                    stints,
                )
                for community_id, ids in members.items()
            }
        return self._profiles_cache

    def _career_moves(self) -> list[Move]:
        if self._moves_cache is None:
            self._moves_cache = career_moves(self.entities, self._career_stints(include_loans=False))
        return self._moves_cache

    def _participation(self) -> dict[str, tuple[float, Counter[str]]]:
        if self._participation_cache is None:
            neighbors = {
                node: [
                    other
                    for edge_id in edge_ids
                    if (other := self.edges[edge_id].target_id if self.edges[edge_id].source_id == node else self.edges[edge_id].source_id) != node
                ]
                for node, edge_ids in self.adjacency.items()
            }
            self._participation_cache = participation(neighbors, self._community_of())
        return self._participation_cache

    def _community_ref(self, community_id: str) -> CommunityRef:
        return CommunityRef(
            community_id=community_id, label=self._community_profiles()[community_id].name
        )

    @staticmethod
    def _composition(composition: Composition, limit: int) -> CompositionInsight:
        return CompositionInsight(
            counts=[ValueCount(value=value, count=count) for value, count in composition.counts[:limit]],
            known=composition.known,
            total=composition.total,
        )

    def community_insights(
        self, community_id: str, *, limit: int = 5, link_limit: int = 50, bridges: int = 8
    ) -> CommunityInsightsResponse:
        profile = self._community_profiles()[community_id]
        flows = flows_between(self._career_moves(), self._community_of())
        incoming = {source: moves for (source, target), moves in flows.items() if target == community_id and source != community_id}
        outgoing = {target: moves for (source, target), moves in flows.items() if source == community_id and target != community_id}
        internal = flows.get((community_id, community_id), [])

        def links(grouped: dict[str, list[Move]]) -> list[CommunityFlowLink]:
            ranked = sorted(grouped.items(), key=lambda item: (-len(item[1]), item[0]))[:link_limit]
            return [
                CommunityFlowLink(
                    community=self._community_ref(other),
                    moves=len(moves),
                    players=len({move.player_id for move in moves}),
                    median_age=median_age(moves),
                    examples=[
                        self.entity_summary(player_id)
                        for player_id in dict.fromkeys(move.player_id for move in moves)
                    ][:3],
                )
                for other, moves in ranked
            ]

        all_in = [move for moves in incoming.values() for move in moves]
        all_out = [move for moves in outgoing.values() for move in moves]
        spanning = [
            (player_id, communities)
            for player_id, communities in bridge_players(
                self._career_stints(include_loans=True), self._community_of(), min_communities=3
            )
            if community_id in communities
        ][:bridges]
        members = {node for node, community in self._community_of().items() if community == community_id}
        relation_types = Counter(
            str(edge.relation_type)
            for edge in self.edges.values()
            if edge.source_id in members and edge.target_id in members and edge.source_id != edge.target_id
        )
        scores = self._participation()
        structural = sorted(
            (
                node
                for node in members
                if node in scores and sum(scores[node][1].values()) >= MIN_BRIDGE_DEGREE
            ),
            key=lambda node: (-scores[node][0], self.entities[node].name.casefold()),
        )[:bridges]
        return CommunityInsightsResponse(
            snapshot_id=self.snapshot_id,
            community_id=community_id,
            label=profile.name,
            description=profile.description,
            nationalities=self._composition(profile.players, limit),
            leagues=self._composition(profile.clubs, limit),
            era=profile.era,
            moves_in=len(all_in),
            moves_out=len(all_out),
            moves_internal=len(internal),
            median_age_in=median_age(all_in),
            median_age_out=median_age(all_out),
            sources=links(incoming),
            destinations=links(outgoing),
            bridges=[
                BridgePlayer(
                    player=self.entity_summary(player_id),
                    communities=[self._community_ref(item) for item in communities],
                )
                for player_id, communities in spanning
            ],
            structural_bridges=[
                StructuralBridge(
                    entity=self.entity_summary(node),
                    degree=sum(scores[node][1].values()),
                    participation=round(scores[node][0], 3),
                    links=[
                        CommunityLinkCount(community=self._community_ref(other), links=count)
                        for other, count in scores[node][1].most_common(4)
                    ],
                )
                for node in structural
            ],
            relation_types=[
                ValueCount(value=value, count=count) for value, count in relation_types.most_common()
            ],
            method_note=(
                "Quốc tịch là đội tuyển quốc gia trong infobox cầu thủ; giải đấu lấy từ infobox CLB. "
                "Một lượt di chuyển là hai giai đoạn thi đấu chính thức liên tiếp (không tính cho mượn) "
                "của cùng cầu thủ ở hai CLB khác nhau; nhóm của lượt đó là nhóm của hai CLB. "
                "Thời kỳ là khoảng năm bắt đầu các giai đoạn thi đấu tại CLB trong nhóm."
            ),
        )

    def community_core(self, community_id: str, *, size: int = 16) -> CommunityCoreResponse:
        """The community's most central clubs, the members tied to most of them, and their links.

        Half the places go to clubs by PageRank. The rest go to people of the community, those
        with a structured career edge to the most chosen clubs first, then by PageRank.
        """
        members = sorted(
            (node for node, community in self._community_of().items() if community == community_id),
            key=lambda node: (-self.node_metrics[node].pagerank, self.entities[node].name.casefold()),
        )
        clubs = [node for node in members if self.entities[node].entity_type == "Club"][: size // 2]
        club_set = set(clubs)
        career = [
            edge
            for edge in self.edges.values()
            if str(edge.relation_type) in CAREER_RELATIONS
            and edge.method in STRUCTURED_METHODS
            and edge.target_id in club_set
        ]
        clubs_of: dict[str, set[str]] = defaultdict(set)
        for edge in career:
            clubs_of[edge.source_id].add(edge.target_id)
        people = sorted(
            (node for node in members if self.entities[node].entity_type == "Person"),
            key=lambda node: -len(clubs_of.get(node, ())),
        )[: size - len(clubs)]
        chosen = set(people)

        grouped: dict[tuple[str, str], list[Relation]] = defaultdict(list)
        for edge in career:
            if edge.source_id in chosen:
                grouped[(edge.source_id, edge.target_id)].append(edge)
        for edge in self.edges.values():
            if edge.source_id in chosen and edge.target_id in chosen:
                grouped[tuple(sorted((edge.source_id, edge.target_id)))].append(edge)

        def distinct(edges: list[Relation]) -> list[Relation]:
            """One edge per stated fact: the KG holds some infobox stints twice under two ids."""
            facts = {
                (edge.source_id, str(edge.relation_type), edge.start_year, edge.end_year,
                 edge.context_club_id, tuple(edge.seasons)): edge
                for edge in sorted(edges, key=lambda item: str(item.edge_id))
            }
            return list(facts.values())

        def relation(edge: Relation) -> CoreRelation:
            own_page = self.entities[edge.source_id].wikipedia_url
            return CoreRelation(
                edge_id=str(edge.edge_id),
                source_id=edge.source_id,
                relation_type=str(edge.relation_type),
                start_year=edge.start_year,
                end_year=edge.end_year,
                seasons=list(edge.seasons),
                context_club=(
                    self.entity_summary(edge.context_club_id)
                    if edge.context_club_id in self.entities
                    else None
                ),
                source_url=own_page if own_page in edge.source_urls else next(iter(edge.source_urls), None),
            )

        transfers: dict[tuple[str, str], list[Move]] = defaultdict(list)
        for move in self._career_moves():
            if move.from_club in club_set and move.to_club in club_set:
                transfers[tuple(sorted((move.from_club, move.to_club)))].append(move)

        links: list[TransferLink | RelationLink] = [
            TransferLink(
                club_a=club_a,
                club_b=club_b,
                a_to_b=sum(move.from_club == club_a for move in moves),
                b_to_a=sum(move.from_club == club_b for move in moves),
                transfers=[
                    CoreTransfer(
                        player=self.entity_summary(move.player_id),
                        from_club_id=move.from_club,
                        to_club_id=move.to_club,
                        year=move.year,
                        source_url=move.after.source_url,
                    )
                    for move in sorted(
                        moves, key=lambda item: (-item.year, self.entities[item.player_id].name.casefold())
                    )
                ],
            )
            for (club_a, club_b), moves in transfers.items()
        ]
        links += [
            RelationLink(
                kind="career" if self.entities[target].entity_type == "Club" else "personal",
                source_id=source,
                target_id=target,
                relations=[
                    relation(edge)
                    for edge in sorted(
                        distinct(edges), key=lambda item: (item.seasons[:1] or [str(item.start_year or '')], str(item.relation_type), str(item.edge_id))
                    )
                ],
            )
            for (source, target), edges in grouped.items()
        ]
        links.sort(key=lambda link: -(len(link.transfers) if isinstance(link, TransferLink) else len(link.relations)))
        return CommunityCoreResponse(
            snapshot_id=self.snapshot_id,
            community_id=community_id,
            label=self._community_profiles()[community_id].name,
            nodes=[
                CoreNode(entity=self.entity_summary(node), pagerank=self.node_metrics[node].pagerank)
                for node in [*clubs, *people]
            ],
            links=links,
            method_note=(
                "Một nửa số chỗ dành cho các CLB có PageRank cao nhất trong nhóm. Nửa còn lại dành "
                "cho thành viên là người, ưu tiên người gắn với nhiều CLB đã chọn nhất. CLB → CLB đếm "
                "lượt chuyển: hai giai đoạn chính thức liên tiếp được ghi nhận của cùng cầu thủ ở hai CLB, "
                "nên một giai đoạn bị thiếu trong infobox có thể nối hai CLB cách nhau nhiều năm. Người → CLB "
                "là thi đấu, cho mượn hoặc dẫn dắt, chỉ lấy từ infobox và trang CLB. Người ↔ người là "
                "mọi quan hệ trực tiếp trong đồ thị, như đồng đội hay HLV và cầu thủ cùng thời kỳ."
            ),
        )

    def community_flows(self, *, limit: int | None = None) -> CommunityFlowsResponse:
        flows = flows_between(self._career_moves(), self._community_of())
        between = sorted(
            ((pair, moves) for pair, moves in flows.items() if pair[0] != pair[1]),
            key=lambda item: (-len(item[1]), item[0]),
        )[:limit]
        return CommunityFlowsResponse(
            snapshot_id=self.snapshot_id,
            moves_total=sum(len(moves) for moves in flows.values()),
            moves_internal=sum(len(moves) for (source, target), moves in flows.items() if source == target),
            internal={
                source: len(moves) for (source, target), moves in flows.items() if source == target
            },
            pairs=[
                CommunityFlowPair(
                    source=self._community_ref(source),
                    target=self._community_ref(target),
                    moves=len(moves),
                    players=len({move.player_id for move in moves}),
                    median_age=median_age(moves),
                )
                for (source, target), moves in between
            ],
            method_note=_MOVE_NOTE,
        )

    def community_flow_detail(
        self, source: str, target: str, *, offset: int = 0, limit: int = 20, club_pairs: int = 8
    ) -> CommunityFlowDetailResponse:
        community_of = self._community_of()
        flows = flows_between(self._career_moves(), community_of)
        moves = sorted(
            flows.get((source, target), []),
            key=lambda move: (-move.year, self.entities[move.player_id].name.casefold(), move.after.edge_id),
        )
        reverse = flows.get((target, source), [])
        by_clubs = Counter((move.from_club, move.to_club) for move in moves)
        page = moves[offset : offset + limit]
        page_players = dict.fromkeys(move.player_id for move in page)
        stints_by_player: dict[str, list[Stint]] = defaultdict(list)
        for stint in self._career_stints(include_loans=True):
            if stint.player_id in page_players:
                stints_by_player[stint.player_id].append(stint)
        return CommunityFlowDetailResponse(
            snapshot_id=self.snapshot_id,
            source=self._community_ref(source),
            target=self._community_ref(target),
            moves_total=len(moves),
            players_total=len({move.player_id for move in moves}),
            median_age=median_age(moves),
            reverse_moves=len(reverse),
            reverse_median_age=median_age(reverse),
            club_pairs=[
                ClubFlow(
                    from_club=self.entity_summary(from_club),
                    to_club=self.entity_summary(to_club),
                    moves=count,
                )
                for (from_club, to_club), count in sorted(
                    by_clubs.items(), key=lambda item: (-item[1], item[0])
                )[:club_pairs]
            ],
            offset=offset,
            limit=limit,
            moves=[
                FlowMove(
                    player=self.entity_summary(move.player_id),
                    from_club=self.entity_summary(move.from_club),
                    to_club=self.entity_summary(move.to_club),
                    year=move.year,
                    age=move.age,
                    left=_career_stint(move.before),
                    joined=_career_stint(move.after),
                )
                for move in page
            ],
            careers={
                player_id: [
                    CareerStep(
                        club=self.entity_summary(stint.club_id),
                        community=(
                            self._community_ref(community_of[stint.club_id])
                            if stint.club_id in community_of
                            else None
                        ),
                        stint=_career_stint(stint),
                    )
                    for stint in sorted(
                        stints_by_player[player_id],
                        key=lambda item: (item.start_year or 0, item.end_year or 0, item.edge_id),
                    )
                ]
                for player_id in page_players
            },
            method_note=_MOVE_NOTE,
        )

    def entity_summary(self, entity_id: str) -> EntitySummary:
        entity = self.entities[entity_id]
        return EntitySummary(
            entity_id=entity.entity_id,
            entity_type=str(entity.entity_type),
            name=entity.name,
            canonical_title=entity.canonical_title,
            wikipedia_url=entity.wikipedia_url,
            aliases=list(entity.aliases),
            roles=list(entity.roles),
            country=entity.country,
            team_level=entity.team_level,
        )

    def edge_summary(self, edge_id: str) -> GraphEdge:
        edge = self.edges[edge_id]
        return GraphEdge(
            edge_id=edge_id,
            source_id=edge.source_id,
            target_id=edge.target_id,
            relation_type=str(edge.relation_type),
            seasons=list(edge.seasons),
            start_year=edge.start_year,
            end_year=edge.end_year,
            evidence_count=len(edge.evidence_refs),
            source_urls=list(edge.source_urls),
        )

    def data_status(self) -> DataStatus:
        return DataStatus(
            snapshot_id=self.snapshot_id,
            loaded_at=self.loaded_at,
            source_modified_at=self.source_modified_at,
            analytics=self.analytics_status(),
        )

    def overview(self) -> OverviewResponse:
        entity_types = Counter(str(entity.entity_type) for entity in self.entities.values())
        roles = Counter(role for entity in self.entities.values() for role in entity.roles)
        relation_types = Counter(str(edge.relation_type) for edge in self.edges.values())
        participating = {
            node_id
            for edge in self.edges.values()
            for node_id in (edge.source_id, edge.target_id)
        }
        referenced_evidence = {
            evidence_id for edge in self.edges.values() for evidence_id in edge.evidence_refs
        }
        return OverviewResponse(
            nodes=len(self.entities),
            edges=len(self.edges),
            evidence=len(referenced_evidence),
            participating_nodes=len(participating),
            entity_types=dict(sorted(entity_types.items())),
            roles=dict(sorted(roles.items())),
            relation_types=dict(sorted(relation_types.items())),
            data_status=self.data_status(),
        )

    def search(
        self, query: str, limit: int = 12, entity_type: str | None = None
    ) -> SearchResponse:
        normalized = _normalize_search(query)
        if not normalized:
            return SearchResponse(query=query, count=0, results=[])
        matches: list[tuple[tuple[int, int, str], str]] = []
        for entity_id, (name, aliases) in self.search_index.items():
            entity = self.entities[entity_id]
            if entity_type and str(entity.entity_type).casefold() != entity_type.casefold():
                continue
            all_values = [name, *aliases]
            if name == normalized:
                score = (0, len(name), name)
            elif any(value == normalized for value in aliases):
                score = (1, len(name), name)
            elif name.startswith(normalized):
                score = (2, len(name), name)
            elif any(value.startswith(normalized) for value in aliases):
                score = (3, len(name), name)
            elif any(normalized in value for value in all_values):
                score = (4, len(name), name)
            else:
                continue
            matches.append((score, entity_id))
        matches.sort()
        results = [self.entity_summary(entity_id) for _, entity_id in matches[:limit]]
        return SearchResponse(query=query, count=len(results), results=results)

    def portrait(self, entity_id: str) -> NodePortraitResponse:
        edge_ids = self.adjacency.get(entity_id, [])
        neighbors: dict[str, list[str]] = defaultdict(list)
        relation_distribution: Counter[str] = Counter()
        for edge_id in edge_ids:
            edge = self.edges[edge_id]
            neighbor_id = edge.target_id if edge.source_id == entity_id else edge.source_id
            neighbors[neighbor_id].append(edge_id)
            relation_distribution[str(edge.relation_type)] += 1
        ranked = sorted(
            neighbors.items(),
            key=lambda item: (-len(item[1]), self.entities[item[0]].name.casefold()),
        )[:10]
        top_neighbors = [
            NeighborSummary(
                entity=self.entity_summary(neighbor_id),
                shared_edges=len(neighbor_edges),
                relation_types=sorted(
                    {str(self.edges[edge_id].relation_type) for edge_id in neighbor_edges}
                ),
            )
            for neighbor_id, neighbor_edges in ranked
        ]
        profile = EntityProfile.from_entity(self.entities[entity_id])
        return NodePortraitResponse(
            entity=self.entity_summary(entity_id),
            profile=profile,
            direct_connections=len(neighbors),
            edge_count=len(edge_ids),
            relation_distribution=dict(sorted(relation_distribution.items())),
            top_neighbors=top_neighbors,
            analytics=self.node_analytics(entity_id),
            data_gaps=[
                "description",
                "image_url",
                *([] if profile else ["profile"]),
                *([] if entity_id in self.node_metrics else ["analytics"]),
            ],
        )

    def _importance_key(self, node_id: str) -> tuple[float, int, str]:
        """Most important first: PageRank, then degree (when analytics has not run), then name."""
        metrics = self.node_metrics.get(node_id)
        return (
            -(metrics.pagerank if metrics else 0.0),
            -len(self.adjacency.get(node_id, [])),
            self.entities[node_id].name.casefold(),
        )

    def _neighbor_ids(self, node_id: str, relation_types: set[str]) -> set[str]:
        neighbors: set[str] = set()
        for edge_id in self.adjacency.get(node_id, []):
            edge = self.edges[edge_id]
            if relation_types and str(edge.relation_type) not in relation_types:
                continue
            neighbors.add(edge.target_id if edge.source_id == node_id else edge.source_id)
        return neighbors

    def _edges_touching(
        self, node_ids: set[str], among: set[str], relation_types: set[str]
    ) -> list[GraphEdge]:
        """Edges with one end in node_ids and the other end in among."""
        edge_ids = {
            edge_id
            for node_id in node_ids
            for edge_id in self.adjacency.get(node_id, [])
            if self.edges[edge_id].source_id in among
            and self.edges[edge_id].target_id in among
            and (not relation_types or str(self.edges[edge_id].relation_type) in relation_types)
        }
        return [self.edge_summary(edge_id) for edge_id in sorted(edge_ids)]

    def neighborhood(
        self,
        center_id: str,
        hops: int,
        limit: int,
        relation_types: set[str] | None = None,
    ) -> GraphResponse:
        relation_types = relation_types or set()
        selected = {center_id}
        queue: deque[tuple[str, int]] = deque([(center_id, 0)])
        truncated = False
        while queue:
            node_id, depth = queue.popleft()
            if depth >= hops:
                continue
            for neighbor_id in sorted(
                self._neighbor_ids(node_id, relation_types) - selected, key=self._importance_key
            ):
                if len(selected) >= limit:
                    truncated = True
                    break
                selected.add(neighbor_id)
                queue.append((neighbor_id, depth + 1))
            if truncated:
                break

        nodes = [
            GraphNode(data=self.entity_summary(node_id), is_center=node_id == center_id)
            for node_id in sorted(selected, key=lambda item: self.entities[item].name.casefold())
        ]
        return GraphResponse(
            center_id=center_id,
            hops=hops,
            nodes=nodes,
            edges=self._edges_touching(selected, selected, relation_types),
            truncated=truncated,
        )

    def expand(
        self,
        entity_id: str,
        visible_ids: set[str],
        limit: int,
        relation_types: set[str],
    ) -> ExpandResponse:
        """The next most important neighbors of entity_id that the client does not show yet."""
        hidden = sorted(
            self._neighbor_ids(entity_id, relation_types) - visible_ids - {entity_id},
            key=self._importance_key,
        )
        added = hidden[:limit]
        on_canvas = visible_ids | set(added) | {entity_id}
        return ExpandResponse(
            entity_id=entity_id,
            nodes=[GraphNode(data=self.entity_summary(node_id)) for node_id in added],
            edges=self._edges_touching(set(added), on_canvas, relation_types),
            remaining=len(hidden) - len(added),
        )

    def edge_detail(self, edge_id: str) -> EdgeDetailResponse:
        edge = self.edges[edge_id]
        items = [
            self.evidence[evidence_id]
            for evidence_id in edge.evidence_refs
            if evidence_id in self.evidence
        ]
        return EdgeDetailResponse(
            edge=self.edge_summary(edge_id),
            method=edge.method,
            confidence_tier=str(edge.confidence_tier),
            rule_ids=list(edge.rule_ids),
            temporal_granularity=str(edge.temporal_granularity),
            evidence=[
                EvidenceItem(
                    evidence_id=str(item.evidence_id),
                    source_url=item.source_url,
                    page_id=item.page_id,
                    revision_id=item.revision_id,
                    section=item.section,
                    sentence=item.sentence,
                    retrieved_at=item.retrieved_at,
                )
                for item in items
            ],
        )

    def paths(
        self,
        source_id: str,
        target_id: str,
        max_hops: int,
        limit: int,
        direction: str,
    ) -> PathsResponse:
        queue: deque[tuple[str, list[str], list[str]]] = deque(
            [(source_id, [source_id], [])]
        )
        found: list[PathResult] = []
        explored = 0
        exploration_limit = 50_000
        truncated = False
        while queue and len(found) < limit:
            node_id, node_path, edge_path = queue.popleft()
            if len(edge_path) >= max_hops:
                continue
            edge_ids = self.outgoing.get(node_id, []) if direction == "outgoing" else self.adjacency.get(node_id, [])
            for edge_id in edge_ids:
                explored += 1
                if explored > exploration_limit:
                    truncated = True
                    queue.clear()
                    break
                edge = self.edges[edge_id]
                if direction == "outgoing":
                    neighbor_id = edge.target_id
                else:
                    neighbor_id = edge.target_id if edge.source_id == node_id else edge.source_id
                if neighbor_id in node_path:
                    continue
                next_nodes = [*node_path, neighbor_id]
                next_edges = [*edge_path, edge_id]
                if neighbor_id == target_id:
                    found.append(
                        PathResult(
                            hops=len(next_edges),
                            nodes=[self.entity_summary(item) for item in next_nodes],
                            edges=[self.edge_summary(item) for item in next_edges],
                        )
                    )
                    if len(found) >= limit:
                        break
                else:
                    queue.append((neighbor_id, next_nodes, next_edges))
        return PathsResponse(
            source_id=source_id,
            target_id=target_id,
            max_hops=max_hops,
            direction=direction,
            paths=found,
            truncated=truncated,
        )
