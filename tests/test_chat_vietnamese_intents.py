from dataclasses import dataclass, replace
from types import SimpleNamespace

import pytest

from football_kg.api.schemas import (
    ChatEntitySelection,
    ChatRequest,
    ChatTurn,
    EntitySummary,
    EvidenceItem,
    GraphEdge,
    PathResult,
)
from football_kg.chat.entity_resolution import EntityNameIndex
from football_kg.chat.neo4j_repository import EvidenceBackedEdge, RetrievedEntity
from football_kg.chat.service import ChatService
from football_kg.chat import messages
from football_kg.chat.fast_path import deterministic_plan
from football_kg.config import load_chat_settings
from chat_fakes import is_planner_call, planned, relations, scripted_client


def _evidence(identifier: str, sentence: str) -> EvidenceItem:
    return EvidenceItem(
        evidence_id=identifier,
        source_url=f"https://example.test/{identifier}",
        section="Career",
        sentence=sentence,
        retrieved_at="2026-11-30T00:00:00+00:00",
    )


def _edge(
    source: EntitySummary,
    target: EntitySummary,
    relation_type: str,
    identifier: str,
) -> EvidenceBackedEdge:
    evidence = _evidence(identifier, f"{source.name} {relation_type} {target.name}.")
    return EvidenceBackedEdge(
        source=source,
        edge=GraphEdge(
            edge_id=f"edge:{identifier}",
            source_id=source.entity_id,
            target_id=target.entity_id,
            relation_type=relation_type,
            evidence_count=1,
            source_urls=[evidence.source_url],
        ),
        target=target,
        evidence=[evidence],
    )


@dataclass
class IntentRepository:
    entity: EntitySummary
    rows: list[EvidenceBackedEdge]
    snapshot_id: str = "snapshot:intent-tests"
    metric_rows: tuple[dict, ...] = ()

    def __post_init__(self) -> None:
        self.entity_name_index = EntityNameIndex([RetrievedEntity(self.entity, {})])
        self.search_terms = ""
        self.requested_relation_types: set[str] = set()

    def search_entities(self, terms: str, *, limit: int) -> list[RetrievedEntity]:
        self.search_terms = terms
        return [RetrievedEntity(self.entity, {"entity_id": self.entity.entity_id})][:limit]

    def paths(self, *_args, **_kwargs):
        return []

    def context_edges(self, *_args, relation_types: set[str], **_kwargs):
        self.requested_relation_types = relation_types
        return self.rows

    def graph_analytics(self, **_kwargs):
        raise AssertionError("A relationship question must not request graph analytics")

    def metric_results(self, query):
        rows = sorted(self.metric_rows, key=lambda row: row["value"], reverse=query.descending)
        return [row for row in rows if row["metric"] == query.metric][:query.limit]


def _scripted_service(planner_output: str, answer: str = "") -> tuple[ChatService, list[str]]:
    """ChatService whose planner returns ``planner_output`` and writer returns ``answer``."""
    client, calls = scripted_client(planner_output, answer)
    return ChatService(client=client, model="test-model", provider="openai"), calls


def test_relation_list_uses_grounded_fallback_when_small_model_omits_citations() -> None:
    daniel = EntitySummary(
        entity_id="wd:daniel",
        entity_type="Person",
        name="Daniel James",
        aliases=["Dan James"],
        roles=["player"],
    )
    united = EntitySummary(
        entity_id="wd:united",
        entity_type="Club",
        name="Manchester United F.C.",
        roles=["club"],
    )
    fulham = EntitySummary(
        entity_id="wd:fulham",
        entity_type="Club",
        name="Fulham F.C.",
        roles=["club"],
    )
    repo = IntentRepository(
        daniel,
        [
            _edge(daniel, united, "PLAYED_FOR", "united"),
            _edge(daniel, fulham, "LOANED_TO", "fulham"),
        ],
    )

    class CitationOmittingResponses:
        def create(self, **kwargs):
            if is_planner_call(kwargs["input"]):
                return SimpleNamespace(output_text=relations("Daniel James"))
            return SimpleNamespace(
                output_text="Daniel James từng chơi cho Manchester United và Fulham."
            )

    service = ChatService(
        client=SimpleNamespace(responses=CitationOmittingResponses()),
        model="small-test-model",
        provider="openai",
    )
    response = service.answer(
        ChatRequest(message="Daniel James từng chơi cho CLB nào?"),
        repo,
    )

    assert response.grounding_status == "fully_grounded"
    assert response.grounded is True
    assert response.answer == (
        "Daniel James:\n"
        "- Từng thi đấu cho: Manchester United F.C. [1].\n"
        "- Từng được cho mượn đến: Fulham F.C. [2]."
    )


def test_count_for_one_entity_keeps_the_cited_list() -> None:
    """Planner nhầm câu liệt kê thành câu đếm vẫn không làm mất danh sách và nguồn."""
    daniel = EntitySummary(entity_id="wd:daniel", entity_type="Person", name="Daniel James")
    united = EntitySummary(entity_id="wd:united", entity_type="Club", name="Manchester United F.C.")
    fulham = EntitySummary(entity_id="wd:fulham", entity_type="Club", name="Fulham F.C.")
    repo = IntentRepository(
        daniel,
        [_edge(daniel, united, "PLAYED_FOR", "united"), _edge(daniel, fulham, "LOANED_TO", "fulham")],
    )
    service, _ = _scripted_service(relations("Daniel James", answer="how_many"), "Hai CLB.")

    response = service.answer(ChatRequest(message="Daniel James từng chơi cho những CLB nào?"), repo)

    assert response.grounding_status == "fully_grounded"
    assert response.answer.startswith("Daniel James: 2 CLB")
    assert "Manchester United F.C. [1]" in response.answer and "Fulham F.C. [2]" in response.answer
    assert len(response.citations) == 2


@pytest.mark.parametrize(
    ("question", "history", "mention"),
    [
        ("Rivlado từng đá cho CLB nào?", [], "Rivlado"),
        ("rivaldo clb nao", [], "rivaldo"),
        ("Thế còn Rivaldo?", [{"role": "user", "content": "Messi từng đá cho đội nào?"}], "Rivaldo"),
        ("Anh ấy từng chơi cho CLB nào?", [{"role": "user", "content": "Rivlado là ai?"}], "Rivlado"),
        ("Những đội nào từng có Rivlado trong đội hình?", [], "Rivlado"),
    ],
)
def test_chat_understands_typo_follow_up_and_semantic_intent(question, history, mention) -> None:
    rivaldo = EntitySummary(entity_id="rivaldo", entity_type="Person", name="Rivaldo")
    club = EntitySummary(entity_id="club", entity_type="Club", name="Example FC")
    repo = IntentRepository(rivaldo, [_edge(rivaldo, club, "PLAYED_FOR", "career")])
    columbus = EntitySummary(entity_id="columbus", entity_type="Club", name="Columbus Crew", aliases=["CLB"])
    vlado = EntitySummary(entity_id="vlado", entity_type="Person", name="Vlado Lemić")
    repo.entity_name_index = EntityNameIndex([
        RetrievedEntity(rivaldo, {}), RetrievedEntity(columbus, {}), RetrievedEntity(vlado, {}),
    ])
    calls: list[str] = []

    def create(**kwargs):
        calls.append(kwargs["input"])
        if is_planner_call(kwargs["input"]):
            return SimpleNamespace(output_text=relations(mention, limit=10))
        return SimpleNamespace(output_text="Rivaldo từng chơi cho Example FC. [1]")

    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(create=create)),
        model="test-model", provider="openai",
    )
    result = service.answer(ChatRequest(message=question, history=history), repo)

    assert [entity.entity_id for entity in result.entities] == ["rivaldo"]
    assert result.grounded
    assert repo.requested_relation_types == {"PLAYED_FOR", "LOANED_TO"}
    assert is_planner_call(calls[0])
    assert "Example FC" in result.answer


def test_chat_uses_valid_unknown_plan_even_when_question_contains_relation_terms() -> None:
    player = EntitySummary(entity_id="rivaldo", entity_type="Person", name="Rivaldo")
    club = EntitySummary(entity_id="club", entity_type="Club", name="Example FC")
    repo = IntentRepository(player, [_edge(player, club, "PLAYED_FOR", "career")])
    calls = []

    def create(**kwargs):
        calls.append(kwargs["input"])
        return SimpleNamespace(output_text=planned("out_of_scope", reason="unrelated"))

    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(create=create)),
        model="test-model", provider="openai",
    )
    result = service.answer(ChatRequest(message="Viết bài thơ có cụm từ Rivaldo từng thi đấu cho."), repo)

    assert not result.grounded
    assert not result.entities
    assert len(calls) == 1 and is_planner_call(calls[0])


def _chat_entity(entity_id: str, name: str, entity_type: str = "Person", **kwargs) -> RetrievedEntity:
    return RetrievedEntity(
        EntitySummary(entity_id=entity_id, name=name, entity_type=entity_type, **kwargs), {},
    )


@pytest.mark.parametrize("question", [
    "messi và ronaldo có quan hệ gì",
    "messi và ronaldo có mối quan hệ là gì",
    "Mối quan hệ giữa Messi và Ronaldo là gì?",
])
def test_explicit_relationship_paraphrases_prompt_for_the_same_entity(question: str) -> None:
    messi = _chat_entity("messi", "Lionel Messi")
    cristiano = _chat_entity("cr7", "Cristiano Ronaldo")
    ronaldo_brazil = _chat_entity("r9", "Ronaldo (Brazilian footballer)")
    ronaldinho = _chat_entity("ronaldinho", "Ronaldinho", aliases=["Ronaldo de Assis Moreira"])
    di_maria = _chat_entity("di-maria", "Ángel Di María")
    path_rows = [
        _edge(messi.summary, di_maria.summary, "TEAMMATE_OF", "messi-di-maria"),
        _edge(cristiano.summary, di_maria.summary, "TEAMMATE_OF", "cr7-di-maria"),
    ]
    repo = IntentRepository(messi.summary, path_rows)
    repo.entity_name_index = EntityNameIndex([messi, cristiano, ronaldo_brazil, ronaldinho, di_maria])
    repo.paths = lambda *_args, **_kwargs: [PathResult(
        hops=2,
        nodes=[messi.summary, di_maria.summary, cristiano.summary],
        edges=[row.edge for row in path_rows],
    )]
    calls = []

    def create(**kwargs):
        calls.append(kwargs["input"])
        return SimpleNamespace(output_text=planned("out_of_scope", reason="unrelated"))

    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(create=create)),
        model="test-model", provider="openai",
    )

    first = service.answer(ChatRequest(message=question), repo)
    assert first.clarification is not None
    assert first.clarification.mention == "ronaldo"
    assert [item.entity_id for item in first.clarification.choices] == ["cr7", "r9"]

    selected = service.answer(ChatRequest(
        message=question,
        entity_selections=[ChatEntitySelection(mention="ronaldo", entity_id="cr7")],
    ), repo)
    assert selected.clarification is None
    assert selected.grounded
    assert selected.reasoning_type == "multi_hop"
    assert [item.entity_id for item in selected.entities] == ["messi", "cr7"]
    assert len(calls) == 0


def test_short_names_and_aliases_preserve_both_subjects() -> None:
    index = EntityNameIndex([
        _chat_entity("wd:Q615", "Lionel Messi"),
        _chat_entity("wd:Q483020", "Paris Saint-Germain FC", "Club"),
        _chat_entity("wd:Q7156", "FC Barcelona", "Club", aliases=["Barcelona"]),
        _chat_entity("barcelona-women", "FC Barcelona Femení", "Club", aliases=["Barcelona"]),
    ])
    repo = SimpleNamespace(snapshot_id="s", entity_name_index=index)
    questions = {
        "PSG với Messi có liên quan gì?": (
            relations("PSG", "Messi", relation="any"), {"wd:Q615", "wd:Q483020"},
        ),
        "Messi từng đá cho Barcelona không?": (
            relations("Messi", "Barcelona"), {"wd:Q615", "wd:Q7156"},
        ),
        "FC Barcelona Femení có liên quan gì?": (
            relations("FC Barcelona Femení", relation="any"), {"barcelona-women"},
        ),
    }
    for question, (output, expected) in questions.items():
        service, _calls = _scripted_service(output)
        plan = service.plan(ChatRequest(message=question), repo, []).plan
        assert plan.clarification is None
        assert {entity.summary.entity_id for entity in plan.entities} == expected


def test_absent_direct_relation_does_not_invoke_model_for_an_indirect_path() -> None:
    messi = _chat_entity("messi", "Lionel Messi")
    madrid = _chat_entity("madrid", "Real Madrid CF", "Club", aliases=["Real Madrid"])
    repo = IntentRepository(messi.summary, [])
    repo.entity_name_index = EntityNameIndex([messi, madrid])

    def no_path(*_args, **_kwargs):
        pytest.fail("A direct relationship check must not search indirect paths.")

    repo.paths = no_path
    service, _calls = _scripted_service(relations("Messi", "Real Madrid"))
    result = service.answer(ChatRequest(message="Messi từng đá cho Real Madrid không?"), repo)

    assert not result.grounded
    assert {entity.entity_id for entity in result.entities} == {"messi", "madrid"}
    assert result.citations == []
    assert repo.requested_relation_types == {"PLAYED_FOR", "LOANED_TO"}


def test_follow_up_keeps_club_from_prior_question_but_replaces_player() -> None:
    index = EntityNameIndex([
        _chat_entity("messi", "Lionel Messi"),
        _chat_entity("neymar", "Neymar"),
        _chat_entity("wd:Q7156", "FC Barcelona", "Club", aliases=["Barcelona"]),
    ])
    request = ChatRequest(
        message="Neymar cũng đá cho đội đó à?",
        history=[{"role": "user", "content": "Messi từng chơi cho Barcelona không?"}],
    )
    service, _calls = _scripted_service(relations("Neymar", "Barcelona", turn="switch_entity"))
    repo = SimpleNamespace(snapshot_id="s", entity_name_index=index)
    plan = service.plan(request, repo, request.history).plan
    assert {item.summary.entity_id for item in plan.entities} == {"neymar", "wd:Q7156"}
    assert plan.relation_types == {"PLAYED_FOR", "LOANED_TO"}


def test_indirect_path_does_not_accept_a_made_up_claim_with_valid_citation_numbers() -> None:
    messi = _chat_entity("messi", "Lionel Messi")
    psg = _chat_entity("psg", "Paris Saint-Germain FC", "Club")
    diarra = _chat_entity("diarra", "Lassana Diarra")
    ronaldo = _chat_entity("ronaldo", "Cristiano Ronaldo")
    rows = [
        _edge(messi.summary, psg.summary, "PLAYED_FOR", "messi-psg"),
        _edge(diarra.summary, psg.summary, "TRANSFERRED_TO", "diarra-psg"),
        _edge(ronaldo.summary, diarra.summary, "TEAMMATE_OF", "cr-diarra"),
    ]
    repo = IntentRepository(messi.summary, rows)
    repo.entity_name_index = EntityNameIndex([messi, psg, diarra, ronaldo])
    repo.paths = lambda *_a, **_kw: [
        PathResult(
            hops=3, nodes=[messi.summary, psg.summary, diarra.summary, ronaldo.summary],
            edges=[row.edge for row in rows],
        ),
    ]
    calls = []

    def false_claim(**kwargs):
        calls.append(kwargs)
        if is_planner_call(kwargs["input"]):
            return SimpleNamespace(output_text=relations("Messi", "Cristiano Ronaldo", relation="any"))
        return SimpleNamespace(output_text="Messi và Cristiano Ronaldo từng thi đấu cùng nhau tại PSG [1, 2].")

    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(create=false_claim)),
        model="test-model", provider="openai",
    )
    result = service.answer(
        ChatRequest(message="Messi và Cristiano Ronaldo có mối quan hệ như nào?"), repo,
    )

    assert result.grounded and result.hops == 3
    assert len(calls) == 1 and is_planner_call(calls[0]["input"])
    assert "liên kết gián tiếp" in result.answer
    assert "Messi từng thi đấu cho Paris Saint-Germain FC. [1]" in result.answer
    assert "Lassana Diarra từng chuyển đến Paris Saint-Germain FC. [2]" in result.answer
    assert "Cristiano Ronaldo từng là đồng đội của Lassana Diarra. [3]" in result.answer
    assert "thi đấu cùng nhau" not in result.answer


def test_explicit_teammate_lookup_confirms_short_names_and_preserves_the_club() -> None:
    cristiano = _chat_entity("cr7", "Cristiano Ronaldo")
    ronaldo_brazil = _chat_entity("r9", "Ronaldo (Brazilian footballer)")
    ronaldinho = _chat_entity("ronaldinho", "Ronaldinho", aliases=["Ronaldo de Assis Moreira"])
    madrid = _chat_entity("madrid", "Real Madrid CF", "Club", aliases=["Real Madrid"])
    sociedad = _chat_entity("sociedad", "Real Sociedad", "Club")
    betis = _chat_entity("betis", "Real Betis", "Club")
    benzema = _chat_entity("benzema", "Karim Benzema")
    row = _edge(cristiano.summary, benzema.summary, "TEAMMATE_OF", "madrid-teammate")
    repo = IntentRepository(cristiano.summary, [])
    repo.entity_name_index = EntityNameIndex([
        cristiano, ronaldo_brazil, ronaldinho, sociedad, betis,
        replace(madrid, metrics={"pagerank": 0.01}),
    ])
    calls = []

    def club_teammates(player_id, club_id, **_kwargs):
        calls.append((player_id, club_id))
        return [row]

    repo.club_teammates = club_teammates
    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(
            create=lambda **_: pytest.fail("Explicit club questions should skip the classifier"),
        )),
        model="test-model", provider="openai",
    )
    request = ChatRequest(message="Ronaldo thi đấu cùng với ai ở Real?")

    player_question = service.answer(request, repo)
    assert player_question.clarification is not None
    assert player_question.clarification.mention == "ronaldo"
    assert [choice.entity_id for choice in player_question.clarification.choices] == ["cr7", "r9"]

    # "Real" không cần hỏi lại: Real Madrid nổi trội hẳn các CLB trùng tên.
    request.entity_selections.append(ChatEntitySelection(mention="ronaldo", entity_id="cr7"))
    response = service.answer(request, repo)
    assert response.clarification is None
    assert response.grounded and response.citations
    assert "Karim Benzema" in response.answer
    assert calls == [("cr7", "madrid")]

    plan = service.plan(ChatRequest(
        message="Cristiano Ronaldo thi đấu cùng với ai ở Real Sociedad?",
    ), repo, []).plan
    assert [item.summary.entity_id for item in plan.entities] == ["cr7", "sociedad"]


@pytest.mark.parametrize(("rico_pagerank", "expected"), [
    (0.0001, "thierry"),  # Thierry Henry nổi trội: trả lời luôn
    (0.0002, None),       # hai người ngang nhau: hỏi lại
])
def test_a_shared_surname_resolves_to_the_prominent_person_or_asks(rico_pagerank, expected) -> None:
    thierry = replace(_chat_entity("thierry", "Thierry Henry"), metrics={"pagerank": 0.0003})
    rico = replace(_chat_entity("rico", "Rico Henry"), metrics={"pagerank": rico_pagerank})
    repo = IntentRepository(thierry.summary, [])
    repo.entity_name_index = EntityNameIndex([rico, thierry])
    service, _calls = _scripted_service(relations("Henry"))

    plan = service.plan(ChatRequest(message="Henry từng chơi cho những CLB nào?"), repo, []).plan

    if expected:
        assert plan.clarification is None
        assert [item.summary.entity_id for item in plan.entities] == [expected]
    else:
        assert plan.clarification is not None
        assert [choice.entity_id for choice in plan.clarification.choices] == ["thierry", "rico"]


@pytest.mark.parametrize("question", [
    "Cristiano Ronaldo thi đấu cùng với ai ở Real Madrid mùa 2010/11?",
    "Viết một bài thơ có câu Cristiano Ronaldo thi đấu cùng với ai ở Real Madrid",
])
def test_teammate_fast_path_leaves_extra_scope_to_the_existing_planner(question: str) -> None:
    index = EntityNameIndex([
        _chat_entity("cr7", "Cristiano Ronaldo"),
        _chat_entity("madrid", "Real Madrid CF", "Club", aliases=["Real Madrid"]),
    ])
    assert deterministic_plan(ChatRequest(message=question), index, load_chat_settings().retrieval, []) is None


def test_semantic_teammate_followup_recovers_the_person_from_history() -> None:
    index = EntityNameIndex([
        _chat_entity("messi", "Lionel Messi"),
        _chat_entity("psg", "Paris Saint-Germain FC", "Club", aliases=["PSG"]),
        _chat_entity("madrid", "Real Madrid CF", "Club", aliases=["Real Madrid"]),
    ])
    history = [
        ChatTurn(role="user", content="Messi từng đá cho những đội nào?"),
        ChatTurn(role="assistant", content="Lionel Messi từng chơi cho PSG."),
        ChatTurn(role="user", content="Anh ấy có từng chơi cho Real Madrid không?"),
        ChatTurn(role="assistant", content="Snapshot chưa ghi nhận quan hệ này."),
        ChatTurn(role="user", content="Thế còn Inter Miami?"),
        ChatTurn(role="assistant", content="Chưa tìm thấy tên khớp với Inter Miami."),
    ]
    output = relations("Messi", "PSG", relation="teammate", seasons=["2022/23"], turn="follow_up")
    request = ChatRequest(message="Ở PSG anh ấy chơi cùng những ai mùa 2022/23?", history=history)
    service, _calls = _scripted_service(output)

    plan = service.plan(request, SimpleNamespace(snapshot_id="s", entity_name_index=index), history).plan

    assert [item.summary.entity_id for item in plan.entities] == ["messi", "psg"]
    assert plan.seasons == ("2022/23",)
    assert plan.response_note is None


def test_teammate_lookup_uses_club_and_season_as_filters() -> None:
    haaland = _chat_entity("haaland", "Erling Haaland")
    city = _chat_entity("city", "Manchester City F.C.", "Club", aliases=["Manchester City"])
    teammate = _chat_entity("de-bruyne", "Kevin De Bruyne")
    row = _edge(teammate.summary, haaland.summary, "TEAMMATE_OF", "squad")
    row = replace(
        row,
        edge=row.edge.model_copy(update={"seasons": ["2022/23", "2023/24"]}),
        evidence=[
            _evidence("squad-2324", "Manchester City F.C. squad table for the 2023/24 season."),
            _evidence("squad-2223", "Manchester City F.C. squad table for the 2022/23 season."),
        ],
    )
    repo = IntentRepository(haaland.summary, [])
    repo.entity_name_index = EntityNameIndex([haaland, city, teammate])

    def club_teammates(player_id, club_id, *, other_id, seasons):
        assert (player_id, club_id, other_id) == ("haaland", "city", None)
        assert "2022/23" in seasons
        return [row, row]

    repo.club_teammates = club_teammates
    service, _calls = _scripted_service(relations(
        "Haaland", "Manchester City", relation="teammate", seasons=["2022/23"],
    ))
    result = service.answer(
        ChatRequest(message="Haaland chơi cùng ai ở Manchester City mùa 2022/23?"), repo,
    )

    assert result.grounding_status == "fully_grounded"
    assert result.answer.count("Kevin De Bruyne") == 1
    assert "2022/23" in result.answer and "2023/24" not in result.answer
    assert len(result.citations) == 1
    assert "2022/23" in result.citations[0].sentence


def test_dated_club_overlap_is_partial_and_excludes_a_shared_boundary_year() -> None:
    messi = _chat_entity("messi", "Lionel Messi")
    psg = _chat_entity("wd:Q483020", "Paris Saint-Germain FC", "Club")
    neymar = _chat_entity("neymar", "Neymar")
    successor = _chat_entity("successor", "Later Arrival")
    repo = IntentRepository(messi.summary, [])
    repo.entity_name_index = EntityNameIndex([messi, psg, neymar, successor])

    def membership(person: RetrievedEntity, start: int, end: int) -> EvidenceBackedEdge:
        row = _edge(person.summary, psg.summary, "PLAYED_FOR", person.summary.entity_id)
        return replace(
            row, edge=row.edge.model_copy(update={"start_year": start, "end_year": end}),
            evidence=[_evidence(person.summary.entity_id, f"Career table for {person.summary.name}")],
        )

    repo.club_teammates = lambda *_a, **_kw: []
    repo.dated_club_memberships = lambda *_a, **_kw: [
        membership(messi, 2021, 2023),
        membership(neymar, 2017, 2023),
        membership(successor, 2023, 2026),
    ]
    service = ChatService(client=SimpleNamespace(), model="test-model", provider="openai")
    result = service.answer(ChatRequest(message="Messi chơi cùng ai ở PSG?"), repo)

    assert result.grounding_status == "partially_grounded"
    assert "Neymar" in result.answer and "2021–2023" in result.answer
    assert "Later Arrival" not in result.answer
    assert "chưa xác nhận họ cùng đội hình hoặc cùng ra sân" in result.answer
    assert len(result.citations) == 2


@pytest.mark.parametrize("question", [
    "messi từng thi đấu cùng với ai",
    "messi từng đá cùng với ai",
])
def test_teammate_list_uses_dated_memberships_when_direct_edges_are_missing(question) -> None:
    messi = _chat_entity("messi", "Lionel Messi")
    neymar = _chat_entity("neymar", "Neymar")
    successor = _chat_entity("successor", "Later Arrival")
    psg = _chat_entity("psg", "Paris Saint-Germain FC", "Club")
    barca = _chat_entity("barca", "FC Barcelona", "Club")
    repo = IntentRepository(messi.summary, [])
    repo.entity_name_index = EntityNameIndex([messi, neymar, successor, psg, barca])

    def membership(person, club, start, end):
        identifier = f"{person.summary.entity_id}-{club.summary.entity_id}"
        row = _edge(person.summary, club.summary, "PLAYED_FOR", identifier)
        return replace(
            row, edge=row.edge.model_copy(update={"start_year": start, "end_year": end}),
            evidence=[_evidence(identifier, f"Career table for {person.summary.name}")],
        )

    def dated_memberships(player_id, club_id, *, other_id):
        assert (player_id, club_id, other_id) == ("messi", None, None)
        return [
            membership(messi, psg, 2021, 2023),
            membership(neymar, psg, 2017, 2023),
            membership(neymar, barca, 2013, 2017),
            membership(successor, psg, 2023, 2026),
        ]

    repo.dated_club_memberships = dated_memberships
    def create(**kwargs):
        assert is_planner_call(kwargs["input"])
        return SimpleNamespace(output_text=relations("messi", relation="teammate"))

    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(create=create)),
        model="test-model", provider="openai",
    )
    result = service.answer(ChatRequest(message=question), repo)

    assert repo.requested_relation_types == {"TEAMMATE_OF"}
    assert result.grounding_status == "partially_grounded"
    assert result.answer.count("Neymar") == 1
    assert "2021–2023 tại Paris Saint-Germain FC" in result.answer
    assert "Later Arrival" not in result.answer
    assert len(result.citations) == 2


@pytest.mark.parametrize(("neymar_score", "expected"), [
    (0.01, "Lionel Messi và Neymar có cùng PageRank"),
    (0.02, "Neymar có PageRank cao hơn"),
    (None, "chưa có PageRank của Neymar"),
])
def test_follow_up_compares_only_the_metric_of_the_previous_question_entities(
    neymar_score, expected,
) -> None:
    messi = replace(_chat_entity("messi", "Lionel Messi"), metrics={"pagerank": 0.01})
    neymar = replace(_chat_entity("neymar", "Neymar"), metrics={"pagerank": neymar_score})
    chelsea = replace(_chat_entity("chelsea", "Chelsea F.C.", "Club"), metrics={"pagerank": 0.9})
    repo = IntentRepository(messi.summary, [])
    repo.entity_name_index = EntityNameIndex([messi, neymar, chelsea])

    def create(**kwargs):
        assert is_planner_call(kwargs["input"])
        return SimpleNamespace(output_text=planned(
            "metric", metric="pagerank", mode="rank", entities=["Chelsea F.C."], limit=1,
        ))

    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(create=create)),
        model="test-model", provider="openai",
    )
    result = service.answer(ChatRequest(
        message="ai có pagerank lớn hơn",
        history=[
            {"role": "user", "content": "cần bao nhiêu đường thì nối được messi với neymar"},
            {"role": "assistant", "content": "Có một đường qua Chelsea F.C."},
        ],
    ), repo)

    assert expected in result.answer
    assert "Chelsea" not in result.answer
    assert [entity.entity_id for entity in result.entities] == ["messi", "neymar"]
    assert result.grounded == (neymar_score is not None)
    assert result.paths == []


@pytest.mark.parametrize(
    ("right_club", "right_span", "expected"),
    [
        ("barca", (2003, 2008), "2004 đến 2008"),
        ("barca", (1995, 2000), "không trùng nhau"),
        ("milan", (2003, 2008), "chưa ghi nhận CLB chung"),
    ],
)
@pytest.mark.parametrize("question", ["Ronaldinho và messi cùng thi đấu ở clb nào", "ronaldinho messi chung clb nao"])
def test_shared_club_question_compares_two_playing_histories(right_club, right_span, expected, question) -> None:
    messi = _chat_entity("messi", "Lionel Messi")
    ronaldinho = _chat_entity("ronaldinho", "Ronaldinho")
    clubs = {
        "barca": _chat_entity("barca", "FC Barcelona", "Club"),
        "milan": _chat_entity("milan", "AC Milan", "Club"),
    }
    repo = IntentRepository(messi.summary, [])
    repo.entity_name_index = EntityNameIndex([messi, ronaldinho, *clubs.values()])

    def membership(person, club, years):
        row = _edge(person.summary, club.summary, "PLAYED_FOR", person.summary.entity_id)
        return replace(
            row,
            edge=row.edge.model_copy(update={"start_year": years[0], "end_year": years[1]}),
            evidence=[_evidence(person.summary.entity_id, f"Career table for {person.summary.name}")],
        )

    repo.playing_club_edges = lambda _ids: [
        membership(ronaldinho, clubs[right_club], right_span),
        membership(messi, clubs["barca"], (2004, 2021)),
    ]
    service, _calls = _scripted_service(relations("Ronaldinho", "Messi", shared=True))
    response = service.answer(ChatRequest(message=question), repo)

    assert response.grounding_status == "partially_grounded"
    assert expected in response.answer
    assert len(response.citations) == 2


PSG_HISTORY = [
    ChatTurn(role="user", content="Messi từng đá cho những đội nào?"),
    ChatTurn(role="assistant", content="Lionel Messi: Paris Saint-Germain *(FC) (2021–2023)* [1]."),
]


@pytest.mark.parametrize(
    ("message", "output", "entities", "seasons", "years", "excluded"),
    [
        # Season and years copied from the assistant's answer, not asked for by the user.
        (
            "Ở PSG anh ấy chơi cùng những ai?",
            relations(
                "Messi", "PSG", relation="teammate", seasons=["2021/22"],
                start_year=2021, end_year=2023, turn="follow_up",
            ),
            {"messi", "psg"}, (), None, set(),
        ),
        # Filters the user did write are kept.
        (
            "Ở PSG anh ấy chơi cùng những ai mùa 2022/23?",
            relations(
                "Messi", "PSG", relation="teammate", seasons=["2022/23"], start_year=2022,
                turn="follow_up",
            ),
            {"messi", "psg"}, ("2022/23",), (2022, None), set(),
        ),
        (
            "Messi nối với Neymar thế nào nếu không đi qua PSG?",
            planned("path", entities=["Messi", "Neymar"], exclude=["PSG"]),
            {"messi", "neymar"}, (), None, {"psg"},
        ),
    ],
)
def test_filters_must_come_from_the_users_words(
    message, output, entities, seasons, years, excluded,
) -> None:
    repo = IntentRepository(_chat_entity("messi", "Lionel Messi").summary, [])
    repo.entity_name_index = EntityNameIndex([
        _chat_entity("messi", "Lionel Messi"),
        _chat_entity("neymar", "Neymar"),
        _chat_entity("psg", "Paris Saint-Germain FC", "Club", aliases=["PSG"]),
    ])
    service, _calls = _scripted_service(output)

    plan = service.plan(ChatRequest(message=message, history=PSG_HISTORY), repo, PSG_HISTORY).plan

    assert {item.summary.entity_id for item in plan.entities} == entities
    assert plan.excluded_ids == excluded
    assert plan.seasons == seasons
    assert (plan.scope.years if plan.scope else None) == years


def test_goal_tallies_are_out_of_the_graphs_scope() -> None:
    repo = IntentRepository(_chat_entity("messi", "Lionel Messi").summary, [])
    service, calls = _scripted_service(planned("out_of_scope", reason="match_stats"))

    plan = service.plan(ChatRequest(message="Messi ghi bao nhiêu bàn ở World Cup 2022?"), repo, []).plan

    assert plan.response_note == messages.NO_MATCH_STATISTICS
    assert calls == []


def test_graph_list_names_the_relation_from_the_asked_entitys_side() -> None:
    pep = _chat_entity("pep", "Pep Guardiola").summary
    haaland = _chat_entity("haaland", "Erling Haaland").summary
    repo = IntentRepository(haaland, [_edge(pep, haaland, "COACHED_PLAYER", "coach")])
    service, _calls = _scripted_service(relations("Haaland", relation="coached"))

    result = service.answer(ChatRequest(message="Ai từng huấn luyện Haaland?"), repo)

    assert result.answer == "Erling Haaland từng được huấn luyện bởi: Pep Guardiola [1]."


def test_self_contained_ranking_question_ignores_the_previous_analytics_topic() -> None:
    repo = IntentRepository(_chat_entity("messi", "Lionel Messi").summary, [])
    history = [
        ChatTurn(role="user", content="Loại quan hệ nào phổ biến nhất?"),
        ChatTurn(role="assistant", content="Quan hệ phổ biến nhất là PLAYED_FOR."),
    ]
    service, calls = _scripted_service(planned("graph_stats", topic="relation_counts", turn="follow_up"))

    ranking = service.plan(
        ChatRequest(message="Top 5 cầu thủ có PageRank cao nhất?", history=history), repo, history,
    ).plan
    follow_up = service.plan(
        ChatRequest(message="Còn thấp nhất thì sao?", history=history), repo, history,
    ).plan

    assert ranking.metric_query is not None
    assert (ranking.metric_query.metric, ranking.metric_query.limit) == ("pagerank", 5)
    assert ranking.metric_query.players_only
    assert len(calls) == 1  # only the follow-up, which names no metric, reached the model
    assert follow_up.metric_query is None


@pytest.mark.parametrize(("message", "players_only", "entity_type"), [
    ("Top 5 cầu thủ có PageRank cao nhất?", True, "Person"),
    ("Top 5 CLB có PageRank cao nhất?", False, "Club"),
])
def test_ranking_keeps_the_entity_filter_the_user_wrote(message, players_only, entity_type) -> None:
    repo = IntentRepository(_chat_entity("messi", "Lionel Messi").summary, [])
    service, _calls = _scripted_service(planned("metric", metric="pagerank", mode="rank", limit=5))

    plan = service.plan(ChatRequest(message=message), repo, []).plan

    assert plan.metric_query is not None
    assert (plan.metric_query.players_only, plan.metric_query.entity_type) == (
        players_only, entity_type,
    )


def test_conflict_question_retrieves_conflicted_with_edges() -> None:
    pep = _chat_entity("pep", "Pep Guardiola", roles=["coach"]).summary
    zlatan = _chat_entity("zlatan", "Zlatan Ibrahimović").summary
    repo = IntentRepository(pep, [_edge(pep, zlatan, "CONFLICTED_WITH", "conflict")])
    service, _calls = _scripted_service(
        relations("Pep Guardiola", relation="conflict"),
        "Pep Guardiola từng có mâu thuẫn với Zlatan Ibrahimović [1].",
    )

    result = service.answer(ChatRequest(message="Pep Guardiola có xung đột với ai không?"), repo)

    assert repo.requested_relation_types == {"CONFLICTED_WITH"}
    assert [entity.entity_id for entity in result.entities] == ["pep"]
    assert result.grounding_status == "fully_grounded"
    assert "Zlatan Ibrahimović" in result.answer


@pytest.mark.parametrize(("snapshot_floor", "expected"), [
    (0.0001704123399, "không phân biệt"),
    (0.0000500000000, "có cùng PageRank (0.0001704123399)"),
])
def test_pagerank_tie_at_the_snapshot_floor_is_not_reported_as_meaningful(
    snapshot_floor, expected,
) -> None:
    value = 0.0001704123399
    messi = replace(_chat_entity("messi", "Lionel Messi"), metrics={"pagerank": value})
    ronaldo = replace(_chat_entity("cr7", "Cristiano Ronaldo"), metrics={"pagerank": value})
    repo = IntentRepository(
        messi.summary, [],
        metric_rows=(
            {"metric": "pagerank", "entity_id": "floor", "name": "Floor", "value": snapshot_floor},
            {"metric": "pagerank", "entity_id": "messi", "name": "Lionel Messi", "value": value},
        ),
    )
    repo.entity_name_index = EntityNameIndex([messi, ronaldo])
    service, _calls = _scripted_service(planned(
        "metric", metric="pagerank", mode="compare", entities=["Messi", "Cristiano Ronaldo"],
    ))

    request = ChatRequest(message="So sánh PageRank của Messi và Cristiano Ronaldo")
    result = service.answer(request, repo)

    assert expected in result.answer
    assert ("bậc kết nối" in result.answer) == (expected == "không phân biệt")


@pytest.mark.parametrize(("message", "output", "expected"), [
    (
        "Messi từng đá cho những đội nào?",
        relations("Messi"),
        "Lionel Messi từng thi đấu cho: FC Barcelona [1], Paris Saint-Germain FC [2].",
    ),
    (
        "Kể 1 đội Messi từng đá",
        relations("Messi", limit=1),
        "Lionel Messi từng thi đấu cho: FC Barcelona [1].",
    ),
])
def test_list_question_answers_with_the_graph_list_instead_of_model_prose(
    message, output, expected,
) -> None:
    messi = _chat_entity("messi", "Lionel Messi").summary
    barca = _chat_entity("barca", "FC Barcelona", "Club").summary
    psg = _chat_entity("psg", "Paris Saint-Germain FC", "Club").summary
    repo = IntentRepository(messi, [
        _edge(messi, barca, "PLAYED_FOR", "barca"),
        _edge(messi, psg, "PLAYED_FOR", "psg"),
    ])
    service, calls = _scripted_service(
        output,
        "Lionel Messi chơi cho FC Barcelona từ 2004 đến 2019 [1] và Paris Saint-Germain FC [2].",
    )

    result = service.answer(ChatRequest(message=message), repo)

    assert result.answer == expected
    assert result.grounding_status == "fully_grounded"
    assert len(calls) == 1  # only the planner ran; no model prose to invent dates


def test_a_pair_reference_keeps_both_people() -> None:
    pep, messi = _chat_entity("pep", "Pep Guardiola"), _chat_entity("messi", "Lionel Messi")
    repo = IntentRepository(pep.summary, [])
    repo.entity_name_index = EntityNameIndex([pep, messi])
    history = [
        ChatTurn(role="user", content="Pep Guardiola và Lionel Messi từng ở CLB nào?"),
        ChatTurn(role="assistant", content="Cả hai: FC Barcelona [1]."),
        ChatTurn(role="user", content="Thế còn Lionel Messi?"),
        ChatTurn(role="assistant", content="Lionel Messi từng thi đấu cho: FC Barcelona [1]."),
    ]
    service, _calls = _scripted_service(
        relations("Pep Guardiola", "Lionel Messi", relation="teammate", turn="follow_up"),
    )

    plan = service.plan(
        ChatRequest(message="Hai người đó có từng là đồng đội không?", history=history), repo, history,
    ).plan

    assert {item.summary.entity_id for item in plan.entities} == {"pep", "messi"}


def test_a_short_name_resolves_to_the_person_the_user_already_named() -> None:
    cristiano = _chat_entity("cr7", "Cristiano Ronaldo")
    repo = IntentRepository(cristiano.summary, [])
    repo.entity_name_index = EntityNameIndex([
        cristiano,
        _chat_entity("r9", "Ronaldo (Brazilian footballer)"),
        _chat_entity("juve", "Juventus FC", "Club"),
    ])
    history = [
        ChatTurn(role="user", content="Cristiano Ronaldo từng là đồng đội của ai?"),
        ChatTurn(role="assistant", content="Cristiano Ronaldo từng là đồng đội của: Karim Benzema [1]."),
        ChatTurn(role="user", content="Đổi chủ đề: đồ thị có bao nhiêu cạnh?"),
        ChatTurn(role="assistant", content="Đồ thị có 26.541 cạnh."),
    ]
    service, _calls = _scripted_service(relations("Ronaldo", "Juventus", turn="switch_entity"))

    plan = service.plan(
        ChatRequest(message="Quay lại Ronaldo, anh ấy từng chơi ở Juventus không?", history=history),
        repo, history,
    ).plan

    assert plan.clarification is None
    assert [item.summary.entity_id for item in plan.entities] == ["cr7", "juve"]


def test_the_first_question_keeps_the_relation_the_model_chose() -> None:
    # Không dấu, "đã cho" trùng từ khóa "đá cho"; quan hệ model chọn vẫn được giữ.
    repo = IntentRepository(_chat_entity("messi", "Lionel Messi").summary, [])
    service, _calls = _scripted_service(relations("Messi", relation="coached"))

    plan = service.plan(ChatRequest(message="HLV nào đã cho Messi ra mắt?"), repo, []).plan

    assert plan.relation_types == {"COACHED_PLAYER"}


def test_a_full_name_from_the_model_resolves_through_the_part_the_user_typed() -> None:
    salah = _chat_entity("salah", "Mohamed Salah")
    repo = IntentRepository(salah.summary, [])
    service, _calls = _scripted_service(relations("Mohamed Salah", relation="loaned"))

    plan = service.plan(ChatRequest(message="Salah được mượn tới đâu?"), repo, []).plan

    assert plan.relation_types == {"LOANED_TO"}
    assert [item.summary.entity_id for item in plan.entities] == ["salah"]
