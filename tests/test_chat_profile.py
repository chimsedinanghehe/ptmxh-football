"""Câu hỏi hồ sơ infobox: luật tất định, bind và câu trả lời đọc thẳng từ node có trích revision."""

from __future__ import annotations

import json
from types import SimpleNamespace

import football_kg.api  # noqa: F401  (khởi tạo package api trước chat để tránh import vòng)
from football_kg.api.schemas import (
    ChatRequest, ChatTurn, EntityProfile, EntitySummary, EvidenceItem, GraphEdge,
)
from football_kg.chat import handlers
from football_kg.chat.entity_resolution import EntityNameIndex
from football_kg.chat.neo4j_repository import EvidenceBackedEdge, RetrievedEntity
from football_kg.chat.service import ChatService
from football_kg.config import load_chat_settings


def _entity(entity_id: str, name: str, kind: str, aliases=()) -> RetrievedEntity:
    return RetrievedEntity(
        EntitySummary(entity_id=entity_id, entity_type=kind, name=name, aliases=list(aliases)),
        {"pagerank": 0.001},
    )


ALONSO = _entity("wd:Q208104", "Xabi Alonso", "Person")
IRVINE = _entity("wd:Q6195848", "Jim Irvine (footballer)", "Person", ["Jim Irvine"])
RENNES = _entity("wd:Q19509", "Stade Rennais FC", "Club", ["Rennes"])
INDEX = EntityNameIndex([ALONSO, IRVINE, RENNES])
SETTINGS = load_chat_settings()
PROFILES = {
    "wd:Q208104": EntityProfile(
        full_name="Xabier Alonso Olano", birth_date="1981-11-25", birth_place="Tolosa, Spain",
        height_cm=183, positions=["Midfielder"],
        source_url="https://en.wikipedia.org/w/index.php?oldid=1384510117",
    ),
    "wd:Q6195848": EntityProfile(
        birth_date="1940-08-17", death_date="2026-05", positions=["Forward"],
        source_url="https://en.wikipedia.org/w/index.php?oldid=1383142017",
    ),
    "wd:Q19509": EntityProfile(
        founded="1901-03-10", ground="Roazhon Park", capacity=29778,
        source_url="https://en.wikipedia.org/w/index.php?oldid=1382144991",
    ),
}


def _ask(message: str, *planner_outputs: dict, history: list[ChatTurn] | None = None, profiles=PROFILES):
    """Lập kế hoạch rồi trả lời; planner chỉ được gọi khi ca kiểm thử cho output của nó."""
    replies = iter(planner_outputs)
    calls: list[dict] = []

    def create(**kwargs):
        calls.append(json.loads(kwargs["input"]))
        reply = next(replies, None)
        assert reply is not None, f"planner LLM was called for {calls[-1]['question']!r}"
        return SimpleNamespace(output_text=json.dumps(reply))

    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(create=create)), model="test", provider="openai",
    )
    repo = SimpleNamespace(
        snapshot_id="s", entity_name_index=INDEX,
        entity_profiles=lambda ids: {key: profiles[key] for key in ids if key in profiles},
    )
    payload = ChatRequest(message=message, history=history or [])
    planned = service.plan(payload, repo, history or [])
    response = handlers.dispatch(handlers.ChatContext(
        payload=payload, plan=planned.plan, repo=repo, history=history or [], settings=SETTINGS,
        provider="p", model="m", system_prompt="", generate=lambda *_, **__: "writer must not be called",
    ))
    return response, calls


def test_birth_date_and_height_come_from_the_infobox_with_its_revision() -> None:
    response, calls = _ask("Xabi Alonso sinh năm nào, cao bao nhiêu?")

    assert not calls
    assert response.answer == "- Xabi Alonso — ngày sinh: 25/11/1981; chiều cao: 183 cm [1]"
    assert response.citations[0].url == "https://en.wikipedia.org/w/index.php?oldid=1384510117"
    assert response.grounding_status == "fully_grounded"


def test_club_ground_and_capacity_by_alias() -> None:
    response, calls = _ask("Sân nhà của Rennes chứa được bao nhiêu người?")

    assert not calls
    assert response.answer == "- Stade Rennais FC — sức chứa: 29.778 chỗ; sân nhà: Roazhon Park [1]"


def test_missing_fact_is_said_plainly_and_nothing_is_inferred_from_it() -> None:
    response, _ = _ask("Xabi Alonso mất năm nào?")

    assert response.answer == "- Xabi Alonso — infobox Wikipedia không ghi ngày mất"
    assert "còn sống" not in response.answer
    assert response.citations == [] and response.grounding_status == "insufficient_evidence"


def test_partial_dates_keep_their_precision() -> None:
    response, _ = _ask("Jim Irvine qua đời khi nào?")

    assert response.answer == "- Jim Irvine (footballer) — ngày mất: tháng 05/2026 [1]"


def test_entity_without_a_profile_says_so() -> None:
    response, _ = _ask("Xabi Alonso sinh năm nào?", profiles={})

    assert response.answer == "- Xabi Alonso — snapshot chưa có hồ sơ infobox của thực thể này."
    assert not response.grounded


def test_planner_profile_op_answers_a_pronoun_follow_up() -> None:
    planner = {"turn": "switch_request", "query": {
        "op": "profile", "entities": ["Xabi Alonso"], "facts": ["positions"],
    }}
    history = [
        ChatTurn(role="user", content="Xabi Alonso dẫn dắt đội nào?"),
        ChatTurn(role="assistant", content="Xabi Alonso dẫn dắt Bayer Leverkusen [1]."),
    ]
    response, calls = _ask("ông ấy đá vị trí gì", planner, history=history)

    assert len(calls) == 1
    assert response.answer == "- Xabi Alonso — vị trí: Midfielder [1]"


def test_mixed_profile_and_relation_question_goes_to_the_planner() -> None:
    planner = {"turn": "new", "query": {"op": "out_of_scope", "reason": "unrelated"}}
    _, calls = _ask("Xabi Alonso sinh năm nào và đá cho những CLB nào?", planner)

    assert len(calls) == 1


def test_profile_and_club_question_together_goes_to_the_planner() -> None:
    planner = {"turn": "new", "query": {"op": "out_of_scope", "reason": "unrelated"}}
    _, calls = _ask("Xabi Alonso chơi ở vị trí nào và CLB nào?", planner)

    assert len(calls) == 1


def test_club_word_before_the_name_is_not_part_of_the_name() -> None:
    response, calls = _ask("Sân nhà của CLB Rennes là gì?")

    assert not calls
    assert response.answer == "- Stade Rennais FC — sân nhà: Roazhon Park [1]"


def _introduce(*writer_replies: str, edges=()):
    """ "Xabi Alonso là ai?" qua GraphRAG; trả (response, input của từng lần gọi người viết)."""
    replies = iter(writer_replies)
    writer_inputs: list[str] = []
    service = ChatService(client=SimpleNamespace(), model="test", provider="openai")
    repo = SimpleNamespace(
        snapshot_id="s", entity_name_index=INDEX,
        entity_profiles=lambda ids: {key: PROFILES[key] for key in ids if key in PROFILES},
        context_edges=lambda *args, **kwargs: list(edges), paths=lambda *args, **kwargs: [],
        search_entities=lambda *args, **kwargs: [],
    )
    payload = ChatRequest(message="Xabi Alonso là ai?")
    planned = service.plan(payload, repo, [])

    def generate(_system: str, text: str, _tokens: int) -> str:
        writer_inputs.append(text)
        return next(replies)

    response = handlers.dispatch(handlers.ChatContext(
        payload=payload, plan=planned.plan, repo=repo, history=[], settings=SETTINGS,
        provider="p", model="m", system_prompt="", generate=generate,
    ))
    return response, writer_inputs


ALONSO_AT_RENNES = EvidenceBackedEdge(
    ALONSO.summary,
    GraphEdge(edge_id="e1", source_id=ALONSO.summary.entity_id, target_id=RENNES.summary.entity_id,
              relation_type="PLAYED_FOR"),
    RENNES.summary,
    [EvidenceItem(evidence_id="ev1", source_url="https://example.test/1",
                  sentence="Alonso played for Rennes.", retrieved_at="2026-12-01T00:00:00+00:00")],
)


def test_introduction_puts_the_cited_profile_before_the_writer_answer() -> None:
    response, writer_inputs = _introduce("Xabi Alonso từng chơi cho Stade Rennais FC [1].", edges=[ALONSO_AT_RENNES])

    assert "25/11/1981" not in writer_inputs[0]  # người viết không thấy hồ sơ
    first, second = response.answer.split("\n")
    assert first.startswith("- Xabi Alonso — tên đầy đủ: Xabier Alonso Olano; ngày sinh: 25/11/1981")
    assert first.endswith("[2]") and second == "Xabi Alonso từng chơi cho Stade Rennais FC [1]."
    assert [item.index for item in response.citations] == [1, 2]
    assert response.citations[1].url == "https://en.wikipedia.org/w/index.php?oldid=1384510117"
    assert response.grounding_status == "fully_grounded"


def test_introduction_without_relations_still_gives_the_profile() -> None:
    response, writer_inputs = _introduce()

    assert not writer_inputs
    assert response.answer.startswith("- Xabi Alonso — tên đầy đủ: Xabier Alonso Olano")
    assert response.grounding_status == "partially_grounded"


def test_writer_year_absent_from_context_and_profile_is_dropped() -> None:
    response, writer_inputs = _introduce(
        "Xabi Alonso sinh năm 1999 và chơi cho Rennes [1].",
        "Xabi Alonso sinh năm 1999 và chơi cho Rennes [1].",
        edges=[ALONSO_AT_RENNES],
    )

    assert len(writer_inputs) == 2 and "1999" in writer_inputs[1]  # được yêu cầu viết lại một lần
    assert "1999" not in response.answer
    assert response.grounding_status == "partially_grounded"  # chỉ còn dòng hồ sơ có nguồn


def test_age_question_says_age_is_not_computed_and_gives_the_birth_date() -> None:
    response, calls = _ask("Xabi Alonso bao nhiêu tuổi?")

    assert not calls
    assert response.answer == (
        "Đồ thị không tính tuổi; dưới đây là ngày sinh theo infobox Wikipedia.\n"
        "- Xabi Alonso — ngày sinh: 25/11/1981 [1]"
    )
