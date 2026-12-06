from dataclasses import dataclass, replace
from types import SimpleNamespace

import pytest

from football_kg.api.schemas import ChatRequest, EntitySummary, EvidenceItem, GraphEdge, PathResult
from football_kg.chat.entity_resolution import EntityNameIndex
from football_kg.chat.neo4j_repository import EvidenceBackedEdge, RetrievedEntity
from football_kg.chat.retrieval import retrieve_graph_context
from football_kg.chat.service import ChatService
from football_kg.chat.understanding import understand_question
from football_kg.config import load_chat_settings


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


@pytest.mark.parametrize(
    "question",
    [
        "Daniel James chơi cho những câu lạc bộ nào?",
        "Daniel James từng chơi cho CLB nào?",
        "Daniel James từng khoác áo CLB nào?",
    ],
)
def test_daniel_james_club_questions_filter_out_unrelated_neighbors(
    question: str,
) -> None:
    daniel = EntitySummary(
        entity_id="wd:daniel",
        entity_type="Person",
        name="Daniel James (footballer)",
        aliases=["Daniel James", "Dan James"],
        roles=["player"],
    )
    manchester = EntitySummary(
        entity_id="wd:manchester-united",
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
    teammate = EntitySummary(
        entity_id="wd:teammate",
        entity_type="Person",
        name="Unrelated Teammate",
        roles=["player"],
    )
    repo = IntentRepository(
        daniel,
        [
            _edge(daniel, manchester, "PLAYED_FOR", "played"),
            _edge(daniel, fulham, "LOANED_TO", "loaned"),
            _edge(daniel, teammate, "TEAMMATE_OF", "teammate"),
        ],
    )

    context = retrieve_graph_context(question, repo, load_chat_settings().retrieval)

    assert repo.search_terms == "daniel james"
    assert repo.requested_relation_types == {"PLAYED_FOR", "LOANED_TO"}
    assert context.fact_count == 2
    assert "Manchester United F.C." in context.text
    assert "Fulham F.C." in context.text
    assert "Unrelated Teammate" not in context.text
    assert {citation.index for citation in context.citations} == {1, 2}
    assert context.fallback_answer is not None
    assert "Manchester United F.C. [1]" in context.fallback_answer
    assert "Fulham F.C. [2]" in context.fallback_answer


def test_hlv_and_clb_abbreviations_expand_without_mixing_player_relations() -> None:
    pep = EntitySummary(
        entity_id="wd:pep",
        entity_type="Person",
        name="Pep Guardiola",
        roles=["coach"],
    )
    city = EntitySummary(
        entity_id="wd:city",
        entity_type="Club",
        name="Manchester City F.C.",
        roles=["club"],
    )
    repo = IntentRepository(
        pep,
        [
            _edge(pep, city, "MANAGED_CLUB", "managed"),
            _edge(pep, city, "PLAYED_FOR", "played"),
        ],
    )

    context = retrieve_graph_context(
        "HLV Pep Guardiola dẫn dắt CLB nào?",
        repo,
        load_chat_settings().retrieval,
    )

    assert "hlv" not in repo.search_terms
    assert "clb" not in repo.search_terms
    assert "pep guardiola" in repo.search_terms
    assert repo.requested_relation_types == {"MANAGED_CLUB"}
    assert context.fact_count == 1
    assert "MANAGED_CLUB" in context.text
    assert "PLAYED_FOR" not in context.text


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
        def create(self, **_kwargs):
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
        "Daniel James: Manchester United F.C. [1], Fulham F.C. [2]."
    )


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
        if "allowed_intents" in kwargs["input"]:
            return SimpleNamespace(output_text=(
                '{"intent":"played_for_club","entities":["' + mention
                + '"],"country":"brazil","result_limit":10}'
            ))
        return SimpleNamespace(output_text="Rivaldo từng chơi cho Example FC. [1]")

    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(create=create)),
        model="test-model", provider="openai",
    )
    result = service.answer(ChatRequest(message=question, history=history), repo)

    assert [entity.entity_id for entity in result.entities] == ["rivaldo"]
    assert result.grounded
    assert repo.requested_relation_types == {"PLAYED_FOR", "LOANED_TO"}
    assert len(calls) == 2
    assert "allowed_intents" in calls[0]
    assert "GRAPH CONTEXT" in calls[1]


def test_chat_uses_valid_unknown_plan_even_when_question_contains_relation_terms() -> None:
    player = EntitySummary(entity_id="rivaldo", entity_type="Person", name="Rivaldo")
    club = EntitySummary(entity_id="club", entity_type="Club", name="Example FC")
    repo = IntentRepository(player, [_edge(player, club, "PLAYED_FOR", "career")])
    calls = []

    def create(**kwargs):
        calls.append(kwargs["input"])
        return SimpleNamespace(output_text='{"intent":"unknown","entities":[]}')

    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(create=create)),
        model="test-model", provider="openai",
    )
    result = service.answer(ChatRequest(message="Viết bài thơ có cụm từ Rivaldo từng thi đấu cho."), repo)

    assert not result.grounded
    assert not result.entities
    assert len(calls) == 1 and "allowed_intents" in calls[0]


def test_invalid_semantic_output_cannot_choose_an_entity_or_relation() -> None:
    rivaldo = EntitySummary(entity_id="rivaldo", entity_type="Person", name="Rivaldo")
    repo = IntentRepository(rivaldo, [])
    calls: list[str] = []

    def create(**kwargs):
        calls.append(kwargs["input"])
        return SimpleNamespace(output_text='{"intent":"arbitrary","entities":["Rivaldo"]}')

    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(create=create)),
        model="test-model", provider="openai",
    )
    result = service.answer(ChatRequest(message="Zxytq từng chơi cho CLB nào?"), repo)

    assert not result.grounded
    assert result.entities == []
    assert len(calls) == 1
    assert repo.requested_relation_types == set()


def _chat_entity(entity_id: str, name: str, entity_type: str = "Person", **kwargs) -> RetrievedEntity:
    return RetrievedEntity(
        EntitySummary(entity_id=entity_id, name=name, entity_type=entity_type, **kwargs), {},
    )


def test_short_names_and_aliases_preserve_both_subjects() -> None:
    index = EntityNameIndex([
        _chat_entity("wd:Q615", "Lionel Messi"),
        _chat_entity("wd:Q483020", "Paris Saint-Germain FC", "Club"),
        _chat_entity("wd:Q7156", "FC Barcelona", "Club", aliases=["Barcelona"]),
        _chat_entity("barcelona-women", "FC Barcelona Femení", "Club", aliases=["Barcelona"]),
    ])
    settings = load_chat_settings().retrieval
    questions = {
        "PSG với Messi có liên quan gì?": {"wd:Q615", "wd:Q483020"},
        "Messi từng đá cho Barcelona không?": {"wd:Q615", "wd:Q7156"},
        "FC Barcelona Femení có liên quan gì?": {"barcelona-women"},
    }
    for question, expected in questions.items():
        plan = understand_question(ChatRequest(message=question), index, settings, [])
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
    service = ChatService(client=SimpleNamespace(), model="test-model", provider="openai")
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
    plan = understand_question(request, index, load_chat_settings().retrieval, request.history)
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
        if "allowed_intents" in kwargs["input"]:
            return SimpleNamespace(output_text='{"intent":"relationship","entities":["Messi","Cristiano Ronaldo"]}')
        return SimpleNamespace(output_text="Messi và Cristiano Ronaldo từng thi đấu cùng nhau tại PSG [1, 2].")

    service = ChatService(
        client=SimpleNamespace(responses=SimpleNamespace(create=false_claim)),
        model="test-model", provider="openai",
    )
    result = service.answer(
        ChatRequest(message="Messi và Cristiano Ronaldo có mối quan hệ như nào?"), repo,
    )

    assert result.grounded and result.hops == 3
    assert len(calls) == 1 and "allowed_intents" in calls[0]["input"]
    assert "liên kết gián tiếp" in result.answer
    assert "Messi từng thi đấu cho Paris Saint-Germain FC. [1]" in result.answer
    assert "Lassana Diarra từng chuyển đến Paris Saint-Germain FC. [2]" in result.answer
    assert "Cristiano Ronaldo từng là đồng đội của Lassana Diarra. [3]" in result.answer
    assert "thi đấu cùng nhau" not in result.answer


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
    service = ChatService(client=SimpleNamespace(), model="test-model", provider="openai")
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
    service = ChatService(client=SimpleNamespace(), model="test-model", provider="openai")
    response = service.answer(ChatRequest(message=question), repo)

    assert response.grounding_status == "partially_grounded"
    assert expected in response.answer
    assert len(response.citations) == 2


@pytest.mark.parametrize(
    ("country", "status"),
    [("Tây Ban Nha", "partially_grounded"), ("Anh", "insufficient_evidence")],
)
def test_shared_club_question_preserves_the_country_filter(country, status) -> None:
    messi = _chat_entity("messi", "Lionel Messi")
    ronaldinho = _chat_entity("ronaldinho", "Ronaldinho")
    barca = _chat_entity("barca", "FC Barcelona", "Club", country="Spain")
    repo = IntentRepository(messi.summary, [])
    repo.entity_name_index = EntityNameIndex([messi, ronaldinho, barca])

    rows = []
    for player, start, end in [(messi, 2004, 2021), (ronaldinho, 2003, 2008)]:
        row = _edge(player.summary, barca.summary, "PLAYED_FOR", player.summary.entity_id)
        rows.append(replace(
            row, edge=row.edge.model_copy(update={"start_year": start, "end_year": end}),
            evidence=[_evidence(player.summary.entity_id, f"Career table for {player.summary.name}")],
        ))
    repo.playing_club_edges = lambda _ids: rows
    service = ChatService(client=SimpleNamespace(), model="test-model", provider="openai")
    response = service.answer(
        ChatRequest(message=f"Ronaldinho và Messi cùng thi đấu ở CLB nào tại {country}?"), repo,
    )

    assert response.grounding_status == status
    assert ("FC Barcelona" in response.answer) == (country == "Tây Ban Nha")
