"""Ca hồi quy từ kiểm thử tay: giữ đúng tiêu chí, đúng thực thể và đúng CLB qua các lượt.

Model giả: ca nào luật tất định phải tự xử lý thì client báo lỗi nếu bị gọi.
"""

from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace

import football_kg.api  # noqa: F401  (khởi tạo package api trước chat để tránh import vòng)
from football_kg.api.schemas import (
    ChatEntitySelection, ChatRequest, ChatState, ChatTurn, EntitySummary, EvidenceItem, GraphEdge,
)
from football_kg.chat import handlers
from football_kg.chat.entity_resolution import EntityNameIndex
from football_kg.chat.neo4j_repository import EvidenceBackedEdge, RetrievedEntity
from football_kg.chat.planner import next_state
from football_kg.chat.service import ChatService
from football_kg.config import load_chat_settings


def _entity(entity_id: str, name: str, kind: str, pagerank: float = 0.001, aliases=()) -> RetrievedEntity:
    return RetrievedEntity(
        EntitySummary(entity_id=entity_id, entity_type=kind, name=name, aliases=list(aliases)),
        {"pagerank": pagerank},
    )


MAN_UTD = _entity("wd:Q18656", "Manchester United F.C.", "Club", 0.01, ["Man Utd", "Manchester United"])
CHELSEA = _entity("chelsea", "Chelsea F.C.", "Club", 0.01)
WBA = _entity("wba", "West Bromwich Albion F.C.", "Club")
JUVE = _entity("juve", "Juventus FC", "Club")
DE_LIGT = _entity("deligt", "Matthijs de Ligt", "Person")
CRISTIANO = _entity("cr7", "Cristiano Ronaldo", "Person", 0.002)
RONALDO_BR = _entity("r9", "Ronaldo (Brazilian footballer)", "Person", 0.002)
MESSI = _entity("messi", "Lionel Messi", "Person", 0.01)
INDEX = EntityNameIndex([MAN_UTD, CHELSEA, WBA, JUVE, DE_LIGT, CRISTIANO, RONALDO_BR, MESSI])
REPO = SimpleNamespace(entity_name_index=INDEX, snapshot_id="s")
SETTINGS = load_chat_settings()


def _service(*planner_outputs: dict) -> tuple[ChatService, list[dict]]:
    """``planner_outputs`` rỗng: planner không được phép bị gọi."""
    replies = iter(planner_outputs)
    calls: list[dict] = []

    def create(**kwargs):
        calls.append(json.loads(kwargs["input"]))
        reply = next(replies, None)
        assert reply is not None, f"planner LLM was called for {calls[-1]['question']!r}"
        return SimpleNamespace(output_text=json.dumps(reply))

    client = SimpleNamespace(responses=SimpleNamespace(create=create))
    return ChatService(client=client, model="test", provider="openai"), calls


def _plan(message: str, history: list[ChatTurn] | None = None, *outputs: dict, selections=()):
    service, calls = _service(*outputs)
    payload = ChatRequest(message=message, history=history or [], entity_selections=list(selections))
    return service.plan(payload, REPO, history or []), calls


def _after(question: str, planned, answer: str = "...", results=()) -> list[ChatTurn]:
    """Hội thoại sau một lượt, với state như frontend gửi lại."""
    state = next_state(planned, list(results))
    return [ChatTurn(role="user", content=question), ChatTurn(role="assistant", content=answer, state=state)]


# 1. "MU là gì?" và "Manchester United là gì?" -------------------------------------------------

def test_club_nickname_and_full_name_are_the_same_club_without_the_planner() -> None:
    for question in ("MU là gì?", "Manchester United là gì?", "Man Utd là CLB nào?"):
        planned, calls = _plan(question)
        assert [item.summary.entity_id for item in planned.plan.entities] == ["wd:Q18656"], question
        assert planned.plan.semantic_intent == "relationship"  # trả lời bằng quan hệ trong đồ thị
        assert planned.plan.response_note is None and not calls


# 2. Xếp hạng chuyển nhượng rồi "top 10" --------------------------------------------------------

TRANSFER_RANKING = {"turn": "new", "query": {"op": "aggregate", "relation": "transferred", "node_type": "Club"}}
SHOWN = [{"entity_id": "chelsea", "name": "Chelsea F.C."}, {"entity_id": "wba", "name": "West Bromwich Albion F.C."}]


def test_top_n_after_a_transfer_ranking_keeps_the_criterion_and_changes_only_the_limit() -> None:
    first, _ = _plan("CLB nào có nhiều chuyển nhượng nhất ở đây vậy", None, TRANSFER_RANKING)
    history = _after("CLB nào có nhiều chuyển nhượng nhất ở đây vậy", first, results=SHOWN)

    planned, calls = _plan("top 10", history)
    assert not calls
    assert planned.plan.aggregate.relation == "transferred"
    assert planned.plan.aggregate.edge_types == ("TRANSFERRED_TO",)
    assert planned.plan.aggregate.limit == 10

    # Lượt nối tiếp lần nữa vẫn giữ tiêu chí: truy vấn của luật cũng được ghi vào state.
    again, calls = _plan("top 3 thôi", [*history, *_after("top 10", planned, results=SHOWN)])
    assert not calls and again.plan.aggregate.relation == "transferred" and again.plan.aggregate.limit == 3


def test_top_n_with_no_ranking_shown_goes_to_the_planner() -> None:
    clarify = {"turn": "new", "query": {"op": "clarify", "reason": "missing_metric"}}
    _, calls = _plan("top 10", None, clarify)
    assert len(calls) == 1


# 3. "Top 10 đội có chuyển nhượng nhiều nhất" ---------------------------------------------------

def test_top_clubs_by_transfers_is_a_transfer_ranking_with_ten_rows() -> None:
    planned, calls = _plan("Top 10 đội có chuyển nhượng nhiều nhất")
    assert not calls
    aggregate = planned.plan.aggregate
    assert (aggregate.relation, aggregate.node_type, aggregate.limit, aggregate.descending) == (
        "transferred", "Club", 10, True,
    )


def test_ranking_by_connections_still_ranks_by_degree() -> None:
    planned, _ = _plan("Top 3 CLB nhiều kết nối nhất")
    assert planned.plan.aggregate is None
    assert planned.plan.metric_query.metric == "degree" and planned.plan.metric_query.limit == 3


def test_degree_for_a_transfer_question_is_sent_back_to_the_planner() -> None:
    degree = {"turn": "new", "query": {
        "op": "metric", "metric": "degree", "mode": "rank", "node_type": "Club", "descending": True, "limit": 10,
    }}
    fixed = {"turn": "new", "query": {
        "op": "aggregate", "relation": "transferred", "node_type": "Club", "descending": True, "limit": 10,
    }}
    planned, calls = _plan("đội nào nhận cầu thủ chuyển nhượng về nhiều thế", None, degree, fixed)
    assert len(calls) == 2
    assert "op=aggregate relation=transferred" in calls[1]["previous_attempt"]["error"]
    assert planned.plan.aggregate.relation == "transferred"


# 4. "Matthijs de Ligt và Ronaldo thì ai được cho mượn nhiều hơn?" -------------------------------

LOAN_QUESTION = "Matthijs de Ligt và Ronaldo thì ai được cho mượn nhiều hơn?"


def test_loan_comparison_keeps_both_people_and_the_loan_relation() -> None:
    planned, calls = _plan(LOAN_QUESTION)
    assert not calls
    assert planned.output.query.relation == "loaned" and planned.output.query.answer == "how_many"
    assert planned.output.query.entities == ["matthijs de ligt", "ronaldo"]
    # "Ronaldo" có hai người ngang nhau: hỏi lại thay vì đoán.
    assert planned.plan.clarification and planned.plan.clarification.mention == "ronaldo"

    chosen, _ = _plan(LOAN_QUESTION, selections=[ChatEntitySelection(mention="ronaldo", entity_id="cr7")])
    assert [item.summary.name for item in chosen.plan.entities] == ["Matthijs de Ligt", "Cristiano Ronaldo"]
    assert chosen.plan.count_relation == "loaned" and chosen.plan.scope.needs_neighbors


def test_metric_comparison_that_drops_a_person_is_sent_back() -> None:
    one = {"turn": "follow_up", "query": {
        "op": "metric", "metric": "pagerank", "mode": "compare", "entities": ["Messi"],
        "descending": True, "limit": 2,
    }}
    two = {"turn": "follow_up", "query": {
        "op": "metric", "metric": "pagerank", "mode": "compare", "entities": ["Messi", "Juventus"],
        "descending": True, "limit": 2,
    }}
    planned, calls = _plan("so PageRank Messi với Juventus", None, one, two)
    assert "needs two different" in calls[1]["previous_attempt"]["error"]
    assert len(planned.plan.entities) == 2


# 5. "Matthijs de Ligt cơ mà" ------------------------------------------------------------------

def test_name_correction_continues_the_pending_question() -> None:
    first, _ = _plan(LOAN_QUESTION)
    history = _after(LOAN_QUESTION, first, answer="Bạn đang hỏi về ai trong số này?")

    planned, calls = _plan("Matthijs de Ligt cơ mà", history)
    assert not calls
    assert planned.output.query.relation == "loaned"
    assert planned.output.query.entities == ["matthijs de ligt", "ronaldo"]
    assert planned.plan.clarification.mention == "ronaldo"  # vẫn hỏi Ronaldo nào, không bỏ người thứ hai

    chosen, _ = _plan(
        "Matthijs de Ligt cơ mà", history, selections=[ChatEntitySelection(mention="ronaldo", entity_id="r9")],
    )
    assert [item.summary.entity_id for item in chosen.plan.entities] == ["deligt", "r9"]


def test_name_correction_replaces_the_only_entity_and_keeps_the_relation() -> None:
    played = {"turn": "new", "query": {"op": "relations", "entities": ["Ronaldo"], "relation": "played_for"}}
    first, _ = _plan("Ronaldo chơi cho đội nào", None, played)
    history = _after("Ronaldo chơi cho đội nào", first)

    planned, calls = _plan("Matthijs de Ligt cơ mà", history)
    assert not calls
    assert [item.summary.name for item in planned.plan.entities] == ["Matthijs de Ligt"]
    assert planned.plan.semantic_intent == "played_for_club"


# Câu trả lời so sánh: đếm riêng từng người, nói rõ phần thiếu --------------------------------

def _loan_edge(player: RetrievedEntity, club: RetrievedEntity, number: int) -> EvidenceBackedEdge:
    evidence = EvidenceItem(
        evidence_id=f"ev{number}", source_url=f"https://example.test/{number}", sentence="Loan spell",
        retrieved_at="2026-12-01T00:00:00+00:00",
    )
    edge = GraphEdge(
        edge_id=f"e{number}", source_id=player.summary.entity_id, target_id=club.summary.entity_id,
        relation_type="LOANED_TO",
    )
    return EvidenceBackedEdge(player.summary, edge, club.summary, [evidence])


def _compare(edges_by_player: dict[str, list[EvidenceBackedEdge]]):
    planned, _ = _plan(LOAN_QUESTION, selections=[ChatEntitySelection(mention="ronaldo", entity_id="cr7")])

    def context_edges(entity_ids, path_edge_ids, **_kwargs):
        return [edge for entity_id in entity_ids for edge in edges_by_player.get(entity_id, [])]

    repo = SimpleNamespace(
        snapshot_id="s", entity_name_index=INDEX, context_edges=context_edges,
        paths=lambda *args, **kwargs: [], search_entities=lambda *args, **kwargs: [],
    )
    return handlers.dispatch(handlers.ChatContext(
        payload=ChatRequest(message=LOAN_QUESTION), plan=planned.plan, repo=repo, history=[],
        settings=SETTINGS, provider="p", model="m", system_prompt="",
        generate=lambda *_, **__: "writer must not be called",
    ))


def test_loan_comparison_counts_each_person_separately() -> None:
    response = _compare({"deligt": [_loan_edge(DE_LIGT, JUVE, 1)]})
    assert "Matthijs de Ligt: 1 (Juventus FC [1])" in response.answer
    assert "Cristiano Ronaldo: đồ thị không ghi nhận" in response.answer
    assert "Matthijs de Ligt nhiều hơn Cristiano Ronaldo" in response.answer
    assert response.grounding_status == "fully_grounded"


def test_loan_comparison_with_no_loans_says_what_is_missing() -> None:
    response = _compare({})
    assert "Matthijs de Ligt: đồ thị không ghi nhận" in response.answer
    assert "Cristiano Ronaldo: đồ thị không ghi nhận" in response.answer
    assert not response.grounded



# Phát hiện từ Codex review --------------------------------------------------------------------

def _clubs(count: int) -> list[RetrievedEntity]:
    return [_entity(f"club{number}", f"Club {number}", "Club") for number in range(count)]


def test_two_people_loaned_to_the_same_club_keep_their_own_sources() -> None:
    response = _compare({"deligt": [_loan_edge(DE_LIGT, JUVE, 1)], "cr7": [_loan_edge(CRISTIANO, JUVE, 2)]})
    assert "Matthijs de Ligt: 1 (Juventus FC [1])" in response.answer
    assert "Cristiano Ronaldo: 1 (Juventus FC [2])" in response.answer
    assert "bằng nhau" in response.answer
    assert [citation.url for citation in response.citations] == ["https://example.test/1", "https://example.test/2"]


def test_comparison_does_not_pick_a_winner_when_the_citation_cap_cut_the_list() -> None:
    limit = SETTINGS.retrieval.max_citations
    edges = {
        "deligt": [_loan_edge(DE_LIGT, club, number) for number, club in enumerate(_clubs(limit))],
        "cr7": [_loan_edge(CRISTIANO, club, 100 + number) for number, club in enumerate(_clubs(limit + 1))],
    }
    response = _compare(edges)
    assert "Cristiano Ronaldo: ít nhất" in response.answer  # không báo "không ghi nhận" cho người thứ hai
    assert "chưa đủ để kết luận" in response.answer
    assert "Theo dữ liệu đồ thị" not in response.answer


def test_comparison_counts_relations_whose_target_is_a_person() -> None:
    question = "Matthijs de Ligt và Cristiano Ronaldo thì ai mâu thuẫn nhiều hơn"
    planned, calls = _plan(question)
    assert not calls and planned.plan.count_relation == "conflict"
    evidence = EvidenceItem(
        evidence_id="ev1", source_url="https://example.test/c", sentence="Row", retrieved_at="2026-12-01T00:00:00+00:00",
    )
    edge = GraphEdge(edge_id="c1", source_id="deligt", target_id="messi", relation_type="CONFLICTED_WITH")
    conflict = EvidenceBackedEdge(DE_LIGT.summary, edge, MESSI.summary, [evidence])
    repo = SimpleNamespace(
        snapshot_id="s", entity_name_index=INDEX, paths=lambda *a, **k: [], search_entities=lambda *a, **k: [],
        context_edges=lambda entity_ids, *_a, **_k: [conflict] if "deligt" in entity_ids else [],
    )
    response = handlers.dispatch(handlers.ChatContext(
        payload=ChatRequest(message=question), plan=planned.plan, repo=repo, history=[], settings=SETTINGS,
        provider="p", model="m", system_prompt="", generate=lambda *_, **__: "",
    ))
    assert "Matthijs de Ligt: 1 (Lionel Messi [1])" in response.answer


def test_comparison_with_a_year_range_is_left_to_the_planner() -> None:
    planner = {"turn": "new", "query": {
        "op": "relations", "entities": ["Matthijs de Ligt", "Cristiano Ronaldo"], "relation": "loaned",
        "answer": "how_many", "shared": False, "compare_tenures": None, "start_year": 2015, "end_year": 2020,
        "seasons": [], "exclude": [], "limit": None,
    }}
    planned, calls = _plan(
        "Matthijs de Ligt và Cristiano Ronaldo từ 2015 đến 2020 thì ai được cho mượn nhiều hơn", None, planner,
    )
    assert len(calls) == 1 and planned.plan.scope.years == (2015, 2020)


def test_follow_up_asking_for_another_node_kind_or_a_position_is_not_a_limit_change() -> None:
    first, _ = _plan("CLB nào có nhiều chuyển nhượng nhất ở đây vậy", None, TRANSFER_RANKING)
    history = _after("CLB nào có nhiều chuyển nhượng nhất ở đây vậy", first, results=SHOWN)
    clarify = {"turn": "follow_up", "query": {"op": "clarify", "reason": "missing_entity"}}
    for question in ("còn top 10 người?", "đội thứ 2"):
        _, calls = _plan(question, history, clarify)
        assert len(calls) == 1, question
    same_kind, calls = _plan("top 10 đội", history)
    assert not calls and same_kind.plan.aggregate.limit == 10


def test_not_x_but_y_replaces_x() -> None:
    chosen = [ChatEntitySelection(mention="ronaldo", entity_id="cr7")]
    first, _ = _plan(LOAN_QUESTION, selections=chosen)
    history = _after(LOAN_QUESTION, first)
    planned, calls = _plan("Không phải Matthijs de Ligt mà là Ronaldo (Brazilian footballer)", history)
    assert not calls
    assert [item.summary.entity_id for item in planned.plan.entities] == ["r9", "cr7"]


def test_malformed_state_does_not_break_a_new_question() -> None:
    broken = ChatTurn(role="assistant", content="...", state=ChatState(query={"op": "relations", "entities": 1}))
    planned, calls = _plan("MU là gì?", [ChatTurn(role="user", content="x"), broken])
    assert not calls and planned.plan.entities[0].summary.entity_id == "wd:Q18656"
    planned, _ = _plan("Messi cơ mà", [ChatTurn(role="user", content="x"), broken], {
        "turn": "new", "query": {"op": "relations", "entities": ["Messi"], "relation": "any"},
    })
    assert planned.plan.entities[0].summary.entity_id == "messi"


def test_degree_within_a_teammate_group_is_accepted() -> None:
    ranked = {"turn": "new", "query": {
        "op": "metric", "metric": "degree", "mode": "rank", "teammates_of": "Messi",
        "descending": True, "limit": 5,
    }}
    planned, calls = _plan("Xếp hạng đồng đội của Messi theo số kết nối", None, ranked)
    assert len(calls) == 1 and planned.plan.metric_query.teammates_of == "messi"


def test_count_threshold_is_not_read_as_a_bottom_ranking() -> None:
    clarify = {"turn": "new", "query": {"op": "out_of_scope", "reason": "not_stored"}}
    _, calls = _plan("Top 10 đội có ít nhất 5 chuyển nhượng", None, clarify)
    assert len(calls) == 1


# Phát hiện vòng 2 ----------------------------------------------------------------------------

def test_display_limit_does_not_change_the_compared_totals() -> None:
    planned, _ = _plan(LOAN_QUESTION, selections=[ChatEntitySelection(mention="ronaldo", entity_id="cr7")])
    planned.plan.scope = replace(planned.plan.scope, result_limit=1)  # "chỉ hiện 1 CLB mỗi người"
    clubs = _clubs(2)
    edges = {"deligt": [_loan_edge(DE_LIGT, club, number) for number, club in enumerate(clubs)],
             "cr7": [_loan_edge(CRISTIANO, clubs[0], 10)]}
    repo = SimpleNamespace(
        snapshot_id="s", entity_name_index=INDEX, paths=lambda *a, **k: [], search_entities=lambda *a, **k: [],
        context_edges=lambda entity_ids, *_a, **_k: [e for i in entity_ids for e in edges.get(i, [])],
    )
    response = handlers.dispatch(handlers.ChatContext(
        payload=ChatRequest(message=LOAN_QUESTION), plan=planned.plan, repo=repo, history=[], settings=SETTINGS,
        provider="p", model="m", system_prompt="", generate=lambda *_, **__: "",
    ))
    assert "Matthijs de Ligt: 2" in response.answer and "Matthijs de Ligt nhiều hơn" in response.answer


def test_comparison_with_an_exclusion_is_left_to_the_planner() -> None:
    planner = {"turn": "new", "query": {
        "op": "relations", "entities": ["Matthijs de Ligt", "Cristiano Ronaldo"], "relation": "loaned",
        "answer": "how_many", "shared": False, "compare_tenures": None, "start_year": None, "end_year": None,
        "seasons": [], "exclude": ["Juventus"], "limit": None,
    }}
    planned, calls = _plan(
        "Matthijs de Ligt và Cristiano Ronaldo thì ai được cho mượn nhiều hơn không tính Juventus", None, planner,
    )
    assert len(calls) == 1 and planned.plan.excluded_ids == {"juve"}


def test_comparison_by_season_is_not_counted_without_the_season_filter() -> None:
    planned, _ = _plan(LOAN_QUESTION, selections=[ChatEntitySelection(mention="ronaldo", entity_id="cr7")])
    planned.plan.seasons = ("2019/20",)
    assert not handlers.CountComparisonHandler().matches(planned.plan)


def test_manager_ranking_is_left_to_the_planner() -> None:
    clarify = {"turn": "new", "query": {"op": "out_of_scope", "reason": "not_stored"}}
    for question in ("Top 3 HLV có mâu thuẫn nhiều nhất", "Top 10 đội có ít nhất ba chuyển nhượng"):
        _, calls = _plan(question, None, clarify)
        assert len(calls) == 1, question
    players, calls = _plan("Top 5 cầu thủ được cho mượn nhiều nhất")
    assert not calls and (players.plan.aggregate.relation, players.plan.aggregate.node_type) == ("loaned", "Person")
