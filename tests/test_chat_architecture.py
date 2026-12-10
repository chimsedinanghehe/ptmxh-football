"""Test các thành phần kiến trúc chat: grounding, registry handler, lập kế hoạch."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import football_kg.api  # noqa: F401  (khởi tạo package api trước chat để tránh import vòng)
from football_kg.api.schemas import ChatCitation, ChatClarification, ChatRequest, EntitySummary
from football_kg.chat import handlers, messages
from football_kg.chat.entity_resolution import EntityNameIndex
from football_kg.chat.grounding import citation_indexes, finalize_grounding, years_outside
from football_kg.chat.neo4j_repository import RetrievedEntity
from football_kg.chat.retrieval import GroundedContext
from football_kg.chat.service import ChatService
from football_kg.chat.question_plan import QuestionPlan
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
    return finalize_grounding(answer, grounded, question="", insufficient_message=INSUFFICIENT)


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
    grounded = _context(
        text="- Communities: community_count=12", citations=[], fact_count=0,
        analytics_fact_count=3, fallback_answer=None,
    )
    assert _finalize("Có 12 cộng đồng.", grounded).status == "fully_grounded"
    assert _finalize("Có 13 cộng đồng.", grounded).status == "insufficient_evidence"



# --- registry handler --------------------------------------------------------

def test_handler_order_is_explicit() -> None:
    assert [handler.name for handler in handlers.HANDLERS] == [
        "metric_comparison", "metric_ranking", "snapshot_date", "profile",
        "teammate_count", "aggregate", "find", "clarification", "count_comparison", "graph_rag",
    ]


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


def test_deterministic_question_skips_the_model() -> None:
    calls: list[str] = []

    def create(**kwargs):
        calls.append(kwargs["input"])
        return SimpleNamespace(output_text='{"intent":"unknown","entities":[]}')

    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(create=create)),
        model="m", provider="openai",
    )
    result = service.answer(ChatRequest(message="Messi hay Neymar có pagerank cao hơn?"), _metric_repo())

    assert len(calls) == 0
    assert "Lionel Messi có PageRank cao hơn" in result.answer


def test_years_outside_accepts_a_season_written_in_full() -> None:
    assert years_outside("Mùa 2015/2016 anh chơi cho Bayern.", "season 2015/16") == []
    assert years_outside("Anh sinh năm 1999.", "season 2015/16") == ["1999"]
