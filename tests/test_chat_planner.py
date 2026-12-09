"""Planner LLM-first: output có kiểu của model → kế hoạch → câu trả lời, với model giả."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

import football_kg.api  # noqa: F401  (khởi tạo package api trước chat để tránh import vòng)
from football_kg.api.schemas import (
    ChatRequest, ChatState, ChatStateEntity, ChatTurn, EntitySummary, EvidenceItem, GraphEdge,
)
from football_kg.chat import handlers, messages
from football_kg.chat.entity_resolution import EntityNameIndex
from football_kg.chat.neo4j_repository import EvidenceBackedEdge, RetrievedEntity
from football_kg.chat.planner import SCHEMA, plan_turn
from football_kg.config import load_chat_settings


def _entity(entity_id: str, name: str, kind: str, pagerank: float = 0.001) -> RetrievedEntity:
    return RetrievedEntity(
        EntitySummary(entity_id=entity_id, entity_type=kind, name=name), {"pagerank": pagerank},
    )


CHELSEA = _entity("chelsea", "Chelsea F.C.", "Club", 0.01)
WBA = _entity("wba", "West Bromwich Albion F.C.", "Club")
BARCA = _entity("barca", "FC Barcelona", "Club", 0.01)
REAL = _entity("real", "Real Madrid CF", "Club", 0.01)
MESSI = _entity("messi", "Lionel Messi", "Person", 0.01)
INDEX = EntityNameIndex([CHELSEA, WBA, BARCA, REAL, MESSI])
SETTINGS = load_chat_settings()


def _plan(outputs: list[dict | str], message: str, history: list[ChatTurn] | None = None):
    replies = iter(outputs)
    calls: list[dict] = []
    logged: list[str] = []

    def generate(instructions: str, user_input: str, max_tokens: int, schema=None) -> str:
        calls.append(json.loads(user_input))
        reply = next(replies)
        return reply if isinstance(reply, str) else json.dumps(reply)

    planned = plan_turn(
        generate, "prompt", ChatRequest(message=message, history=history or []), history or [],
        INDEX, SETTINGS.retrieval, log=logged.append,
    )
    return planned, calls, logged


def _answer(plan, repo) -> object:
    return handlers.dispatch(handlers.ChatContext(
        payload=ChatRequest(message="x"), plan=plan, repo=repo, history=[], settings=SETTINGS,
        provider="p", model="m", system_prompt="", generate=lambda *_, **__: "",
    ))


def test_ranking_by_one_relation_counts_only_that_edge() -> None:
    planned, _, _ = _plan(
        [{"turn": "new", "query": {"op": "aggregate", "relation": "transferred", "node_type": "Club", "limit": 2}}],
        "clb nào chuyển nhượng nhiều nhất",
    )
    seen = []
    repo = SimpleNamespace(snapshot_id="s", relation_totals=lambda query: seen.append(query) or [
        {"entity_id": "chelsea", "name": "Chelsea F.C.", "entity_type": "Club", "total": 52},
        {"entity_id": "wba", "name": "West Bromwich Albion F.C.", "entity_type": "Club", "total": 47},
    ])
    response = _answer(planned.plan, repo)
    assert seen[0].edge_types == ("TRANSFERRED_TO",)
    assert "1. Chelsea F.C.: 52" in response.answer
    assert "chuyển nhượng" in response.answer  # câu trả lời nói rõ đã đếm gì
    assert [item.name for item in response.state.results] == ["Chelsea F.C.", "West Bromwich Albion F.C."]


def test_how_many_for_named_club_counts_its_cited_list_not_a_ranking() -> None:
    planned, _, _ = _plan(
        [{"turn": "new", "query": {"op": "relations", "entities": ["chelsea"], "relation": "transferred", "answer": "how_many"}}],
        "có bao nhiêu cầu thủ từng chuyển đến chelsea",
    )
    assert planned.plan.aggregate is None
    assert planned.plan.count_relation == "transferred"
    assert planned.plan.relation_types == {"TRANSFERRED_TO", "LOANED_TO"}


def test_count_with_two_named_entities_keeps_the_relation_between_them() -> None:
    """"Messi có từng đá cho Real Madrid không?" hay bị model ghi answer=how_many: không được
    biến thành hai tổng số rời rạc mà mất quan hệ giữa hai thực thể."""
    planned, _, _ = _plan(
        [{"turn": "new", "query": {"op": "relations", "entities": ["messi", "real madrid"], "relation": "played_for", "answer": "how_many"}}],
        "messi có từng đá cho real madrid không",
    )
    assert planned.plan.aggregate is None
    assert [item.summary.name for item in planned.plan.entities] == ["Lionel Messi", "Real Madrid CF"]
    assert planned.plan.relation_types == {"PLAYED_FOR", "LOANED_TO"}


@pytest.mark.parametrize(("node_type", "entity_type"), [("all", None), ("Club", "Club"), (None, None)])
def test_metric_ranking_scope_covers_the_whole_graph_unless_narrowed(node_type, entity_type) -> None:
    query = {"op": "metric", "metric": "pagerank", "mode": "rank"}
    if node_type:
        query["node_type"] = node_type
    planned, _, _ = _plan([{"turn": "new", "query": query}], "top 5 theo pagerank")
    assert planned.plan.metric_query.entity_type == entity_type


def test_find_requires_every_condition() -> None:
    planned, _, _ = _plan(
        [{"turn": "new", "query": {"op": "find", "node_type": "Person", "conditions": [
            {"relation": "played_for", "target": "Barcelona"}, {"relation": "played_for", "target": "Real Madrid"},
        ]}}],
        "cầu thủ nào chơi cho cả Barcelona và Real Madrid",
    )
    targets = [condition[2] for condition in planned.plan.find.conditions]
    assert targets == ["barca", "real"]
    repo = SimpleNamespace(
        snapshot_id="s", entity_name_index=INDEX,
        entities_matching_all=lambda query: [{"entity_id": "eto", "name": "Samuel Eto'o"}],
        context_edges=lambda *args, **kwargs: [],
    )
    answer = _answer(planned.plan, repo).answer
    assert "FC Barcelona" in answer and "Real Madrid CF" in answer and "Samuel Eto'o" in answer


def test_find_cites_the_edges_of_each_result_and_counts_the_uncited_rest() -> None:
    planned, _, _ = _plan(
        [{"turn": "new", "query": {"op": "find", "node_type": "Person", "conditions": [
            {"relation": "played_for", "target": "Barcelona"}, {"relation": "played_for", "target": "Real Madrid"},
        ]}}],
        "cầu thủ nào chơi cho cả Barcelona và Real Madrid",
    )
    eto = EntitySummary(entity_id="eto", entity_type="Person", name="Samuel Eto'o")
    requested = []

    def context_edges(entity_ids, path_edge_ids, *, neighbor_ids, **_kwargs):
        requested.append(neighbor_ids)
        club = INDEX.by_id[entity_ids[0]].summary
        evidence = EvidenceItem(
            evidence_id=f"ev:{club.entity_id}", source_url="https://example.test/eto", sentence="Career table",
            retrieved_at="2026-12-01T00:00:00+00:00",
        )
        edge = GraphEdge(
            edge_id=f"e:{club.entity_id}", source_id="eto", target_id=club.entity_id, relation_type="PLAYED_FOR",
        )
        return [EvidenceBackedEdge(eto, edge, club, [evidence])]

    repo = SimpleNamespace(
        snapshot_id="s", entity_name_index=INDEX, context_edges=context_edges,
        entities_matching_all=lambda query: [
            {"entity_id": "eto", "name": "Samuel Eto'o"}, {"entity_id": "figo", "name": "Luís Figo"},
        ],
    )
    response = _answer(planned.plan, repo)
    assert requested == [("eto", "figo"), ("eto", "figo")]  # chỉ cạnh tới chính tập kết quả
    assert "Samuel Eto'o [1, 2]" in response.answer
    assert "Luís Figo" not in response.answer and "còn 1 thực thể khác" in response.answer
    assert response.grounding_status == "fully_grounded" and len(response.citations) == 2


def test_broken_json_is_retried_with_the_error() -> None:
    good = {"turn": "new", "query": {"op": "relations", "entities": ["Messi"], "relation": "played_for"}}
    planned, calls, logged = _plan(['{"turn":"new","query":{"op":"relations"]"}', good], "Messi chơi cho đội nào")
    assert planned.attempts == 2
    assert [item.summary.name for item in planned.plan.entities] == ["Lionel Messi"]
    assert "previous_attempt" in calls[1] and calls[1]["previous_attempt"]["error"]
    assert logged and logged[0].startswith("planner-rejected")


def test_invented_name_is_sent_back_to_the_model() -> None:
    invented = {"turn": "new", "query": {"op": "relations", "entities": ["Real Madrid"], "relation": "played_for"}}
    good = {"turn": "new", "query": {"op": "relations", "entities": ["Messi"], "relation": "played_for"}}
    planned, calls, _ = _plan([invented, good], "Messi chơi cho đội nào")
    assert "does not appear" in calls[1]["previous_attempt"]["error"]
    assert [item.summary.name for item in planned.plan.entities] == ["Lionel Messi"]


def test_two_failures_ask_the_user_to_rephrase() -> None:
    planned, _, _ = _plan(["not json", "still not json"], "???")
    assert planned.output is None
    assert planned.plan.response_note == messages.UNSUPPORTED_REQUEST


def test_follow_up_can_name_an_item_from_the_previous_results() -> None:
    state = ChatState(results=[
        ChatStateEntity(entity_id="chelsea", name="Chelsea F.C."),
        ChatStateEntity(entity_id="wba", name="West Bromwich Albion F.C."),
    ])
    history = [
        ChatTurn(role="user", content="CLB nào nhận nhiều chuyển nhượng nhất"),
        ChatTurn(role="assistant", content="1. Chelsea F.C.: 52\n2. West Bromwich Albion F.C.: 47", state=state),
    ]
    planned, calls, _ = _plan(
        [{"turn": "follow_up", "query": {"op": "relations", "entities": ["West Bromwich Albion F.C."], "relation": "played_for"}}],
        "những cầu thủ nào từng chơi cho đội thứ hai", history,
    )
    assert calls[0]["previous"]["results"] == ["1. Chelsea F.C.", "2. West Bromwich Albion F.C."]
    assert [item.summary.entity_id for item in planned.plan.entities] == ["wba"]


def test_years_the_user_did_not_write_are_dropped() -> None:
    planned, _, _ = _plan(
        [{"turn": "new", "query": {"op": "relations", "entities": ["Messi"], "relation": "played_for", "start_year": 2004}}],
        "Messi chơi cho đội nào",
    )
    assert planned.plan.scope.years is None


def test_schema_stays_within_what_the_ollama_grammar_accepts() -> None:
    text = json.dumps(SCHEMA)
    assert "(?:" not in text and "\\\\d" not in text
