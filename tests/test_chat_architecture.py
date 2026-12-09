"""Test các thành phần kiến trúc chat: grounding, registry handler, lập kế hoạch."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import football_kg.api  # noqa: F401  (khởi tạo package api trước chat để tránh import vòng)
from football_kg.api.schemas import ChatCitation, ChatClarification, ChatRequest, EntitySummary
from football_kg.chat import handlers, messages
from football_kg.chat.entity_resolution import EntityNameIndex
from football_kg.chat.grounding import citation_indexes, finalize_grounding
from football_kg.chat.global_search import GlobalIntent, plan_global_query
from football_kg.chat.neo4j_repository import RetrievedEntity
from football_kg.chat.retrieval import GroundedContext
from football_kg.chat.service import ChatService
from football_kg.chat.understanding import QuestionPlan, understand_question
from football_kg.config import load_chat_settings


INSUFFICIENT = "không đủ dữ liệu"
BARCA = EntitySummary(entity_id="barca", entity_type="Club", name="FC Barcelona", aliases=["Barça"])
MILAN = EntitySummary(entity_id="milan", entity_type="Club", name="AC Milan")


def _citation(index: int) -> ChatCitation:
    return ChatCitation(index=index, title="t", url=f"https://example.test/{index}", sentence="s")


def _context(**fields) -> GroundedContext:
    defaults = dict(
        text="ctx", citations=[_citation(1), _citation(2)], fact_count=2,
        fallback_answer="FC Barcelona [1], AC Milan [2].",
    )
    return GroundedContext(**{**defaults, **fields})


def _finalize(answer: str, grounded: GroundedContext):
    return finalize_grounding(answer, grounded, insufficient_message=INSUFFICIENT)


# --- grounding ---------------------------------------------------------------

def test_citation_indexes_reads_grouped_markers() -> None:
    assert citation_indexes("A [1], B [2, 3] và [10]") == {1, 2, 3, 10}
    assert citation_indexes("không có nguồn") == set()


def test_valid_citations_are_fully_grounded() -> None:
    result = _finalize("Messi chơi cho FC Barcelona [1].", _context())
    assert result.status == "fully_grounded"
    assert result.answer == "Messi chơi cho FC Barcelona [1]."


@pytest.mark.parametrize("answer", ["Không có trích dẫn.", "Sai số nguồn [7].", "Lẫn lộn [1] [9]."])
def test_missing_or_invented_citation_uses_fallback(answer: str) -> None:
    result = _finalize(answer, _context())
    assert result.answer == "FC Barcelona [1], AC Milan [2]."
    assert result.status == "fully_grounded"


def test_partial_answer_downgrades_status() -> None:
    result = _finalize("FC Barcelona [1].", _context(partial_answer=True))
    assert result.status == "partially_grounded"


def test_no_valid_citation_without_fallback_is_insufficient() -> None:
    result = _finalize("Bịa [5].", _context(fallback_answer=None, insufficient_answer="Chưa rõ."))
    assert result.status == "insufficient_evidence"
    assert result.answer == "Chưa rõ."
    assert not result.grounded


def test_analytics_only_answer_is_grounded_without_citations() -> None:
    grounded = _context(citations=[], fact_count=0, analytics_fact_count=3, fallback_answer=None)
    assert _finalize("Có 12 cộng đồng.", grounded).status == "fully_grounded"



# --- registry handler --------------------------------------------------------

def test_handler_order_is_explicit() -> None:
    assert [handler.name for handler in handlers.HANDLERS] == [
        "global_search", "metric_comparison", "metric_ranking", "snapshot_date",
        "teammate_count", "clarification", "graph_rag",
    ]


def test_relation_ranking_recognizes_transfer_question_before_degree_ranking() -> None:
    plan = plan_global_query("CLB nào chuyển nhượng nhiều nhất?")
    assert plan is not None
    assert plan.intent == GlobalIntent.RELATION_TARGET_RANKING
    assert plan.relation_type == "TRANSFERRED_TO"


def test_global_community_queries_are_classified_deterministically() -> None:
    assert plan_global_query("Cộng đồng nào có mật độ cao nhất?").intent == GlobalIntent.COMMUNITY_DENSITY
    assert plan_global_query("Cộng đồng nào có hạt nhân mạnh nhất?").intent == GlobalIntent.COMMUNITY_CORE
    assert plan_global_query("Có bao nhiêu cộng đồng chỉ có 1 node?").intent == GlobalIntent.COMMUNITY_SINGLETONS
    assert plan_global_query("So sánh ba cộng đồng lớn nhất").intent == GlobalIntent.COMMUNITY_COMPARE
    assert plan_global_query("Thực thể nào vừa có PageRank cao vừa thuộc hạt nhân cộng đồng?").intent == GlobalIntent.PAGERANK_NUCLEUS


def _ctx(plan: QuestionPlan, repo) -> handlers.ChatContext:
    return handlers.ChatContext(
        payload=ChatRequest(message="x"), plan=plan, repo=repo, history=[],
        settings=load_chat_settings(), provider="p", model="m", system_prompt="",
        generate=lambda *_: pytest.fail("không được gọi LLM"),
    )


def test_teammate_count_without_rows_falls_through_to_next_handler() -> None:
    player = RetrievedEntity(EntitySummary(entity_id="p", entity_type="Person", name="P"), {})
    repo = SimpleNamespace(snapshot_id="s", teammate_counts=lambda _ids: [])
    plan = QuestionPlan(entities=[player], teammate_counts=True, response_note="ghi chú")
    response = handlers.dispatch(_ctx(plan, repo))
    assert response.answer == "ghi chú"
    assert not response.grounded


def test_clarification_lists_choices() -> None:
    plan = QuestionPlan(clarification=ChatClarification(mention="ronaldo", choices=[BARCA, MILAN]))
    response = handlers.dispatch(_ctx(plan, SimpleNamespace(snapshot_id="s")))
    assert response.answer == messages.ask_which_entity(["FC Barcelona", "AC Milan"])
    assert response.clarification is plan.clarification


def test_empty_plan_asks_for_entity_name() -> None:
    response = handlers.dispatch(_ctx(QuestionPlan(), SimpleNamespace(snapshot_id="s")))
    assert response.answer == messages.ASK_ENTITY_NAME


# --- lập kế hoạch ------------------------------------------------------------

def _metric_repo() -> SimpleNamespace:
    messi = RetrievedEntity(
        EntitySummary(entity_id="messi", entity_type="Person", name="Lionel Messi"), {"pagerank": 0.02},
    )
    neymar = RetrievedEntity(
        EntitySummary(entity_id="neymar", entity_type="Person", name="Neymar"), {"pagerank": 0.01},
    )
    return SimpleNamespace(snapshot_id="s", entity_name_index=EntityNameIndex([messi, neymar]))


@pytest.mark.parametrize(("mode", "expected_calls"), [("when_ambiguous", 0), ("always", 1)])
def test_deterministic_question_skips_classifier_only_when_configured(mode, expected_calls) -> None:
    calls: list[str] = []

    def create(**kwargs):
        calls.append(kwargs["input"])
        return SimpleNamespace(output_text='{"intent":"unknown","entities":[]}')

    settings = load_chat_settings()
    settings.generation.classifier_mode = mode
    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(create=create)),
        model="m", provider="openai", settings=settings,
    )
    result = service.answer(ChatRequest(message="Messi hay Neymar có pagerank cao hơn?"), _metric_repo())

    assert len(calls) == expected_calls
    assert "Lionel Messi có PageRank cao hơn" in result.answer


def test_rule_plan_sets_wants_list_itself() -> None:
    settings = load_chat_settings().retrieval
    rivaldo = RetrievedEntity(EntitySummary(entity_id="rivaldo", entity_type="Person", name="Rivaldo"), {})
    index = EntityNameIndex([rivaldo])
    listing = understand_question(ChatRequest(message="Rivaldo từng chơi cho CLB nào?"), index, settings, [])
    single = understand_question(
        ChatRequest(message="Rivaldo có từng chơi cho Barcelona không?"), index, settings, [],
    )
    assert listing.wants_list is True
    assert single.wants_list is False
