from types import SimpleNamespace

import pytest

from football_kg.api.schemas import (
    ChatRequest,
    EntitySummary,
    EvidenceItem,
    GraphEdge,
    PathResult,
)
from football_kg.chat.entity_resolution import EntityNameIndex
from football_kg.chat.neo4j_repository import (
    EvidenceBackedEdge,
    GraphAnalytics,
    RetrievedEntity,
)
from football_kg.chat.retrieval import retrieve_graph_context
from football_kg.chat.understanding import QuestionPlan
from football_kg.chat.service import ChatService
from football_kg.config import load_chat_settings


class RealisticAnalyticsRepository:
    snapshot_id = "snapshot:2026-football"

    def __init__(self) -> None:
        self.ronaldo = EntitySummary(
            entity_id="wd:Q11571",
            entity_type="Person",
            name="Cristiano Ronaldo",
            aliases=["Ronaldo"],
            roles=["player"],
        )
        self.messi = EntitySummary(
            entity_id="wd:Q615",
            entity_type="Person",
            name="Lionel Messi",
            aliases=["Messi"],
            roles=["player"],
        )
        self.analytics_calls = 0
        self.entity_name_index = EntityNameIndex(self.search_entities("ronaldo messi", limit=2))

    def search_entities(self, terms: str, *, limit: int) -> list[RetrievedEntity]:
        normalized = terms.casefold()
        rows: list[RetrievedEntity] = []
        if "ronaldo" in normalized:
            rows.append(
                RetrievedEntity(
                    self.ronaldo,
                    {
                        "degree": 312,
                        "degree_centrality": 0.08816,
                        "pagerank": 0.0124,
                        "core_number": 17,
                        "community_id": "community:0003",
                        "community_size": 412,
                    },
                )
            )
        if "messi" in normalized:
            rows.append(
                RetrievedEntity(
                    self.messi,
                    {
                        "degree": 295,
                        "degree_centrality": 0.08336,
                        "pagerank": 0.0118,
                        "core_number": 16,
                        "community_id": "community:0007",
                        "community_size": 376,
                    },
                )
            )
        return rows[:limit]

    def paths(self, source_id: str, target_id: str, **_kwargs) -> list[PathResult]:
        edge = GraphEdge(
            edge_id="edge:teammates",
            source_id=source_id,
            target_id=target_id,
            relation_type="TEAMMATE_OF",
            evidence_count=1,
            source_urls=["https://example.test/match"],
        )
        return [PathResult(hops=1, nodes=[self.ronaldo, self.messi], edges=[edge])]

    def context_edges(self, entity_ids, path_edge_ids, **_kwargs):
        if len(entity_ids) < 2 or "edge:teammates" not in path_edge_ids:
            return []
        evidence = EvidenceItem(
            evidence_id="evidence:match",
            source_url="https://example.test/match",
            section="Match report",
            sentence="Cristiano Ronaldo and Lionel Messi appeared in the same selected squad.",
            retrieved_at="2026-11-30T00:00:00+00:00",
        )
        edge = GraphEdge(
            edge_id="edge:teammates",
            source_id=self.ronaldo.entity_id,
            target_id=self.messi.entity_id,
            relation_type="TEAMMATE_OF",
            evidence_count=1,
            source_urls=[evidence.source_url],
        )
        return [EvidenceBackedEdge(self.ronaldo, edge, self.messi, [evidence])]

    def graph_analytics(self, *, limit: int) -> GraphAnalytics:
        self.analytics_calls += 1
        assert limit == load_chat_settings().retrieval.analytics_top_limit
        ronaldo = RetrievedEntity(
            self.ronaldo,
            {"degree": 312, "degree_centrality": 0.08816, "pagerank": 0.0124},
        )
        messi = RetrievedEntity(
            self.messi,
            {"degree": 295, "degree_centrality": 0.08336, "pagerank": 0.0118},
        )
        return GraphAnalytics(
            snapshot={
                "node_count": 3540,
                "edge_count": 27992,
                "evidence_count": 10776,
                "projection_directed_edges": 18420,
                "projection_undirected_edges": 17210,
                "projection_parallel_relations_collapsed": 9572,
                "projection_self_loops": 0,
                "community_count": 21,
                "modularity": 0.6812,
                "giant_component_nodes": 3406,
                "giant_component_edges": 17210,
                "average_shortest_path": 3.82,
                "diameter": 11,
                "clustering_coefficient": 0.274,
                "small_world_sigma": 4.73,
                "is_small_world": True,
            },
            relation_counts=[
                {"relation_type": "PLAYED_FOR", "edge_count": 9567},
                {"relation_type": "TEAMMATE_OF", "edge_count": 6628},
                {"relation_type": "LOANED_TO", "edge_count": 4335},
            ],
            top_degree=[ronaldo, messi],
            top_pagerank=[ronaldo, messi],
            communities=[
                {"community_id": "community:0003", "size": 412},
                {"community_id": "community:0007", "size": 376},
            ],
        )


@pytest.mark.parametrize(
    ("question", "expected", "excluded"),
    [
        (
            "Loại quan hệ nào có nhiều edge nhất trong snapshot?",
            "PLAYED_FOR=9567",
            "Top nodes by degree",
        ),
        (
            "Ai có nhiều kết nối nhất theo degree centrality?",
            "Top nodes by degree",
            "Relationship edge counts",
        ),
        (
            "Xếp hạng ba nút cao nhất theo PageRank.",
            "Top nodes by PageRank",
            "Graph overview",
        ),
        (
            "Đồ thị có đặc tính small-world không, đường kính là bao nhiêu?",
            "diameter=11",
            "Top nodes by PageRank",
        ),
        (
            "Cộng đồng lớn nhất có bao nhiêu nút và modularity là bao nhiêu?",
            "modularity=0.6812",
            "Relationship edge counts",
        ),
        (
            "Đồ thị có bao nhiêu đỉnh, bao nhiêu cạnh?",
            "nodes=3540",
            "Top nodes by degree",
        ),
    ],
)
def test_real_graph_questions_receive_snapshot_wide_analytics(
    question: str, expected: str, excluded: str
) -> None:
    repo = RealisticAnalyticsRepository()

    context = retrieve_graph_context(question, repo, load_chat_settings().retrieval)

    assert context.reasoning_type == "network_analysis"
    assert context.analytics_fact_count >= 1
    assert expected in context.text
    assert excluded not in context.text
    assert repo.analytics_calls == 1


def test_largest_community_question_is_answered_when_the_classifier_omits_the_detail() -> None:
    plan = QuestionPlan(semantic_intent="analytics:community", analytics_categories={"community"})

    context = retrieve_graph_context(
        "Cộng đồng lớn nhất trong đồ thị là gì?",
        RealisticAnalyticsRepository(),
        load_chat_settings().retrieval,
        plan=plan,
    )

    assert context.analytics_answer is not None
    assert "lớn nhất" in context.analytics_answer


@pytest.mark.parametrize(("question", "expected"), [
    ("Đồ thị có bao nhiêu cạnh?", "Đồ thị có 27.992 cạnh."),
    ("Thế còn số đỉnh?", "Đồ thị có 3.540 đỉnh."),
    ("Đồ thị có bao nhiêu đỉnh và cạnh?", "Đồ thị có 3.540 đỉnh và 27.992 cạnh."),
])
def test_graph_size_question_is_answered_from_the_snapshot(question: str, expected: str) -> None:
    plan = QuestionPlan(semantic_intent="analytics:overview", analytics_categories={"overview"})

    context = retrieve_graph_context(
        question, RealisticAnalyticsRepository(), load_chat_settings().retrieval, plan=plan,
    )

    assert context.analytics_answer == expected


def test_entity_comparison_combines_metrics_path_and_evidence() -> None:
    repo = RealisticAnalyticsRepository()
    question = (
        "So sánh PageRank của Cristiano Ronaldo và Lionel Messi, "
        "đồng thời cho biết đường đi trực tiếp giữa họ."
    )

    context = retrieve_graph_context(question, repo, load_chat_settings().retrieval)

    assert [entity.entity_id for entity in context.entities] == ["wd:Q11571", "wd:Q615"]
    assert context.reasoning_type == "network_analysis"
    assert context.fact_count == 1
    assert context.analytics_fact_count >= 3
    assert context.paths[0].hops == 1
    assert "Cristiano Ronaldo: PageRank=0.01240000" in context.text
    assert "Lionel Messi: PageRank=0.01180000" in context.text
    assert "TEAMMATE_OF" in context.text
    assert context.citations[0].url == "https://example.test/match"


def test_generic_graph_question_rejects_noisy_fulltext_entity_candidates() -> None:
    class NoisyRepository(RealisticAnalyticsRepository):
        def search_entities(self, _terms: str, *, limit: int) -> list[RetrievedEntity]:
            unrelated = EntitySummary(
                entity_id="wd:unrelated",
                entity_type="Club",
                name="Graph United",
                roles=["club"],
            )
            return [
                RetrievedEntity(
                    unrelated,
                    {"degree": 1, "degree_centrality": 0.0002, "pagerank": 0.00001},
                )
            ][:limit]

    context = retrieve_graph_context(
        "Đồ thị có bao nhiêu đỉnh, bao nhiêu cạnh và đường kính là bao nhiêu?",
        NoisyRepository(),
        load_chat_settings().retrieval,
    )

    assert context.entities == []
    assert context.fact_count == 0
    assert context.search_mode == "global"
    assert "Graph United" not in context.text
    assert "nodes=3540" in context.text
    assert "diameter=11" in context.text


def test_missing_network_shape_metrics_cannot_be_marked_fully_grounded() -> None:
    class MissingShapeRepository(RealisticAnalyticsRepository):
        def graph_analytics(self, *, limit: int) -> GraphAnalytics:
            analytics = super().graph_analytics(limit=limit)
            snapshot = {
                key: value
                for key, value in analytics.snapshot.items()
                if key
                not in {
                    "giant_component_nodes",
                    "giant_component_edges",
                    "average_shortest_path",
                    "diameter",
                    "clustering_coefficient",
                    "small_world_sigma",
                    "is_small_world",
                }
            }
            return GraphAnalytics(
                snapshot=snapshot,
                relation_counts=analytics.relation_counts,
                top_degree=analytics.top_degree,
                top_pagerank=analytics.top_pagerank,
                communities=analytics.communities,
            )

    class HallucinatingResponses:
        def create(self, **_kwargs):
            return SimpleNamespace(
                output_text="Đồ thị có đường kính 3 và hệ số phân cụm 0,38."
            )

    repo = MissingShapeRepository()
    question = (
        "Đồ thị có phải small-world không, đường kính và hệ số phân cụm "
        "là bao nhiêu?"
    )
    context = retrieve_graph_context(question, repo, load_chat_settings().retrieval)
    service = ChatService(
        client=SimpleNamespace(responses=HallucinatingResponses()),
        model="test-model",
        provider="openai",
    )
    response = service.answer(ChatRequest(message=question), repo)

    assert context.analytics_fact_count == 0
    assert "Network shape" not in context.text
    assert response.grounding_status == "insufficient_evidence"
    assert response.grounded is False
    assert response.answer == load_chat_settings().generation.insufficient_evidence_message


@pytest.mark.parametrize(
    ("answer", "expected_status"),
    [
        ("PLAYED_FOR có nhiều cạnh nhất với 9.567 cạnh.", "fully_grounded"),
        ("PLAYED_FOR có nhiều cạnh nhất với 9.567 cạnh [99].", "insufficient_evidence"),
    ],
)
def test_analytics_grounding_accepts_snapshot_metrics_but_rejects_fake_citations(
    answer: str, expected_status: str
) -> None:
    class FakeResponses:
        def create(self, **_kwargs):
            return SimpleNamespace(output_text=answer)

    service = ChatService(
        client=SimpleNamespace(responses=FakeResponses()),
        model="test-model",
        provider="openai",
    )

    response = service.answer(
        ChatRequest(message="Loại quan hệ nào có nhiều edge nhất trong snapshot?"),
        RealisticAnalyticsRepository(),
    )

    assert response.reasoning_type == "network_analysis"
    assert response.grounding_status == expected_status
    assert response.grounded is (expected_status == "fully_grounded")
