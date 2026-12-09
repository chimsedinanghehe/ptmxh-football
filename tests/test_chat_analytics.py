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
from football_kg.chat.question_plan import QuestionPlan
from football_kg.chat.service import ChatService
from football_kg.config import load_chat_settings
from chat_fakes import is_planner_call, planned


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
                {"relation_type": "PLAYED_FOR", "edge_count": 9567, "entity_count": 3120},
                {"relation_type": "TEAMMATE_OF", "edge_count": 6628, "entity_count": 512},
                {"relation_type": "LOANED_TO", "edge_count": 4335, "entity_count": 1980},
            ],
            top_degree=[ronaldo, messi],
            top_pagerank=[ronaldo, messi],
            communities=[
                {"community_id": "community:0003", "size": 412},
                {"community_id": "community:0007", "size": 376},
            ],
        )


@pytest.mark.parametrize(
    ("question", "category", "expected", "excluded"),
    [
        (
            "Loại quan hệ nào có nhiều edge nhất trong snapshot?",
            "relation_counts",
            "PLAYED_FOR=9567",
            "Top nodes by degree",
        ),
        (
            "Ai có nhiều kết nối nhất theo degree centrality?",
            "degree",
            "Top nodes by degree",
            "Relationship edge counts",
        ),
        (
            "Xếp hạng ba nút cao nhất theo PageRank.",
            "pagerank",
            "Top nodes by PageRank",
            "Graph overview",
        ),
        (
            "Đồ thị có đặc tính small-world không, đường kính là bao nhiêu?",
            "network_shape",
            "diameter=11",
            "Top nodes by PageRank",
        ),
        (
            "Cộng đồng lớn nhất có bao nhiêu nút và modularity là bao nhiêu?",
            "community",
            "modularity=0.6812",
            "Top nodes by degree",
        ),
        (
            "Đồ thị có bao nhiêu đỉnh, bao nhiêu cạnh?",
            "overview",
            "nodes=3540",
            "Top nodes by degree",
        ),
    ],
)
def test_real_graph_questions_receive_snapshot_wide_analytics(
    question: str, category: str, expected: str, excluded: str
) -> None:
    repo = RealisticAnalyticsRepository()
    plan = QuestionPlan(semantic_intent=f"analytics:{category}", analytics_categories={category})

    context = retrieve_graph_context(question, repo, load_chat_settings().retrieval, plan=plan)

    assert context.reasoning_type == "network_analysis"
    assert context.analytics_fact_count >= 1
    assert expected in context.text
    assert excluded not in context.text
    assert repo.analytics_calls == 1


@pytest.mark.parametrize(("question", "topic", "answer", "needed"), [
    ("Cộng đồng lớn nhất có bao nhiêu nút?", "overview",
     "Cộng đồng lớn nhất có 412 nút.", "largest_community_size=412"),
    ("Cho biết số đỉnh và số bản ghi dẫn chứng của đồ thị.", "overview",
     "Đồ thị có 3.540 đỉnh và 10.776 bản ghi dẫn chứng.", "evidence=10776"),
    ("Thống kê số cạnh cho loại quan hệ LOANED_TO.", "relation_counts",
     "Loại LOANED_TO có 4.335 cạnh.", "LOANED_TO=4335"),
    ("Phép chiếu có bao nhiêu cạnh tự nối?", "network_shape",
     "Phép chiếu có 0 cạnh tự nối.", "self_loops=0"),
    ("Thành phần liên thông lớn nhất có bao nhiêu đỉnh?", "network_shape",
     "Thành phần liên thông lớn nhất có 3.406 đỉnh.", "largest_connected_component_nodes=3406"),
    ("Đồ thị có bao nhiêu cạnh gốc, trước khi gộp cạnh?", "overview",
     "Đồ thị có 27.992 cạnh gốc.", "source_edges_before_projection=27992"),
])
def test_graph_stats_answer_comes_from_every_snapshot_statistic(
    question: str, topic: str, answer: str, needed: str
) -> None:
    """Chủ đề planner chọn có thể lệch câu hỏi; người viết vẫn phải thấy đúng con số được hỏi."""
    writer_inputs: list[str] = []

    class Responses:
        def create(self, **kwargs):
            if is_planner_call(kwargs["input"]):
                return SimpleNamespace(output_text=planned("graph_stats", topic=topic))
            writer_inputs.append(str(kwargs["input"]))
            return SimpleNamespace(output_text=answer)

    service = ChatService(
        client=SimpleNamespace(responses=Responses()), model="test-model", provider="openai",
    )
    response = service.answer(ChatRequest(message=question), RealisticAnalyticsRepository())

    assert response.answer == answer
    assert response.grounding_status == "fully_grounded"
    assert len(writer_inputs) == 1 and needed in writer_inputs[0]


def test_entity_comparison_combines_metrics_path_and_evidence() -> None:
    repo = RealisticAnalyticsRepository()
    question = (
        "So sánh PageRank của Cristiano Ronaldo và Lionel Messi, "
        "đồng thời cho biết đường đi trực tiếp giữa họ."
    )

    plan = QuestionPlan(
        semantic_intent="path",
        entities=repo.search_entities("cristiano ronaldo lionel messi", limit=2),
        analytics_categories={"pagerank"},
    )
    context = retrieve_graph_context(question, repo, load_chat_settings().retrieval, plan=plan)

    assert [entity.entity_id for entity in context.entities] == ["wd:Q11571", "wd:Q615"]
    assert context.reasoning_type == "network_analysis"
    assert context.fact_count == 1
    assert context.analytics_fact_count >= 3
    assert context.paths[0].hops == 1
    assert "Cristiano Ronaldo: PageRank=0.01240000" in context.text
    assert "Lionel Messi: PageRank=0.01180000" in context.text
    assert "TEAMMATE_OF" in context.text
    assert context.citations[0].url == "https://example.test/match"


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
        def create(self, **kwargs):
            if is_planner_call(kwargs["input"]):
                return SimpleNamespace(output_text=planned("graph_stats", topic="network_shape"))
            return SimpleNamespace(
                output_text="Đồ thị có đường kính 3 và hệ số phân cụm 0,38."
            )

    repo = MissingShapeRepository()
    question = (
        "Đồ thị có phải small-world không, đường kính và hệ số phân cụm "
        "là bao nhiêu?"
    )
    plan = QuestionPlan(semantic_intent="analytics:network_shape", analytics_categories={"network_shape"})
    context = retrieve_graph_context(question, repo, load_chat_settings().retrieval, plan=plan)
    service = ChatService(
        client=SimpleNamespace(responses=HallucinatingResponses()),
        model="test-model",
        provider="openai",
    )
    response = service.answer(ChatRequest(message=question), repo)

    assert "Network shape" not in context.text
    assert response.grounding_status == "insufficient_evidence"
    assert response.grounded is False
    assert response.answer == load_chat_settings().generation.insufficient_evidence_message


@pytest.mark.parametrize(
    ("answer", "expected_status", "shown"),
    [
        ("PLAYED_FOR có nhiều cạnh nhất với 9.567 cạnh.", "fully_grounded",
         "PLAYED_FOR có nhiều cạnh nhất với 9.567 cạnh."),
        # Số liệu snapshot không có nguồn để trích: dấu trích dẫn bị bỏ, con số vẫn phải khớp.
        ("PLAYED_FOR có nhiều cạnh nhất với 9.567 cạnh [99].", "fully_grounded",
         "PLAYED_FOR có nhiều cạnh nhất với 9.567 cạnh."),
        ("PLAYED_FOR có nhiều cạnh nhất với 9.999 cạnh [1].", "insufficient_evidence", None),
    ],
)
def test_statistics_answer_drops_citation_markers_but_keeps_the_number_check(
    answer: str, expected_status: str, shown: str | None
) -> None:
    class FakeResponses:
        def create(self, **kwargs):
            if is_planner_call(kwargs["input"]):
                return SimpleNamespace(output_text=planned("graph_stats", topic="relation_counts"))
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
    if shown:
        assert response.answer == shown


@pytest.mark.parametrize(("answer", "expected_status"), [
    ("Đồ thị có 3.540 đỉnh và 27.992 cạnh.", "fully_grounded"),
    ("Thành phần liên thông lớn nhất có 17 210 cạnh.", "fully_grounded"),
    ("Khoảng cách ngắn nhất trung bình khoảng 3,8 bước.", "fully_grounded"),
    ("Hệ số phân cụm là 0.274, đường kính 11 bước.", "fully_grounded"),
    ("Top 3 loại quan hệ: PLAYED_FOR có 9567 cạnh.", "fully_grounded"),
    ("Đường kính của đồ thị là 12 bước.", "insufficient_evidence"),
    ("Đồ thị có 3.541 đỉnh.", "insufficient_evidence"),
])
def test_statistics_answer_must_only_state_numbers_from_the_snapshot(
    answer: str, expected_status: str
) -> None:
    class Responses:
        def create(self, **kwargs):
            if is_planner_call(kwargs["input"]):
                return SimpleNamespace(output_text=planned("graph_stats", topic="overview"))
            return SimpleNamespace(output_text=answer)

    service = ChatService(
        client=SimpleNamespace(responses=Responses()), model="test-model", provider="openai",
    )
    response = service.answer(
        ChatRequest(message="Cho mình top 3 số liệu của đồ thị."), RealisticAnalyticsRepository(),
    )

    assert response.grounding_status == expected_status


def test_statistics_answer_with_a_derived_number_is_rewritten_once() -> None:
    """Model tự tính "~96%" từ 3.406/3.540: báo đúng con số cho model viết lại, không bỏ cả câu."""
    writer_inputs: list[str] = []
    answers = iter([
        "Thành phần liên thông lớn nhất có 3.406 đỉnh (~96% đồ thị).",
        "Thành phần liên thông lớn nhất có 3.406 trong 3.540 đỉnh.",
    ])

    class Responses:
        def create(self, **kwargs):
            if is_planner_call(kwargs["input"]):
                return SimpleNamespace(output_text=planned("graph_stats", topic="network_shape"))
            writer_inputs.append(str(kwargs["input"]))
            return SimpleNamespace(output_text=next(answers))

    service = ChatService(
        client=SimpleNamespace(responses=Responses()), model="test-model", provider="openai",
    )
    response = service.answer(
        ChatRequest(message="Thành phần liên thông lớn nhất lớn cỡ nào?"), RealisticAnalyticsRepository(),
    )

    assert response.answer == "Thành phần liên thông lớn nhất có 3.406 trong 3.540 đỉnh."
    assert response.grounding_status == "fully_grounded"
    assert len(writer_inputs) == 2 and "not in GRAPH CONTEXT: 96" in writer_inputs[1]
